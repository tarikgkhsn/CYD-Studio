#!/usr/bin/env python3
"""Canli sanal kart koşturucusu: hazir bekleyen canli kartlar (cyd-lcg kapsayicisi, kart.py)
ve sunucuyla tek bir WebSocket. Tarayici <-> sunucu <-> bu surec <-> kart.py.

Ortam (havuz.py ile ayni /etc/cyd-runner/ayar + env):
  CYD_URL, CYD_SANAL_KOSTURUCU_ANAHTAR, KLASOR
  CANLI_HAVUZ="cyd/cyd:2,cyd/bos:1,oled/cyd:1,devkit/bos:1"   tur/yazilim:hazir adet
  CANLI_EN_COK=10        ayni anda en cok canli kart (hazir + kullanilan)
  CANLI_SURE=1800        bir oturumun en uzun suresi (sn)

Sunucudan:  {"t":"ac","o":ID,"kart":"cyd","yazilim":"cyd"}  {"t":"kapat","o":ID}
            {"o":ID,"t":"guc","acik":false}  {"o":ID,"t":"yeniden_kur"}  {"o":ID, ...kart.py komutu}
Sunucuya:   {"o":ID, ...kart.py olayi}  {"o":ID,"t":"durum","d":"aciliyor|hazir|kapali|bitti","neden":..}
            {"t":"kapasite","hazir":{"cyd/cyd":2},"calisan":3,"en_cok":10}
"""
import base64, gzip, json, os, shutil, socket, ssl, stat, struct, subprocess, sys, threading, time, uuid
from urllib.parse import urlparse

KLASOR = os.environ.get('KLASOR', '/opt/cyd-runner')
sys.path.insert(0, KLASOR)
import sunucular                     # CYD_URL: virgulle birden cok site, tercih sirasiyla
ANAHTAR = os.environ.get('CYD_SANAL_KOSTURUCU_ANAHTAR', '')
IMAJ = os.environ.get('CANLI_IMAJ', 'cyd-lcg:2')
DERLE_IMAJ = os.environ.get('DERLE_IMAJ', 'cyd-derle-arduino:2')
HAVUZ = {}
for p in os.environ.get('CANLI_HAVUZ', 'cyd/cyd:2,cyd/bos:1,oled/cyd:1,devkit/cyd:1,devkit/bos:1,c3/cyd:1,c3/bos:1').split(','):
    if ':' in p:
        k, n = p.split(':'); HAVUZ[k.strip()] = int(n)
EN_COK = int(os.environ.get('CANLI_EN_COK', '10'))
AD = os.environ.get('KOSTURUCU_AD') or socket.gethostname()   # makine adi: sunucu birden cok makineyi bununla ayirir
SURE = int(os.environ.get('CANLI_SURE', '1800'))
KART_DIZIN = os.path.join(KLASOR, 'canli_kartlar')
KOD = os.path.join(KLASOR, 'canli')
# Kart turu + yazilim -> altin goruntu. 'bos': CYD Studio'suz duz MicroPython.
ALTIN = lambda tur, yaz: os.path.join(KLASOR, 'altin', '%s_%s.bin' % (tur, yaz))
TUR_KART = {'cyd': 'cyd', 'oled': 'oled', 'devkit': 'devkit', 'c3': 'c3'}


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


# Kapsayicinin yazabildigi klasordeki dosyalar: icerideki kod dosyanin yerine sembolik bag koyup bize ana makinedeki
# bir dosyayi okutmasin ya da ustune yazdirmasin.
def kap_oku(yol, en_cok):
    fd = os.open(yol, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode): raise OSError('duz dosya degil')
        b = f.read(en_cok + 1)
    if len(b) > en_cok: raise OSError('dosya cok buyuk')
    return b


def kap_yaz(yol, veri):
    try: os.unlink(yol)
    except FileNotFoundError: pass
    except OSError: shutil.rmtree(yol, ignore_errors=True)
    with os.fdopen(os.open(yol, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644), 'wb') as f: f.write(veri)


def kap_baglan(yol):
    fd = os.open(yol, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISSOCK(os.fstat(fd).st_mode): raise OSError('soket degil')
        c = socket.socket(socket.AF_UNIX)
        try: c.connect('/proc/self/fd/%d' % fd)
        except OSError: c.close(); raise
        return c
    finally:
        os.close(fd)


def altin_oku(tur, yaz):
    with open(ALTIN(tur, yaz), 'rb') as f: return f.read()


FLASH_BOY = 4 * 1024 * 1024
SATIR_EN = 8 * 1024 * 1024            # karttan gelen tek satirin ust siniri


# ------------------------------------------------------------------ WebSocket (istemci, stdlib)
class WS:
    def __init__(s, url, basliklar):
        u = urlparse(url); s.kilit = threading.Lock()
        port = u.port or (443 if u.scheme == 'wss' else 80)
        ham = socket.create_connection((u.hostname, port), timeout=8)
        if u.scheme == 'wss':
            ham = ssl.create_default_context().wrap_socket(ham, server_hostname=u.hostname)
        ham.settimeout(8); s.s = ham
        k = base64.b64encode(os.urandom(16)).decode()
        istek = ['GET %s HTTP/1.1' % (u.path or '/'), 'Host: %s' % u.hostname, 'Upgrade: websocket',
                 'Connection: Upgrade', 'Sec-WebSocket-Key: ' + k, 'Sec-WebSocket-Version: 13',
                 'User-Agent: cyd-kosturucu/1'] + ['%s: %s' % x for x in basliklar.items()]
        s.s.sendall(('\r\n'.join(istek) + '\r\n\r\n').encode())
        cevap = b''
        while b'\r\n\r\n' not in cevap:
            x = s.s.recv(4096)
            if not x: raise OSError('baglanti kapandi (el sikisma)')
            cevap += x
        bas, s.artik = cevap.split(b'\r\n\r\n', 1)
        if b' 101 ' not in bas.split(b'\r\n')[0]:
            raise OSError('WebSocket reddedildi: %s' % bas.split(b'\r\n')[0].decode('latin1'))
        # Sunucu ses vermeden kaybolabilir (makine ya da ag gitti): 5 sn'de bir ping, 15 sn hicbir sey gelmezse kopmus say.
        # Cevabi yolun ucundaki arka uc verir; aradaki site ayakta olup sahibi olmusse de anlasilir.
        s.s.settimeout(15); s.acik = True
        threading.Thread(target=s._yokla, daemon=True).start()

    def _yokla(s):
        while s.acik:
            time.sleep(5)
            try: s.gonder(b'', 9)
            except Exception: s.kapat(); return

    def _oku(s, n):
        while len(s.artik) < n:
            x = s.s.recv(65536)
            if not x: raise OSError('baglanti kapandi')
            s.artik += x
        b, s.artik = s.artik[:n], s.artik[n:]
        return b

    def gonder(s, metin, op=1):
        v = metin.encode() if isinstance(metin, str) else metin
        n = len(v); maske = os.urandom(4)
        if n < 126: bas = struct.pack('!BB', 0x80 | op, 0x80 | n)
        elif n < 65536: bas = struct.pack('!BBH', 0x80 | op, 0xFE, n)
        else: bas = struct.pack('!BBQ', 0x80 | op, 0xFF, n)
        m = bytes(b ^ maske[i & 3] for i, b in enumerate(v)) if n < 4096 else _maskele(v, maske)
        with s.kilit:
            s.s.sendall(bas + maske + m)

    def al(s):
        parca = b''
        while True:
            b0, b1 = s._oku(2)
            op = b0 & 15; n = b1 & 127
            if n == 126: n = struct.unpack('!H', s._oku(2))[0]
            elif n == 127: n = struct.unpack('!Q', s._oku(8))[0]
            maske = s._oku(4) if b1 & 0x80 else None
            v = s._oku(n)
            if maske: v = _maskele(v, maske)
            if op == 9: s.gonder(v, 10); continue
            if op == 10: continue
            if op == 8: raise OSError('sunucu kapatti')
            parca += v
            if b0 & 0x80: return parca.decode('utf-8', 'replace')

    def kapat(s):
        s.acik = False
        try: s.s.shutdown(socket.SHUT_RDWR)      # okuyan is parcacigi hemen uyansin
        except OSError: pass
        try: s.s.close()
        except OSError: pass


def _maskele(v, m):
    n = len(v); a = int.from_bytes(v, 'little')
    k = int.from_bytes((m * (n // 4 + 1))[:n], 'little')
    return (a ^ k).to_bytes(n, 'little')


def http(yontem, yol, govde=None, sn=60):
    return sunucular.istek(yontem, yol, govde, {'Authorization': 'Bearer ' + ANAHTAR, 'User-Agent': 'cyd-kosturucu/1',
                                               'Content-Type': 'application/gzip'}, sn)[1]


def flash_indir(jeton):
    b = gzip.decompress(http('GET', '/api/sanal/kosturucu/flash/' + jeton))
    if len(b) != 4 * 1024 * 1024: raise ValueError('flash boyutu %d' % len(b))
    return b


# ------------------------------------------------------------------ canli kart
class CanliKart:
    def __init__(s, k, tur, yazilim, flash=None):
        s.k = k; s.tur = tur; s.yazilim = yazilim; s.id = uuid.uuid4().hex[:12]
        # f (flash) ve s (soket) ayri ayri baglanir; ikisinin ustundeki klasoru kapsayici goremez, yani degistiremez
        s.dizin = os.path.join(KART_DIZIN, s.id)
        os.makedirs(os.path.join(s.dizin, 's')); os.makedirs(os.path.join(s.dizin, 'f'))
        s.flash = os.path.join(s.dizin, 'f', 'flash.bin')
        kap_yaz(s.flash, flash or altin_oku(tur, yazilim))      # flash: uyenin sakli karti
        s.oturum = None; s.hazir = False; s.sok = None; s.ad = None; s.bitti = False
        s.olusma = time.time(); s.cihazlar = {}
        s.kasitli = False; s.asama = 'rom'; s.kuyruk = b''; s.akis = True   # kasitli: biz kapattik
        s.icount = None                                  # hassas zaman kipi (DHT22): komut sayaci shift
        s.ac()

    def ac(s):
        s.ad = 'cl-' + s.id + '-' + uuid.uuid4().hex[:4]; s.hazir = False; s.kasitli = False; s.asama = 'rom'
        arg = ['docker', 'run', '-d', '--rm', '--name', s.ad, '--user', '%d:%d' % (os.getuid(), os.getgid()),
               '--network', 'none', '--read-only', '--tmpfs', '/var/tmp:size=16m', '--cpus=1', '--memory=384m',
               '--cpu-shares=1024', '--cap-drop=ALL', '--security-opt', 'no-new-privileges',
               '--pids-limit=64', '--ulimit', 'fsize=67108864', '-v', '%s:/k:ro' % KOD, '-v', '%s/f:/f' % s.dizin, '-v', '%s/s:/s' % s.dizin,
               IMAJ, 'python3', '/k/kart.py', '--lib', '/opt/lcg/libqemu-xtensa.so', '--flash', '/f/flash.bin',
               '--soket', '/s/kart.sock', '--tur', TUR_KART[s.tur], '--wifi']
        if s.icount is not None: arg += ['--icount', str(s.icount)]
        if s.yazilim == 'cyd' and os.path.exists(os.path.join(KOD, 'paket_%s.json' % s.tur)):
            arg += ['--paket', '/k/paket_%s.json' % s.tur]
        subprocess.run(arg, check=True, stdout=subprocess.DEVNULL)
        threading.Thread(target=s.oku, daemon=True).start()

    def oku(s):
        yol = os.path.join(s.dizin, 's', 'kart.sock'); c = None
        for _ in range(120):
            try:
                c = kap_baglan(yol); break
            except OSError:
                c = None; time.sleep(0.5)
        if c is None:
            log('kart soketi yok', s.id); s.kapat(); return
        s.sok = c
        for i, m in list(s.cihazlar.items()): s.komut(m)        # guc ac sonrasi devre geri
        if not s.akis: s.komut({'t': 'akis', 'ekran': False})
        tampon = b''; seri = b''
        # hazir isareti: CYD Studio kendi satirini, duz MicroPython istemini yazar; kendi imajinda uygulama basladi
        isaret = {'cyd': b'=== hazir ===', 'ozel': b'entry 0x'}.get(s.yazilim, b'>>> ')
        while True:
            try: x = c.recv(1 << 20)
            except OSError: x = b''
            if not x: break
            tampon += x
            if len(tampon) > SATIR_EN and b'\n' not in tampon: log('kart satiri cok uzun', s.id); break
            while b'\n' in tampon:
                satir, tampon = tampon.split(b'\n', 1)
                # oturum kimligini yalniz biz koyariz (metin icindeki tirnaklar kacirilmistir, yani bu bir anahtardir)
                if not satir.startswith(b'{') or b'"o":' in satir: continue
                if b'"t":"seri"' in satir:
                    d = json.loads(satir).get('d', '').encode()
                    s.kuyruk = (s.kuyruk + d)[-4096:]
                    if not s.hazir:
                        seri = (seri + d)[-200:]
                        if isaret in seri:
                            s.hazir = True; s.asama = 'hazir'; s.k.durum(s, 'hazir')
                elif b'"t":"asama"' in satir:
                    s.asama = json.loads(satir).get('d', s.asama)
                elif b'"t":"olay"' in satir:
                    o = json.loads(satir)
                    s.k.olay(s, o.get('tur'), o.get('d', ''))
                if s.oturum:
                    s.k.ilet(s.oturum, satir)
        s.sok = None
        cikis = os.path.join(s.dizin, 's', 'cikis'); neden = None
        try:
            neden = kap_oku(cikis, 200).decode('utf-8', 'replace').strip()
            os.unlink(cikis)
        except OSError:
            pass
        if neden and neden.startswith('reset') and not s.kasitli and not s.bitti:
            # Kart resetlendi: ayni flash'la soguk ac (gercek guc dongusu). Dongu korumasi: 2 dk'da en cok 5.
            n = time.time(); s.resetler = [x for x in getattr(s, 'resetler', []) if n - x < 120] + [n]
            if len(s.resetler) > 5:
                s.hazir = False
                s.k.olay(s, 'reset_dongusu', '2 dakikada %d reset: kart durduruldu' % len(s.resetler))
                s.k.durum(s, 'coktu', neden='Kart sürekli yeniden başlıyor (2 dakikada 5\'ten fazla). Kodunu düzeltip gücü yeniden ver.')
                if not s.oturum: s.kapat()
                return
            subprocess.run(['docker', 'rm', '-f', s.ad], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            s.ac(); s.k.durum(s, 'aciliyor', neden=neden)
            return
        if not s.kasitli and not s.bitti:
            # biz kapatmadik: QEMU/kart.py oldu
            durum = subprocess.run(['docker', 'inspect', '-f', '{{.State.ExitCode}} {{.State.OOMKilled}}', s.ad],
                                   capture_output=True, text=True).stdout.strip()
            s.hazir = False
            s.k.olay(s, 'coktu', 'kapsayici kapandi (cikis, oom: %s)' % (durum or '?'))
            s.k.durum(s, 'coktu', neden='Sanal kart beklenmedik şekilde kapandı. Gücü yeniden verebilirsin.')
            if not s.oturum: s.kapat()

    def komut(s, m):
        if m.get('t') == 'akis': s.akis = bool(m.get('ekran', True))
        if m.get('t') == 'cihaz': s.cihazlar[m.get('id')] = m
        elif m.get('t') == 'cihaz_sil': s.cihazlar.pop(m.get('id'), None)
        c = s.sok
        if c:
            try: c.sendall((json.dumps(m, separators=(',', ':')) + '\n').encode())
            except OSError: pass

    def durdur(s):
        s.kasitli = True
        subprocess.run(['docker', 'rm', '-f', s.ad], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        c = s.sok; s.sok = None; s.hazir = False
        if c:
            try: c.close()
            except OSError: pass

    def kapat(s, kaydet=None):
        s.bitti = True; s.durdur()
        if kaydet:
            # Uyenin karti: flash'i sikistirip sunucuya (depo) yukle; sonraki acilis buradan
            try:
                b = gzip.compress(kap_oku(s.flash, FLASH_BOY), 6)
                http('POST', '/api/sanal/kosturucu/flash/' + kaydet, b)
                log('uye karti saklandi', s.tur, s.yazilim, len(b) // 1024, 'KB')
            except Exception as e:
                log('uye karti saklanamadi', e)
        shutil.rmtree(s.dizin, ignore_errors=True)


class Kosturucu:
    def __init__(s):
        s.kartlar = []; s.kilit = threading.Lock(); s.ws = None; s.derle_sira = threading.Lock()
        os.makedirs(KART_DIZIN, exist_ok=True)
        # onceki calismadan kalanlar
        x = subprocess.run(['docker', 'ps', '-aq', '--filter', 'name=^cl-'], capture_output=True, text=True).stdout.split()
        if x: subprocess.run(['docker', 'rm', '-f'] + x, stdout=subprocess.DEVNULL)
        shutil.rmtree(KART_DIZIN, ignore_errors=True); os.makedirs(KART_DIZIN, exist_ok=True)

    def gonder(s, m):
        w = s.ws
        if w:
            try: w.gonder(json.dumps(m, separators=(',', ':')))
            except OSError: pass

    def ilet(s, oturum, satir):
        """Kart olayini oturum kimligiyle sunucuya: JSON'u acmadan basa ekle."""
        w = s.ws
        if w:
            try: w.gonder(b'{"o":"' + oturum.encode() + b'",' + satir[1:])
            except OSError: pass

    def durum(s, kart, d, **ek):
        if kart.oturum: s.gonder(dict({'o': kart.oturum, 't': 'durum', 'd': d, 'asama': kart.asama}, **ek))

    def olay(s, kart, tur, ayrinti=''):
        """Cokme/olay raporu: oturum olmasa da (hazir bekleyen kart) sunucuya gider."""
        log('olay', tur, kart.tur, kart.yazilim, (ayrinti or '')[:120])
        s.gonder({'t': 'olay', 'o': kart.oturum, 'tur': tur, 'd': (ayrinti or '')[:300], 'kart': kart.tur,
                  'yazilim': kart.yazilim, 'asama': kart.asama, 'kuyruk': kart.kuyruk[-4096:].decode('utf-8', 'replace'),
                  'yas': round(time.time() - kart.olusma)})

    def kapasite(s):
        h = {}
        for k in s.kartlar:
            if not k.oturum and k.hazir: h['%s/%s' % (k.tur, k.yazilim)] = h.get('%s/%s' % (k.tur, k.yazilim), 0) + 1
        ot = [{'o': k.oturum, 'kart': k.tur, 'yazilim': k.yazilim, 'asama': k.asama,
               'durum': 'hazir' if k.hazir else ('kapali' if not k.sok else 'aciliyor')} for k in s.kartlar if k.oturum and not k.bitti]
        s.gonder({'t': 'kapasite', 'hazir': h, 'calisan': len(s.kartlar), 'en_cok': EN_COK, 'oturumlar': ot,
                  'turler': sorted(t for t in HAVUZ if os.path.exists(ALTIN(*t.split('/'))))})

    def doldur(s):
        with s.kilit:
            s.kartlar = [k for k in s.kartlar if not k.bitti]
            for tur, n in HAVUZ.items():
                t, y = tur.split('/')
                if not os.path.exists(ALTIN(t, y)): continue
                bos = sum(1 for k in s.kartlar if not k.oturum and k.tur == t and k.yazilim == y)
                while bos < n and len(s.kartlar) < EN_COK:
                    try:
                        s.kartlar.append(CanliKart(s, t, y)); bos += 1; log('hazirlaniyor', tur)
                    except Exception as e:
                        log('kart acilamadi', tur, e); break

    def mesaj(s, m):
        t = m.get('t'); o = m.get('o')
        if t == 'ac':
            tur, yaz = m.get('kart', 'cyd'), m.get('yazilim', 'cyd')
            if '%s/%s' % (tur, yaz) not in HAVUZ or not os.path.exists(ALTIN(tur, yaz)):
                s.gonder({'o': o, 't': 'durum', 'd': 'bitti', 'neden': 'bu kart turu yok'}); return
            flash = None
            if m.get('yukle'):
                try: flash = flash_indir(m['yukle'])
                except Exception as e: log('sakli kart indirilemedi, temiz kart', e)
            with s.kilit:
                k = None
                if flash is None:
                    aday = [k for k in s.kartlar if not k.oturum and not k.bitti and k.tur == tur and k.yazilim == yaz]
                    aday.sort(key=lambda k: (not k.hazir, k.olusma))
                    k = aday[0] if aday else None
                if k is None and len(s.kartlar) < EN_COK:
                    k = CanliKart(s, tur, yaz, flash); s.kartlar.append(k)
                if k is None:
                    s.gonder({'o': o, 't': 'durum', 'd': 'dolu'}); return
                k.oturum = o; k.baslangic = time.time()
            s.durum(k, 'hazir' if k.hazir else 'aciliyor')
            if k.kuyruk: s.gonder({'o': o, 't': 'seri', 'd': k.kuyruk.decode('utf-8', 'replace')})
            k.komut({'t': 'tum_ekran'})
            log('oturum', o[:8], tur, yaz, 'hazir' if k.hazir else 'aciliyor')
            return
        k = next((x for x in s.kartlar if x.oturum == o and o), None)
        if k is None:
            if o and t != 'kapat': s.gonder({'o': o, 't': 'durum', 'd': 'bitti', 'neden': 'oturum yok'})
            return
        if t == 'kapat':
            threading.Thread(target=k.kapat, args=(m.get('kaydet'),), daemon=True).start(); log('oturum bitti', o[:8])
        elif t == 'guc':
            if m.get('acik') and not k.sok:
                k.ac(); s.durum(k, 'aciliyor')
            elif m.get('acik') and k.sok:
                s.durum(k, 'hazir' if k.hazir else 'aciliyor')
            elif not m.get('acik'):
                k.durdur(); s.durum(k, 'kapali')
        elif t == 'hassas':
            # DHT22 gibi mikrosaniyelik protokoller: kart komut sayaciyla (daha yavas) ayni flash'tan yeniden acilir
            istek = 3 if m.get('acik') else None
            if istek != k.icount:
                k.icount = istek; k.durdur(); k.ac()
                s.durum(k, 'aciliyor', neden='hassas zaman kipi' if istek else 'normal kip')
        elif t == 'derle':
            threading.Thread(target=s.derle, args=(k, m.get('dil'), m.get('kod') or ''), daemon=True).start()
        elif t == 'imaj':
            threading.Thread(target=s.imaj_kur, args=(k, m.get('jeton'), m.get('tur')), daemon=True).start()
        elif t == 'yeniden_kur':
            k.durdur(); kap_yaz(k.flash, altin_oku(k.tur, k.yazilim))
            s.durum(k, 'kuruluyor'); k.ac(); s.durum(k, 'aciliyor', neden='yeniden kuruldu')
        else:
            k.komut({x: v for x, v in m.items() if x != 'o'})

    def imaj_kur(s, k, jeton, tur):
        """Kullanicinin imaji: birlesik imaj oldugu gibi (4 MB'a 0xFF ile tamamlanir); uygulama imaji duz
        MicroPython altin goruntusunun onyukleyici + bolum tablosuyla 0x10000'e. Kart soguk acilir."""
        try:
            s.durum(k, 'kuruluyor', neden='imaj')
            s.imaj_bayt(k, http('GET', '/api/sanal/kosturucu/imaj/' + jeton, sn=60), tur)
        except Exception as e:
            log('imaj kurulamadi', e)
            s.durum(k, 'coktu', neden='İmaj kurulamadı: %s' % e)

    def imaj_bayt(s, k, b, tur):
        if True:
            if tur in ('birlesik', 'birlesik1000'):
                f = bytearray(b'\xff' * 4 * 1024 * 1024); o = 0x1000 if tur == 'birlesik1000' else 0
                f[o:o + len(b)] = b[:len(f) - o]
            else:
                f = bytearray(altin_oku('c3' if k.tur == 'c3' else 'devkit', 'bos'))
                if 0x10000 + len(b) > len(f): raise ValueError('uygulama imaji cok buyuk')
                f[0x10000:0x10000 + len(b)] = b
            k.durdur()
            kap_yaz(k.flash, f)
            k.yazilim = 'ozel'; k.kuyruk = b''
            k.ac(); s.durum(k, 'aciliyor', neden='imaj')
            log('kullanici imaji kuruldu', k.tur, tur, len(b) // 1024, 'KB')

    # ---- derleme: Arduino C++ (tek seferlik, agsiz kapsayici) ----
    # FlashMode=dio: Arduino cekirdegi varsayilan QIO'da flash'i acarken emule flash QIE bitini kuramiyor ve
    # acilista assert patliyor (olculdu); DIO gercek kartlarda da calisir.
    FQBN = {'cyd': 'esp32:esp32:esp32:FlashMode=dio', 'oled': 'esp32:esp32:esp32:FlashMode=dio',
            'devkit': 'esp32:esp32:esp32:FlashMode=dio', 'c3': 'esp32:esp32:esp32c3:CDCOnBoot=default,FlashMode=dio'}

    # dil -> (imaj, kaynak dosya, komut(hedef), salt okunur, bellek, sure sn)
    DILLER = {
        'arduino': (lambda: DERLE_IMAJ, 'sketch/sketch.ino', None, True, '2g', 240),
        'idf': (lambda: os.environ.get('DERLE_IDF', 'cyd-derle-idf:3'), 'main.c', 'derle.sh', True, '2g', 240),
        # cargo CARGO_HOME'a kilit yaziyor: kok yazilabilir (kapsayici tek seferlik, ag yok)
        'rust': (lambda: os.environ.get('DERLE_RUST', 'cyd-derle-rust:4'), 'main.rs', 'derle.sh', False, '3g', 300),
    }
    HEDEF = {'cyd': 'esp32', 'oled': 'esp32', 'devkit': 'esp32', 'c3': 'esp32c3'}

    def derle(s, k, dil, kod):
        o = k.oturum
        def bildir(**d): s.gonder(dict({'o': o, 't': 'derle'}, **d))
        if dil not in s.DILLER:
            return bildir(d='bitti', ok=False, satir='Bu dil yok: %s' % dil)
        imaj, dosya, komut, salt, bellek, sure = s.DILLER[dil]
        with s.derle_sira:                       # ayni anda tek derleme (2 cekirdek)
            dz = os.path.join(KLASOR, 'derle', uuid.uuid4().hex[:12])
            try:
                yol = os.path.join(dz, 'k', dosya)
                os.makedirs(os.path.dirname(yol)); os.makedirs(os.path.join(dz, 'cikti'))
                for kok, dizinler, _ in os.walk(dz): os.chmod(kok, 0o777)
                with open(yol, 'w') as f: f.write(kod)
                bildir(d='basladi', dil=dil)
                t0 = time.time()
                arg = ['docker', 'run', '--rm', '--name', 'dr-' + uuid.uuid4().hex[:10], '--user', '%d:%d' % (os.getuid(), os.getgid()),
                       '--network', 'none', '--tmpfs', '/tmp:size=3g,exec', '--memory=' + bellek, '--cpus=2', '--pids-limit=512',
                       '--cpu-shares=512', '--cap-drop=ALL', '--security-opt', 'no-new-privileges', '-e', 'HOME=/tmp',
                       '-e', 'ARDUINO_DIRECTORIES_DOWNLOADS=/tmp/staging',
                       '-v', '%s/k:/k' % dz, '-v', '%s/cikti:/cikti' % dz]
                if salt: arg.append('--read-only')
                if dil != 'arduino': arg += ['--tmpfs', '/w:size=3g,exec,mode=1777']      # sablon derlendigi yola kopyalanir
                arg.append(imaj())
                if dil == 'arduino':
                    arg += ['timeout', str(sure), 'arduino-cli', 'compile', '--fqbn', s.FQBN.get(k.tur, s.FQBN['devkit']),
                            '--build-path', '/tmp/yapi', '--output-dir', '/cikti', '/k/sketch']
                    cikti = 'sketch.ino.merged.bin'
                else:
                    arg += ['timeout', str(sure), komut, s.HEDEF.get(k.tur, 'esp32')]
                    cikti = 'sanal.merged.bin'
                p = subprocess.Popen(arg, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
                n = 0
                for satir in iter(lambda: p.stdout.readline(65536), ''):
                    n += 1
                    if n <= 3000: bildir(d='log', satir=satir.rstrip()[:400])
                p.wait()
                bin_ = os.path.join(dz, 'cikti', cikti)
                if p.returncode != 0:
                    return bildir(d='bitti', ok=False, satir='Derleme başarısız (%s)' % ('süre doldu' if p.returncode == 124 else 'kod %s' % p.returncode))
                try: b = kap_oku(bin_, FLASH_BOY)
                except OSError as e: log('derleme ciktisi', e); return bildir(d='bitti', ok=False, satir='Derleme çıktısı okunamadı')
                bildir(d='bitti', ok=True, sure=round(time.time() - t0), boyut=len(b))
                s.durum(k, 'kuruluyor', neden='derleme')
                s.imaj_bayt(k, b, 'birlesik')
            except Exception as e:
                log('derleme', e); bildir(d='bitti', ok=False, satir='Derleme hatası, tekrar dene')
            finally:
                shutil.rmtree(dz, ignore_errors=True)

    def bekci(s):
        while True:
            time.sleep(5)
            if getattr(s, 'kopus', 0) and time.time() - s.kopus > 600:
                for k in list(s.kartlar):
                    if k.oturum: log('sunucu 10 dk yok, oturum kapatiliyor', k.oturum[:8]); k.kapat()
            for k in list(s.kartlar):
                if k.oturum and time.time() - getattr(k, 'baslangic', time.time()) > SURE:
                    s.durum(k, 'bitti', neden='sure doldu'); k.kapat()
                elif not k.oturum and not k.hazir and time.time() - k.olusma > 600:
                    log('hazir olamadi, atiliyor', k.id); k.kapat()
            # Kod guncellendiyse (yayinla.sh) bosta bekleyen eski kartlari sessizce yenile; oturumdakilere dokunma
            try: kod = max(os.path.getmtime(os.path.join(KOD, f)) for f in ('kart.py', 'modeller.py', 'cydmodel.so'))
            except OSError: kod = 0
            for k in list(s.kartlar):
                if not k.oturum and not k.bitti and k.olusma < kod:
                    log('eski kodlu bos kart yenileniyor', k.id); k.kapat()
            s.doldur(); s.kapasite()

    def calis(s):
        s.doldur()
        threading.Thread(target=s.bekci, daemon=True).start()
        threading.Thread(target=s.ilke_donus, daemon=True).start()
        bekle = 2; hata = 0
        while True:
            adres = sunucular.simdiki(); ws = None
            try:
                ws = WS(adres.replace('https://', 'wss://').replace('http://', 'ws://') + '/api/sanal/kosturucu/ws', {'Authorization': 'Bearer ' + ANAHTAR, 'X-Kosturucu-Ad': AD})
                s.ws = ws; bekle = 2; hata = 0; s.kopus = 0
                log('sunucuya baglandi', adres); s.kapasite()
                while True:
                    s.mesaj(json.loads(s.ws.al()))
            except Exception as e:
                log('sunucu baglantisi:', e)
            if ws: ws.kapat()
            else:                              # baglanilamadi: siradaki siteyi beklemeden dene
                hata += 1; sunucular.sonraki(adres)
            s.ws = None
            # Baglanti kopunca oturumlar bitmez: sunucu (yayinda yeniden baslar) donunce kapasite raporuyla
            # geri sahiplenir. 10 dk donmezse bekci kapatir.
            if not getattr(s, 'kopus', 0): s.kopus = time.time()
            if not ws and hata % len(sunucular.ADRESLER): continue
            time.sleep(bekle); bekle = min(bekle * 2, 30)

    def ilke_donus(s):
        """Yedek siteye gecildiyse, ilk site saglam kaldiginda ve kullanilan kart yokken geri don."""
        while True:
            if sunucular.ilk_mi(): time.sleep(10); continue
            sunucular.ilki_bekle()
            if any(k.oturum for k in list(s.kartlar)): continue
            sunucular.ilke_don(); log('ilk site dondu'); ws = s.ws
            if ws: ws.kapat()


if __name__ == '__main__':
    if not ANAHTAR: sys.exit('CYD_SANAL_KOSTURUCU_ANAHTAR yok')
    Kosturucu().calis()

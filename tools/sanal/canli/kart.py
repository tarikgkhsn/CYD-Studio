#!/usr/bin/env python3
"""Canli sanal kart: gercek CYD Studio (ya da duz MicroPython) firmware'i lcgamboa QEMU'da
(PICSimLab ESP32 makinesi, libqemu-xtensa.so) pin duzeyinde kosar.

Kart pin/SPI/I2C/UART olaylarini modellere (modeller.py) verir; durum degisimleri saniyede
~8 kez toplu olarak kontrol soketine yazilir. Kontrol: unix soketinde satir satir JSON.

  kart.py --lib /opt/lcg/libqemu-xtensa.so --flash /var/tmp/flash.bin --soket /s/kart.sock \
          --tur cyd [--wifi]               # canli
  kart.py ... --kur paket.json             # altin goruntu: paketi yaz, cik

Giden (kart -> kosturucu):
  {"t":"hazir"}  {"t":"seri","d":"..."}  {"t":"pin","d":{"4":0,...}}  {"t":"pwm","d":{"26":[hz,%]}}
  {"t":"ekran","ad":"ili9341","w":240,"h":320,"x":0,"y":0,"rw":240,"rh":320,"z":"<zlib b64 RGB565>"}
  {"t":"ekran","ad":"ssd1306","w":128,"h":64,"z":"<zlib b64 sayfa bellegi>","ters":false,"acik":true}
  {"t":"http","n":1,"kod":200,"h":{...},"g":"<b64>"}  {"t":"hata","d":"..."}
Gelen (kosturucu -> kart):
  {"t":"seri","d":"..."}  {"t":"pin","g":0,"v":0}  {"t":"adc","g":34,"v":0..4095}
  {"t":"dokun","x":0..1,"y":0..1,"bas":true}  {"t":"reset"}   (guc kapat/ac kosturucuda)
  {"t":"cihaz","id":"b1","tur":"bmp280","adres":118}  {"t":"cihaz_sil","id":"b1"}
  {"t":"cihaz_ayar","id":"b1","d":{"sicaklik":30}}
  {"t":"http","n":1,"m":"GET","yol":"/api/status","h":{},"g":"<b64>"}
"""
import argparse, base64, ctypes, json, os, socket, sys, threading, time, zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modeller as M

NPIN = 40
W_PIN = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_int)
I2C = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint16)
SPI = ctypes.CFUNCTYPE(ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint16)
UART = ctypes.CFUNCTYPE(None, ctypes.c_uint8, ctypes.c_uint8)
RMT = ctypes.CFUNCTYPE(None, ctypes.c_uint8, ctypes.c_uint32, ctypes.c_uint32)


class Geri(ctypes.Structure):
    _fields_ = [('write_pin', W_PIN), ('dir_pin', W_PIN), ('i2c', I2C), ('spi', SPI),
                ('uart', UART), ('pinmap', ctypes.POINTER(ctypes.c_short)), ('rmt', RMT)]


# Kart turleri: dahili donanim. Pin numaralari boards/<kart>/cyd.py ile ayni.
TURLER = {
    'cyd': {'giris': {0: 1, 36: 1, 39: 0}, 'adc': {34: 1800},
            'ic': {14, 13, 12, 15, 2, 25, 32, 33, 39, 36, 18, 23, 19, 5}},
    'oled': {'giris': {0: 1}, 'adc': {}, 'ic': {21, 22, 4, 15}},
    'devkit': {'giris': {0: 1}, 'adc': {}, 'ic': set()},
    'c3': {'giris': {9: 1}, 'adc': {}, 'ic': {18, 19}},     # BOOT = GPIO9; 18/19 USB
}

# Cip farklari: QEMU makinesi, kutuphane, Wi-Fi aygiti, firmware adresi, GPIO sayisi, LEDC/RMT sinyal no.
CIPLER = {
    'esp32': {'makine': b'esp32-picsimlab', 'lib': 'libqemu-xtensa.so', 'wifi': 'esp32_wifi', 'pin': 40,
              'ledc': (71, 16), 'rmt': 87, 'ek': []},
    # C3 (RISC-V) acilisi deterministik zaman ister (-icount); LEDC yalniz 6 dusuk hizli kanal
    'c3': {'makine': b'esp32c3-picsimlab', 'lib': 'libqemu-riscv32.so', 'wifi': 'esp32c3_wifi', 'pin': 22,
           'ledc': (45, 6), 'rmt': 51, 'ek': [b'-icount', b'3']},
}


class Kart:
    def __init__(s, a):
        s.a = a; s.tur = TURLER[a.tur]; s.cip = CIPLER['c3' if a.tur == 'c3' else 'esp32']
        if os.path.basename(a.lib) != s.cip['lib']:
            a.lib = os.path.join(os.path.dirname(a.lib), s.cip['lib'])
        s.lib = ctypes.CDLL(a.lib)
        s.lib.qemu_picsimlab_get_internals.restype = ctypes.POINTER(ctypes.c_uint32)
        # Sik olaylar (pin, SPI ekran, bit bit dokunmatik, UART) C'de: cydmodel.so
        s.cm = ctypes.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cydmodel.so'))
        s.cm.cm_baslat.restype = ctypes.c_void_p
        s.cm.cm_baslat.argtypes = [ctypes.c_void_p] * 3
        s.cm.cm_degisen.restype = ctypes.c_uint64
        s.cm.cm_fb.restype = ctypes.POINTER(ctypes.c_uint8)
        s.cm.cm_dokun_okuma.restype = ctypes.c_uint32
        s.seri = bytearray(); s.kilit = threading.Lock()
        s.i2c = {}                          # adres -> model
        s.cihaz = {}                        # id -> model
        s.ekranlar = []; s.istemci = None; s.yaz_kilit = threading.Lock()
        s.hazir = False; s.giris = {}; s.adc_d = {}
        s.rmt = {}                          # kanal -> [bitler, son zaman]
        s.akis = True                       # ekran gonderilsin mi (izleyen yoksa False)
        s.asama = 'rom'; s.satir = b''; s.son = {'seri': time.time(), 'pin': 0, 'ekran': 0, 'kopru': 0}
        s.http_ok = None; s.http_son = 0; s.olay_say = {}
        s.kt = b''; s.kopru = {}; s.kopru_n = 0; s.kopru_kilit = threading.Lock(); s.kopru_sira = threading.Lock()   # USB koprusu (seri) istekleri
        s.ic = set(s.tur['ic'])
        s.ili = a.tur == 'cyd'
        if s.ili:
            s.cm.cm_ili(15, 2)
            s.cm.cm_dokunmatik(25, 32, 39, 33, 36)
        if a.tur == 'oled':
            o = M.Ssd1306(0x3C); s.i2c[0x3C] = o; s.ekranlar.append(o)
        s._geri()

    # ---- QEMU geri cagrilari: seyrek olanlar (I2C, RMT) Python'da ----
    def _geri(s):
        def i2c(bus, adr, ev):
            m = s.i2c.get(adr)
            if ev <= 2:                     # baslangic (okuma/yazma)
                if m is None: return 1      # NACK: boyle bir cihaz yok
                if ev != 0: m.baslat()
                return 0
            if m is None: return 0
            k = ev & 0xFF
            if k == 5: return m.yaz(ev >> 8)
            if k == 6: return m.oku() & 0xFF
            return 0

        def rmt(c, conf, v):
            # Bir RMT ogesi: sure0 (15 bit) | seviye0 | sure1 | seviye1. WS2812: yuksek sure uzunsa 1.
            d0 = v & 0x7FFF; l0 = (v >> 15) & 1; d1 = (v >> 16) & 0x7FFF
            k = s.rmt.setdefault(c, [[], 0])
            k[0].append(1 if (d0 > d1) == bool(l0) else 0); k[1] = time.time()

        s._py = (I2C(i2c), RMT(rmt))
        setpin = ctypes.cast(s.lib.qemu_picsimlab_set_pin, ctypes.c_void_p)
        g = s.cm.cm_baslat(setpin, ctypes.cast(s._py[0], ctypes.c_void_p), ctypes.cast(s._py[1], ctypes.c_void_p))
        s.cm.cm_saat(ctypes.cast(s.lib.qemu_clock_get_ns, ctypes.c_void_p))     # kartin sanal saati
        if hasattr(s.lib, 'qemu_picsimlab_set_pin_hizli'):
            s.cm.cm_hizli(ctypes.cast(s.lib.qemu_picsimlab_set_pin_hizli, ctypes.c_void_p))
        if s.cip['pin'] != NPIN:
            s.cm.cm_pin_sayisi.restype = ctypes.c_void_p
            g = s.cm.cm_pin_sayisi(s.cip['pin'])
        s.lib.qemu_picsimlab_register_callbacks(ctypes.c_void_p(g))

    def pin_deger(s, g):
        return s.cm.cm_pin(g)

    def seri_topla(s):
        b = ctypes.create_string_buffer(65536)
        n = s.cm.cm_uart(b, 65536)
        if n: s.seri += b.raw[:n]
        return n

    # ---- girisler ----
    def pin_sur(s, g, v):
        v = 1 if v else 0
        s.giris[g] = v
        s.lib.qemu_picsimlab_set_pin(g + 1, v)

    def girisleri_tazele(s):
        """Reset (acilis, EN, yazilim reset'i) GPIO giris seviyelerini sifirlar: BOOT ve dokunmatigin
        PENIRQ'su 0 kalirsa kart 'basili' sanar, dokunmatigi durmadan okur (bir cekirdek yer). Istenen
        seviyeleri ve ADC degerlerini duzenli olarak yeniden ver."""
        for g, v in list(s.giris.items()):
            s.lib.qemu_picsimlab_set_pin(g + 1, v)
        for g, v in list(s.adc_d.items()):
            k = (g if 0 <= g <= 4 else None) if s.a.tur == 'c3' else M.adc_kanal(g)
            if k is not None: s.lib.qemu_picsimlab_set_apin(k, v)

    def adc(s, g, v):
        k = (g if 0 <= g <= 4 else None) if s.a.tur == 'c3' else M.adc_kanal(g)
        if k is not None:
            s.adc_d[g] = max(0, min(4095, int(v)))
            s.lib.qemu_picsimlab_set_apin(k, s.adc_d[g])

    def seri_gonder(s, b):
        # uart_receive BQL'i kendisi almaz: almadan cagirmak QEMU'yu dusurur (tcg assert)
        # QEMU UART FIFO'su 128 bayt ve akis denetimi yok: kucuk parca, ara. Kartin koprusu stdin'i Python'da
        # bayt bayt okur; MicroPython'un stdin tamponu 260 bayt ve emule islemci yavas: 10 ms arayla (3,2 KB/sn)
        # kart mesgulken tampon tasiyor, bayt dusuyordu (olculdu 21 Ara 2026: kisilmis islemcide 24 istekten 10'u
        # kayboldu). 30 ms (~1 KB/sn) ile tasmiyor.
        for i in range(0, len(b), 32):
            x = bytes(b[i:i + 32])
            s.lib.bql_lock_impl(b'kart.py', 0)
            try: s.lib.qemu_picsimlab_uart_receive(0, x, len(x))
            finally: s.lib.bql_unlock()
            time.sleep(0.03)

    # ---- calistir ----
    def baslat(s):
        rom = os.path.dirname(os.path.abspath(s.a.lib)).encode()
        arg = [b'qemu', b'-M', s.cip['makine'], b'-nographic', b'-L', rom, b'-m', b'4M',
               # writethrough: kapatilinca yazilmamis flash kalmasin (uyenin karti saklanir)
               b'-drive', ('file=%s,if=mtd,format=raw,cache=writethrough' % s.a.flash).encode()] + s.cip['ek']
        if s.a.icount is not None and b'-icount' not in arg:
            # komut sayaci: kartin zamani yalniz komut isledikce ilerler; emulatorun takilmalarini kart gormez
            # (DHT22 gibi mikrosaniyelik tek tel protokolleri icin)
            arg += [b'-icount', ('shift=%d,sleep=on' % s.a.icount).encode()]
        # C3 + Wi-Fi: lcgamboa'nin makinesi MAC'i okumak icin eFuse'u kurulmadan sifirliyor (assert).
        # C3 yalniz duz MicroPython (panel yok): Wi-Fi'siz.
        if s.a.wifi and s.a.tur != 'c3':
            # restrict=on: kart internete cikamaz; yalniz kosturucu panele ulasir
            arg += [b'-nic', ('user,model=%s,restrict=on,hostfwd=tcp:127.0.0.1:%d-:80'
                               % (s.cip['wifi'], s.a.http_port)).encode()]
        s._argv = (ctypes.c_char_p * len(arg))(*arg)
        n0 = os.open(os.devnull, os.O_RDWR); os.dup2(n0, 0); os.dup2(n0, 1)
        hazir = threading.Event()

        def q():
            s.lib.qemu_init(len(arg), s._argv, None)
            for g, v in s.tur['giris'].items(): s.pin_sur(g, v)
            for g, v in s.tur['adc'].items(): s.adc(g, v)
            hazir.set()
            s.lib.qemu_main_loop()
            os._exit(0)
        threading.Thread(target=q, daemon=True).start()
        hazir.wait(60)

    def pwm(s):
        """LEDC kanallarina bagli pinler: {gpio: [hz, gorev %]}."""
        try:
            sec = s.lib.qemu_picsimlab_get_internals(2)
            conf = s.lib.qemu_picsimlab_get_internals(4)
            frek = s.lib.qemu_picsimlab_get_internals(5)
            gor = ctypes.cast(s.lib.qemu_picsimlab_get_internals(6), ctypes.POINTER(ctypes.c_float))
        except Exception:
            return {}
        d = {}; ilk, adet = s.cip['ledc']
        for g in range(min(34, s.cip['pin'])):
            sig = sec[g] & 0x1FF
            if ilk <= sig < ilk + adet:
                ch = sig - ilk
                t = (conf[ch] & 3) + (4 if ch >= 8 else 0)
                d[g] = [int(frek[t]), round(gor[ch], 1)]
        return d

    # ---- disari bildirim ----
    def gonder(s, m):
        c = s.istemci
        if c is None: return
        try:
            with s.yaz_kilit:
                c.sendall((json.dumps(m, separators=(',', ':')) + '\n').encode())
        except OSError:
            s.istemci = None

    def ili_paketi(s, hepsi=False):
        d = (ctypes.c_int * 9)(); s.cm.cm_ekran(d, 1 if hepsi else 0)
        w, h, x0, y0, x1, y1 = d[2], d[3], d[4], d[5], d[6], d[7]
        if x1 < x0 or y1 < y0: return None
        n = (x1 - x0 + 1) * (y1 - y0 + 1) * 2
        b = (ctypes.c_uint8 * n)(); s.cm.cm_kopyala(b, x0, y0, x1, y1)
        return {'t': 'ekran', 'ad': 'ili9341', 'w': w, 'h': h, 'x': x0, 'y': y0,
                'rw': x1 - x0 + 1, 'rh': y1 - y0 + 1, 'acik': bool(d[1]),
                'z': base64.b64encode(zlib.compress(bytes(b), 1)).decode()}

    def ekran_paketi(s, e, hepsi=False):
        k = e.kirli
        if not (k.var() or hepsi): return None
        k.temizle()
        return {'t': 'ekran', 'ad': 'ssd1306', 'id': getattr(e, 'id', ''), 'w': e.w, 'h': e.h,
                'acik': e.acik, 'ters': e.ters, 'z': base64.b64encode(zlib.compress(bytes(e.ram))).decode()}

    # ---- olaylar ve acilis asamalari (seri akistan) ----
    RESET = {'0x1': 'guc', '0x3': 'yazilim', '0xc': 'yazilim_cpu', '0x5': 'derin_uyku', '0x7': 'bekci_tg0',
             '0x8': 'bekci_tg1', '0x9': 'rtc_bekci', '0xf': 'brownout', '0x10': 'rtc_bekci_cpu'}

    def olay(s, tur, ayrinti=''):
        # ayni turden dakikada en cok 5 olay (Traceback yagmuru raporlari bogmasin)
        d = int(time.time() // 60); k = s.olay_say.get(tur)
        if k and k[0] == d and k[1] >= 5: return
        s.olay_say[tur] = [d, (k[1] + 1) if k and k[0] == d else 1]
        s.gonder({'t': 'olay', 'tur': tur, 'd': ayrinti[:300], 'asama': s.asama})

    def asama_kur(s, a):
        if a != s.asama:
            s.asama = a; s.gonder({'t': 'asama', 'd': a})

    def satir_coz(s, b):
        s.satir += b
        if b'\n' not in s.satir:
            if len(s.satir) > 4096: s.satir = s.satir[-1024:]
            if s.satir.endswith(b'>>> ') and s.asama != 'hazir': s.asama_kur('hazir')
            return
        *satirlar, s.satir = s.satir.split(b'\n')
        for x in satirlar:
            t = x.decode('utf-8', 'replace').strip()
            if t.startswith('rst:'):
                kod = t[4:].split()[0] if len(t) > 4 else '?'
                s.asama_kur('rom')
                if kod != '0x1':
                    # Sicak reset (machine.reset, bekci, panik sonrasi): lcgamboa'nin QEMU ici reseti Wi-Fi gibi
                    # aygitlari temiz sifirlamiyor, kart acilista takiliyor (21 Ara 2026). Gercek guc dongusu yap.
                    s.olay('reset', s.RESET.get(kod, kod) + ' | ' + t)
                    s.guc_dongusu(s.RESET.get(kod, kod))
            elif t.startswith('MicroPython v'): s.asama_kur('micropython')
            elif t.startswith('=== CYD Studio ==='): s.asama_kur('cyd')
            elif t.startswith('[ag]') and 'baglandi' in t: s.asama_kur('wifi')
            elif t.startswith('=== hazir ==='): s.asama_kur('hazir')
            elif 'Guru Meditation' in t or 'abort() was called' in t or 'panic' in t.lower() and 'core' in t.lower():
                s.olay('panik', t)
            elif t.startswith('[sunucu] !!!'): s.olay('sunucu_hatasi', t)
            elif 'MemoryError' in t: s.olay('bellek', t)
            elif t.startswith('Brownout'): s.olay('brownout', t)

    def guc_dongusu(s, neden):
        """Kosturucu ayni flash'la sogugu acar (dosyalar ve ayarlar kalir; RTC bellegi silinir)."""
        try:
            with open(os.path.join(os.path.dirname(s.a.soket), 'cikis'), 'w') as f: f.write('reset ' + neden)
        except OSError:
            pass
        s.gonder({'t': 'asama', 'd': 'rom', 'neden': neden})
        os._exit(75)

    def nabiz(s, cpu):
        n = time.time()
        s.gonder({'t': 'nabiz', 'cpu': cpu, 'asama': s.asama, 'akis': s.akis,
                  'seri': round(n - s.son['seri'], 1), 'pin': round(n - s.son['pin'], 1) if s.son['pin'] else None,
                  'ekran': round(n - s.son['ekran'], 1) if s.son['ekran'] else None, 'http': s.http_ok})

    def http_yokla(s):
        """CYD Studio'lu kartta dakikada bir hafif istek: kart cevap veriyor mu (emule Wi-Fi yavas: 10 sn).
        Emule Wi-Fi'den gelen istek karti ~5 sn donduruyor (projenin 1 sn'lik print'leri 6 sn araliga dustu,
        olculdu 22 Ara 2026): 15 sn'de bir yoklamak karti kendisi yavaslatiyordu. Kopru son bir dakikada
        cevap verdiyse kart ayakta, yoklanmaz."""
        import http.client
        while True:
            time.sleep(60)
            if not s.a.wifi or s.a.tur == 'c3' or s.asama != 'hazir': continue
            if time.time() - s.son['kopru'] < 60: s.http_ok = True; continue
            try:
                sn = 25 if s.a.icount is not None else 10      # hassas kip ~2 kat yavas
                c = http.client.HTTPConnection('127.0.0.1', s.a.http_port, timeout=sn)
                c.request('GET', '/api/caps'); c.getresponse().read(); ok = True
            except Exception:
                ok = False
            if s.http_ok is not False and not ok: s.olay('yanit_yok', 'kartin web sunucusu %d sn icinde cevap vermedi' % sn)
            s.http_ok = ok

    # ---- USB koprusu: panel istekleri seri porttan (emule Wi-Fi ~3 KB/sn; kartin seri cikisi sinirsiz) ----
    def kopru_ayikla(s, b):
        """~CYDP~/~CYDR~ satirlarini bekleyen isteklere ver, gerisini (konsol) dondur."""
        s.kt += b; cikis = b''
        while True:
            i = s.kt.find(b'\n')
            if i < 0: break
            satir, s.kt = s.kt[:i + 1], s.kt[i + 1:]
            t = satir.strip()
            if t.startswith(b'~CYDA~'):
                continue                         # govde parcasi onayi (buyuk govde Wi-Fi'den gider)
            if t.startswith(b'~CYDP~') or t.startswith(b'~CYDR~'):
                try:
                    _, tur, kim, veri = t.split(b'~', 3)
                    k = s.kopru.get(kim.decode())
                    if k is not None:
                        if veri: k['g'] += base64.b64decode(veri)
                        if tur == b'CYDR': k['bitti'].set(); s.son['kopru'] = time.time()
                except Exception:
                    pass
                continue
            cikis += satir
        # yarim satir: kopru cercevesinin basi olabilirse beklet, degilse (istem '>>> ') hemen ver
        if s.kt and not (s.kt.startswith(b'~') and (b'~CYD'.startswith(s.kt[:4]) or s.kt.startswith(b'~CYD'))):
            cikis += s.kt; s.kt = b''
        return cikis

    def http_kopru(s, m):
        """Istegi karta USB koprusu cercevesiyle gonder; cevap (ham HTTP) seri akistan toplanir. Kartin koprusu
        bir istegi bitirmeden yenisini almaz ve ust uste binen cerceveler bozuluyordu: istekler sirayla."""
        # Kuyrukta uzun bekleyen istegi tarayici coktan birakmistir: yigilmasin, hemen hata ver
        if not s.kopru_sira.acquire(timeout=15):
            raise TimeoutError('kopru mesgul')
        try:
            # Cerceve bozulabilir (kart mesgulken stdin tamponu tasar, bayt duser): cevap gelmez ya da kart
            # "usb kopru hatasi" (base64/JSON bozuk) der. Yarim satiri kapatip, tekrari guvenli istekte 2 kez daha dene.
            yol = (m.get('yol') or '/').split('?')[0]
            # Yalniz hizli ve tekrari zararsiz istekler: run/eval emulatorde 20 sn surebiliyor (kaynak donusumu),
            # kisa sure onlari "kayip" sayip ikinci kez gonderiyordu.
            guvenli = m.get('m', 'GET') == 'GET' or yol in ('/api/save', '/api/stop')
            for deneme in range(3):
                try:
                    kod, h, g = s._http_kopru(m)
                    if kod == 500 and g.startswith(b'usb kopru hatasi') and guvenli and deneme < 2:
                        raise TimeoutError('cerceve bozuk')
                    return kod, h, g
                except TimeoutError:
                    if not guvenli or deneme == 2: raise
                    s.seri_gonder(b'\n'); time.sleep(0.3)
        finally:
            s.kopru_sira.release()

    def _http_kopru(s, m):
        with s.kopru_kilit:
            s.kopru_n += 1; kim = 'k%d' % s.kopru_n
        k = {'g': b'', 'bitti': threading.Event()}; s.kopru[kim] = k
        yol, _, sorgu = (m.get('yol') or '/').partition('?')
        govde = base64.b64decode(m['g']) if m.get('g') else b''
        istek = {'m': m.get('m', 'GET'), 'p': yol, 'q': sorgu}
        try:
            if len(govde) > 1536:
                raise ValueError('buyuk govde koprude degil Wi-Fi\'den gider')
            if govde:
                istek['b'] = base64.b64encode(govde).decode()
            cerceve = b'~CYD~' + kim.encode() + b'~' + base64.b64encode(json.dumps(istek).encode()) + b'\n'
            s.seri_gonder(cerceve)
            # Cevap ya gelir ya cerceve kaybolmustur: 60 sn beklemek kuyrugu kilitliyordu. Kart islemesi icin pay
            # (kayit flash'a yazar) + cevabin seri hizinda gelmesi.
            sn = float(m.get('sn', 60))
            if istek['m'] == 'GET': sn = min(sn, 8.0)
            elif yol in ('/api/save', '/api/stop'): sn = min(sn, 15.0)
            if not k['bitti'].wait(sn):
                raise TimeoutError('kopru cevap vermedi')
            ham = k['g']; bas, _, g = ham.partition(b'\r\n\r\n')
            satirlar = bas.split(b'\r\n'); kod = int(satirlar[0].split()[1])
            h = {}
            for x in satirlar[1:]:
                a, _, v = x.decode('latin1').partition(':')
                if a.strip().lower() in ('content-type', 'cache-control'): h[a.strip()] = v.strip()
            return kod, h, g
        finally:
            s.kopru.pop(kim, None)

    def rgb_paketleri(s):
        """Biten WS2812 aktarimlari (30 ms sessizlik): kanal -> GPIO (RMT_SIG_OUT0 = 87), GRB -> RGB."""
        out = []
        for c, k in list(s.rmt.items()):
            if not k[0] or time.time() - k[1] < 0.03: continue
            bit = k[0]; k[0] = []
            bayt = [int(''.join(map(str, bit[i:i + 8])), 2) for i in range(0, len(bit) - 7, 8)]
            renk = [[bayt[i + 1], bayt[i], bayt[i + 2]] for i in range(0, len(bayt) - 2, 3)]
            sec = s.lib.qemu_picsimlab_get_internals(2)
            g = next((x for x in range(min(34, s.cip['pin'])) if sec[x] & 0x1FF == s.cip['rmt'] + c), -1)
            out.append({'t': 'rgb', 'g': g, 'd': renk[:256]})
        return out

    def bildir_dongu(s):
        son_pwm = {}; son_pin = {}; tur = 0; son_ekran = 0
        cpu0 = (os.times()[0] + os.times()[1], time.time())
        while True:
            time.sleep(0.04); tur += 1
            if tur % 12 == 0: s.girisleri_tazele()
            if tur % 50 == 0:                          # 2 sn: nabiz
                c = os.times(); c = (c[0] + c[1], time.time())
                s.nabiz(round(100 * (c[0] - cpu0[0]) / max(0.001, c[1] - cpu0[1]))); cpu0 = c
            if (s.seri_topla() or s.seri) and s.istemci is None:
                del s.seri[:-65536]          # dinleyen yok: sakla (acilis satirlari kaybolmasin)
            elif s.seri:
                b = s.kopru_ayikla(bytes(s.seri)); del s.seri[:]
                if b:
                    s.son['seri'] = time.time(); s.satir_coz(b)
                    if b'=== hazir ===' in b or b'>>> ' in b: s.hazir = True
                    s.gonder({'t': 'seri', 'd': b.decode('utf-8', 'replace')})
            m = s.cm.cm_degisen()
            if m:
                d = {}
                for x in range(NPIN):
                    if not (m >> x) & 1 or x in s.ic: continue
                    v = s.cm.cm_pin(x)
                    if son_pin.get(x) != v: d[str(x)] = v; son_pin[x] = v
                if d: s.gonder({'t': 'pin', 'd': d}); s.son['pin'] = time.time()
            if tur % 3 == 0:
                p = s.pwm()
                if p != son_pwm:
                    s.gonder({'t': 'pwm', 'd': {str(k): v for k, v in p.items()}}); son_pwm = p
            for r in s.rgb_paketleri(): s.gonder(r)
            if tur % 5 == 0:                           # 200 ms: durum bildiren I2C aygitlari
                for cid, o in list(s.cihaz.items()):
                    if hasattr(o, 'durum') and getattr(o, '_son', None) != o.surum:
                        o._son = o.surum; s.gonder({'t': 'cihaz_durum', 'id': cid, 'd': o.durum()})
            # ekran en cok ~16 kare/sn
            if s.akis and time.time() - son_ekran >= 0.06:
                son_ekran = time.time()
                if s.ili:
                    p = s.ili_paketi()
                    if p: s.gonder(p); s.son['ekran'] = son_ekran
                for e in list(s.ekranlar):
                    p = s.ekran_paketi(e)
                    if p: s.gonder(p); s.son['ekran'] = son_ekran

    # ---- kontrol ----
    def komut(s, m):
        t = m.get('t')
        if t == 'seri': s.seri_gonder(m.get('d', '').encode())
        elif t == 'pin': s.pin_sur(int(m['g']), int(m['v']))
        elif t == 'adc': s.adc(int(m['g']), int(m['v']))
        elif t == 'dokun' and s.ili: s.dokun(float(m['x']), float(m['y']), m.get('bas'))
        elif t == 'reset':
            s.guc_dongusu('en')
        elif t == 'cihaz' and m.get('tur') == 'hcsr04':
            d = m.get('d') or {}
            s.cihaz[m['id']] = ('hcsr04', int(m['trig']))
            s.cm.cm_hcsr04(int(m['trig']), int(m['echo']), int(float(d.get('mesafe', 30))))
            s.hc = (int(m['trig']), int(m['echo']))
        elif t == 'cihaz' and m.get('tur') == 'dht22':
            d = m.get('d') or {}; g = int(m['g'])
            s.cihaz[m['id']] = ('dht22', g)
            z = os.environ.get('DHT_ZAMAN')
            if z: s.cm.cm_dht_zaman(*[int(x) for x in z.split(',')])
            s.cm.cm_dht(g, int(float(d.get('nem', 45)) * 10), int(float(d.get('sicaklik', 24)) * 10))
        elif t == 'cihaz':
            sinif = M.I2C_TURLER.get(m.get('tur'))
            if sinif:
                o = sinif(int(m.get('adres') or 0) or sinif().adres)
                o.id = m['id']
                if m.get('d') and hasattr(o, 'ayarla'): o.ayarla(m['d'])
                s.cihaz[m['id']] = o; s.i2c[o.adres] = o
                if isinstance(o, M.Ssd1306): s.ekranlar.append(o)
        elif t == 'cihaz_sil':
            o = s.cihaz.pop(m.get('id'), None)
            if isinstance(o, tuple) and o[0] == 'hcsr04': s.cm.cm_hcsr04_sil()
            elif isinstance(o, tuple): s.cm.cm_dht_sil(o[1])
            elif o:
                if s.i2c.get(o.adres) is o: s.i2c.pop(o.adres)
                if o in s.ekranlar: s.ekranlar.remove(o)
        elif t == 'cihaz_ayar':
            o = s.cihaz.get(m.get('id')); d = m.get('d') or {}
            if isinstance(o, tuple) and o[0] == 'hcsr04': s.cm.cm_hcsr04(s.hc[0], s.hc[1], int(float(d.get('mesafe', 30))))
            elif isinstance(o, tuple): s.cm.cm_dht(o[1], int(float(d.get('nem', 45)) * 10), int(float(d.get('sicaklik', 24)) * 10))
            elif o and hasattr(o, 'ayarla'): o.ayarla(d)
        elif t == 'http':
            threading.Thread(target=s.http, args=(m,), daemon=True).start()
        elif t == 'akis':
            s.akis = bool(m.get('ekran', True))
            if s.akis: s.komut({'t': 'tum_ekran'})
        elif t == 'tum_ekran':
            if s.ili:
                p = s.ili_paketi(hepsi=True)
                if p: s.gonder(p)
            for e in s.ekranlar:
                p = s.ekran_paketi(e, hepsi=True)
                if p: s.gonder(p)

    def dokun(s, x, y, bas):
        """x, y: ekranda gorunen goruntude 0..1. CYD surucusunun (cyd.touch + xpt2046.touch) donusumunun
        tersi: ekran yonu -> dokunma yonu (_DOKUNMA_YON), iki ters cevirme, eksen degisimi, 300..3800."""
        d = (ctypes.c_int * 9)(); s.cm.cm_ekran_bak(d)
        yon = {0x40: 0, 0x20: 1, 0x80: 2, 0xE0: 3}.get(d[0] & 0xF7, 0)
        tr = (0, 3, 2, 1)[yon]
        if tr == 0: nx, ny = x, y
        elif tr == 1: ny, nx = x, 1.0 - y
        elif tr == 2: nx, ny = 1.0 - x, 1.0 - y
        else: ny, nx = 1.0 - x, y
        nx, ny = 1.0 - nx, 1.0 - ny
        hx, hy = int(300 + 3500 * ny), int(300 + 3500 * nx)
        if bas:
            if not getattr(s, 'basili', False):
                s.bas_zaman = time.time(); s.bas_okuma = s.cm.cm_dokun_okuma()
            s.basili = True; s.cm.cm_dokun(hx, hy, 1); s.pin_sur(36, 0)
            return
        # Tarayici tiklamasi milisaniyelik. Kart dokunmatigi kendi temposunda yoklar (kabuk bosta 100 ms'de bir,
        # yogunken daha seyrek): sabit bir sureyle birakmak tiklamayi kaybettiriyordu. Kart koordinati gercekten
        # okuyana kadar basili tut (en az 0.2 sn, en cok 3 sn).
        bas_okuma = getattr(s, 'bas_okuma', 0)
        def birak():
            t0 = time.time()
            while time.time() - t0 < 3 and (time.time() - s.bas_zaman < 0.2 or s.cm.cm_dokun_okuma() == bas_okuma):
                time.sleep(0.02)
            if not s.basili: return
            s.basili = False; s.cm.cm_dokun(hx, hy, 0); s.pin_sur(36, 1)
        threading.Thread(target=birak, daemon=True).start()

    STATIK = {'/': 'index.html', '/index.html': 'index.html', '/docs.md': 'docs.md', '/docs_en.md': 'docs_en.md'}

    def http(s, m):
        import http.client
        # Emule Wi-Fi ~3 KB/sn tasiyor: 107 KB'lik panel sayfasi 36 sn surerdi. Statik dosyalar kartin
        # kurulum paketindekiyle ayni (altin goruntu o paketle kuruldu): koşturucu dogrudan verir.
        ad = s.STATIK.get((m.get('yol') or '/').split('?')[0]) if m.get('m', 'GET') == 'GET' else None
        if ad and s.a.paket:
            try:
                if not hasattr(s, '_paket'): s._paket = json.load(open(s.a.paket)).get('dosyalar') or {}
                v = s._paket.get(ad)
                if v is not None:
                    tip = 'text/html; charset=utf-8' if ad.endswith('.html') else 'text/markdown; charset=utf-8'
                    s.gonder({'t': 'http', 'n': m.get('n'), 'kod': 200, 'h': {'Content-Type': tip},
                              'g': base64.b64encode(v.encode()).decode()})
                    return
            except Exception:
                pass
        # Yol secimi (olculdu 21 Ara 2026): /api/status Wi-Fi'de 6-18 sn, koprude 0.2 sn; kucuk istekler
        # koprude ayni ya da daha hizli. Karta giden yon (QEMU UART FIFO) yavas ve kart govde parcalarini
        # onayla aliyor: 1.5 KB'tan buyuk govdeli istekler Wi-Fi'den (2.7 KB kayit ~2.5 sn).
        yolak = m.get('yolak', s.a.yolak)
        if yolak == 'oto':
            buyuk = len(m.get('g') or '') * 3 // 4 > 1536
            yolak = 'wifi' if buyuk and s.a.wifi and s.a.tur != 'c3' else 'kopru'   # C3: Wi-Fi modeli yok
        if yolak == 'kopru':
            try:
                kod, h, g = s.http_kopru(m)
                s.gonder({'t': 'http', 'n': m.get('n'), 'kod': kod, 'h': h, 'g': base64.b64encode(g).decode()})
            except Exception as e:
                s.gonder({'t': 'http', 'n': m.get('n'), 'kod': 502, 'h': {'Content-Type': 'text/plain'},
                          'g': base64.b64encode(('kart cevap vermedi (kopru): %r' % e).encode()).decode()})
            return
        try:
            c = http.client.HTTPConnection('127.0.0.1', s.a.http_port, timeout=float(m.get('sn', 60)))
            g = base64.b64decode(m['g']) if m.get('g') else None
            c.request(m.get('m', 'GET'), m.get('yol', '/'), body=g, headers=m.get('h') or {})
            r = c.getresponse(); b = r.read()
            s.gonder({'t': 'http', 'n': m.get('n'), 'kod': r.status,
                      'h': {k: v for k, v in r.getheaders() if k.lower() in ('content-type', 'cache-control')},
                      'g': base64.b64encode(b).decode()})
        except Exception as e:
            s.gonder({'t': 'http', 'n': m.get('n'), 'kod': 502, 'h': {'Content-Type': 'text/plain'},
                      'g': base64.b64encode(('kart cevap vermedi: %r' % e).encode()).decode()})

    def sunucu(s):
        yol = s.a.soket
        try: os.unlink(yol)
        except OSError: pass
        sv = socket.socket(socket.AF_UNIX); sv.bind(yol); sv.listen(1)
        while True:
            c, _ = sv.accept(); s.istemci = c
            s.gonder({'t': 'merhaba', 'tur': s.a.tur, 'hazir': s.hazir, 'asama': s.asama})
            s.komut({'t': 'tum_ekran'})
            tampon = b''
            while True:
                try: x = c.recv(65536)
                except OSError: x = b''
                if not x: break
                tampon += x
                while b'\n' in tampon:
                    satir, tampon = tampon.split(b'\n', 1)
                    try: s.komut(json.loads(satir))
                    except Exception as e: s.gonder({'t': 'hata', 'd': repr(e)[:200]})
            s.istemci = None


# ---- altin goruntu: kurulum paketini ham REPL'den yaz ----
def kur(k, paket, ek_ayar):
    def bekle(isaret, sn):
        t = time.time()
        while time.time() - t < sn:
            k.seri_topla()
            if isaret in k.seri: return True
            time.sleep(0.05); k.girisleri_tazele()
        return False

    def ham(kod):
        k.seri_topla(); k.seri.clear(); k.seri_gonder(kod.encode() + b'\x04')
        if not bekle(b'\x04>', 120): raise RuntimeError('ham REPL cevap vermedi: %r' % bytes(k.seri[-200:]))
        out = bytes(k.seri)
        if b'Traceback' in out: raise RuntimeError(out.decode('utf-8', 'replace')[-400:])
    if not bekle(b'>>> ', 240): raise RuntimeError('REPL gelmedi: %r' % bytes(k.seri[-300:]))
    time.sleep(1); k.seri_topla(); k.seri.clear(); k.seri_gonder(b'\r\x03\x03\x01')
    if not bekle(b'raw REPL', 20): raise RuntimeError('ham REPL acilmadi')
    p = json.load(open(paket)) if paket else {'dosyalar': {}, 'ayar': {}}
    dos = dict(p.get('dosyalar') or {})
    ayar = dict(p.get('ayar') or {}); ayar.update(ek_ayar)
    if paket: dos['config.json'] = json.dumps(ayar)
    for ad, icerik in dos.items():
        veri = icerik.encode() if isinstance(icerik, str) else icerik
        ham("f=open('/%s','wb')" % ad)
        for i in range(0, len(veri), 768):
            ham("import ubinascii;f.write(ubinascii.a2b_base64('%s'))" % base64.b64encode(veri[i:i + 768]).decode())
        ham('f.close()')
        sys.stderr.write('yazildi %s %d\n' % (ad, len(veri)))
    for ad, icerik in (p.get('ornekler') or {}).items():
        pass   # ornekler Atolye/panelden gelir; altin goruntu sade kalir
    ham("import os;os.sync() if hasattr(os,'sync') else None;print(os.listdir('/'))")
    k.seri_topla()
    sys.stderr.write(bytes(k.seri).decode('utf-8', 'replace') + '\n')
    time.sleep(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lib', required=True); ap.add_argument('--flash', required=True)
    ap.add_argument('--soket', default='/s/kart.sock'); ap.add_argument('--tur', default='cyd')
    ap.add_argument('--wifi', action='store_true'); ap.add_argument('--http-port', type=int, default=18080)
    ap.add_argument('--kur'); ap.add_argument('--bos', action='store_true', help='paketsiz, duz MicroPython')
    ap.add_argument('--ayar', default='{}')
    ap.add_argument('--paket', help='panelin statik dosyalari icin kurulum paketi (json)')
    ap.add_argument('--icount', type=int, help='komut sayaci (shift): zamanlamaya duyarli moduller icin')
    ap.add_argument('--yolak', default='oto', choices=('oto', 'wifi', 'kopru'), help='panel istekleri: emule Wi-Fi ya da USB koprusu')
    a = ap.parse_args()
    k = Kart(a); k.baslat()
    if a.kur or a.bos:
        try:
            kur(k, a.kur, json.loads(a.ayar)); sys.stderr.write('KURULDU\n')
        except Exception as e:
            sys.stderr.write('KURULUM HATASI %s\n' % e); os._exit(2)
        os._exit(0)
    threading.Thread(target=k.bildir_dongu, daemon=True).start()
    threading.Thread(target=k.http_yokla, daemon=True).start()
    k.sunucu()


if __name__ == '__main__':
    main()

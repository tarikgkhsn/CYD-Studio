# bulut.py - Cihazlarim / uzaktan kontrol (cyd.nuvaka.com).
#
# Kart, wss://cyd.nuvaka.com/mqtt adresine (443) TEK bir
# TLS baglantisi acar ve bunun icinden MQTT konusur. Sunucuda yeni port yok,
# sunucunun IP'si gorunmez; sertifika kokleri kokler.py'de (dogrulamali).
#
# RAM (sahibin karari: ayar acikken EN AZ RAM):
#   * Ayar kapaliyken bu modul hic import edilmez.
#   * Kendi is parcacigi yok: panelin bos tur kancasinda (srv.bosta) yoklanir.
#   * Tek TLS baglantisi (~5 KB dahili DRAM, olculdu), kucuk tamponlar.
#   * WebSocket ve MQTT burada elle yazildi (umqtt soketi kendisi acar,
#     araya WebSocket koyamazdik); kod gomulu, flash'ta durur.
#
# Konular (sunucu ACL'i yalniz bunlara izin verir):
#   cyd/d/<id>/i          komutlar (kart dinler)
#   cyd/d/<id>/o/durum    durum, kalici (retain); koparsa vasiyet: cevrimici=false
#   cyd/d/<id>/o/yanit    komut cevabi ({"n": istek no, ...})
#   cyd/d/<id>/o/log      canli log (yalniz sitede biri izlerken)
#
# Esleme: sitede "Cihaz ekle" 8 haneli kod verir; kod karta girilir
# (panel > Ayarlar > Bulut, ekran kabugu, ya da seri: import bulut;
# bulut.esle('12345678')). Kart kimligini ve anahtarini alip config'e yazar.
import json
import time
import gc
import socket

SUNUCU = 'cyd.nuvaka.com'
SURUM = 1
# Ana ad yanit vermezse sirayla denenir: DNS'in dusen siteyi listeden
# cikarmasini beklemeden otekine gecilir (sertifika dort adi da kapsar).
YEDEKLER = ('tr.' + SUNUCU, 'pl.' + SUNUCU, 'ca.' + SUNUCU)


def _ayar():
    import settings
    return settings


def _baglan_tls(sunucu, zaman_asimi=10):
    import tls
    from kokler import KOKLER
    ai = socket.getaddrinfo(sunucu, 443)[0][-1]
    s = socket.socket()
    s.settimeout(zaman_asimi)
    try:
        s.connect(ai)
        ctx = tls.SSLContext(tls.PROTOCOL_TLS_CLIENT)
        ctx.verify_mode = tls.CERT_REQUIRED
        ctx.load_verify_locations(KOKLER.encode())
        return ctx.wrap_socket(s, server_hostname=sunucu)
    except Exception:
        s.close()
        raise


def _yerel(h):
    p = h.split('.')
    return len(p) == 4 and (p[0] in ('10', '127') or h.startswith('192.168.') or
                            (p[0] == '172' and 16 <= int(p[1]) <= 31))


def _kart():
    try:
        import runtime
        o = runtime.ozellikler()
        if o.get('platform') == 'esp8266':
            return 'nodemcu'
        if o.get('display') is not False and o.get('touch') is False:
            return 'oled'
    except Exception:
        pass
    return 'cyd'


# ---------------------------------------------------------------- esleme
def esle(kod, ad=None):
    """Sitedeki 8 haneli kodla karti hesaba bagla. Basarida True; anahtar
    config.json'a yazilir ve bulut acilir (yeniden baslatinca baglanir)."""
    kod = ''.join(c for c in str(kod) if c.isdigit())
    if len(kod) != 8:
        raise ValueError('kod 8 haneli olmali')
    S = _ayar()
    sunucu = S.get('bulut_sunucu', SUNUCU) or SUNUCU
    govde = json.dumps({'kod': kod, 'kart': _kart(),
                        'ad': ad or S.get('hostname', '') or ''}).encode()
    ss = _baglan_tls(sunucu, 15)
    try:
        ss.write(('POST /api/cihaz/esle HTTP/1.0\r\nHost: %s\r\nUser-Agent: '
                  'cyd-studio\r\nContent-Type: application/json\r\n'
                  'Content-Length: %d\r\n\r\n' % (sunucu, len(govde))).encode())
        ss.write(govde)
        veri = b''
        while len(veri) < 4096:
            p = ss.read(512)
            if not p:
                break
            veri += p
    finally:
        ss.close()
    bas, _, govde = veri.partition(b'\r\n\r\n')
    try:
        durum = int(bas.split(b' ', 2)[1])
    except Exception:
        durum = 0
    if durum != 200:
        try:
            hata = json.loads(govde).get('error')
        except Exception:
            hata = durum
        raise OSError('esleme reddedildi: %s' % hata)
    r = json.loads(govde)
    S.save(bulut=True, bulut_id=r['id'], bulut_anahtar=r['anahtar'],
           bulut_ws=r.get('ws', ''))
    return True


def unut():
    """Karti hesaptan ayir: anahtar silinir, bulut kapanir."""
    _ayar().save(bulut=False, bulut_id='', bulut_anahtar='', bulut_ws='')


def durumu():
    S = _ayar()
    return {'acik': bool(S.get('bulut', False)),
            'eslenmis': bool(S.get('bulut_id', '')),
            'id': S.get('bulut_id', ''),
            'bagli': bool(_tek and _tek.bagli()),
            'not': _tek.not_ if _tek else ''}


_tek = None


# ---------------------------------------------------------------- baglanti
def _uzunluk(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | 0x80 if n else b)
        if not n:
            return out


def _metin(s):
    if isinstance(s, str):
        s = s.encode()
    return bytes((len(s) >> 8, len(s) & 0xFF)) + s


class _Tunel:
    """Panelin isleyicisine baglanti yerine verilir: yazilanlari biriktirip
    ~3 KB'lik parcalar halinde 'o/http' ile siteye yollar."""
    PARCA = 3072

    def __init__(self, b, n):
        self.bulut = b
        self.n = n
        self.i = 0
        self.b = bytearray()
        self.bitti = False

    def write(self, v):
        # Buyuk tek yazma (ornegin dosyanin tamami) da PARCA'lik mesajlara
        # bolunur: tek dev mesaj karti ve broker'i zorlar.
        mv = memoryview(v)
        while len(mv):
            k = min(len(mv), self.PARCA - len(self.b))
            self.b.extend(mv[:k])
            mv = mv[k:]
            if len(self.b) >= self.PARCA:
                self._yolla(False)
        return len(v)

    def _yolla(self, son):
        # JSON elle kurulur: base64 metni kopyalanmadan (sondaki \n haric)
        # dogrudan gonderilir; parca basina tek ~4 KB'lik ayirma.
        import binascii
        v = binascii.b2a_base64(self.b)
        self.b = bytearray()
        bas = ('{"n":"%s","i":%d,"v":"' % (self.n, self.i)).encode()
        self.i += 1
        self.bulut.yayinla('http', None, parcalar=(
            bas, memoryview(v)[:-1], b'","son":1}' if son else b'"}'))

    def bitir(self, kapaniyor=False):
        if self.bitti:
            return
        self.bitti = True
        self._yolla(True)
        if kapaniyor:                   # kart yeniden basliyor
            self.bulut.yayinla('durum', {'cevrimici': False, 'yeniden': True}, kalici=True)
            time.sleep_ms(600)

    def settimeout(self, t):
        pass

    def close(self):
        pass


class Bulut:
    CANLI = 50          # sn: MQTT keepalive (aradaki vekiller bos baglantiyi keser)

    def __init__(self, mgr):
        S = _ayar()
        self.mgr = mgr
        self.id = S.get('bulut_id', '')
        self.anahtar = S.get('bulut_anahtar', '')
        ws = S.get('bulut_ws', '') or 'wss://%s/mqtt' % SUNUCU
        sema, _, ws = ws.partition('://')
        adres, _, yol = ws.partition('/')
        self.sunucu, _, port = adres.partition(':')
        self.yol = '/' + yol
        # Sifresiz ws:// YALNIZ yerel agdaki bir test sunucusuna (gelistirme);
        # internete giden baglanti her zaman wss:// (TLS, dogrulamali).
        self.tls = not (sema == 'ws' and _yerel(self.sunucu))
        self.port = int(port) if port else (443 if self.tls else 80)
        self.kok = 'cyd/d/%s/' % self.id
        self.s = None
        self._al = bytearray()        # gelen WebSocket baytlari
        # Okuma tamponu bir kez ayrilir: read(n) veri olmasa bile her
        # cagrida n baytlik yeni tampon ayirip cope atiyordu (bos kartta
        # saniyede ~12 KB cop, Python RAM testere disi).
        self._tampon = bytearray(256)
        self._son_bak = 0
        self._mq = bytearray()        # WebSocket'ten cikan MQTT baytlari
        self._iri = False             # _al/_mq buyudu: bosalinca yenilenecek
        # ilk deneme acilistan 3 sn sonra: panel once ayaga kalksin
        self._sonraki = time.ticks_add(time.ticks_ms(), 3000)
        self.bitti = False
        self._bagli_zaman = 0
        self._bekle = 5000
        self._hata = 0                # ust uste basarisiz deneme / kopma
        self._ping = 0                # cevabi beklenen PINGREQ'in zamani
        self._son_gelen = 0
        self._son_giden = 0
        self._son_durum = ''
        self._durum_zaman = 0
        self._log_bitis = 0
        self._log_seq = 0
        self._log_zaman = 0
        self._ekran = None            # ekran izleyici (yalniz biri izlerken)
        self._http = None             # site uzerinden panel: parca parca gelen govde (n, bytearray)
        self._ekran_bitis = 0
        self._saat_bekle = 0
        self._olcum_zaman = time.ticks_ms()
        self.not_ = ''

    def _saat_var(self, simdi):
        """TLS sertifikasi tarihe bakar: saat 2000'deyken baglanmak hep
        'certificate validity starts in the future' verir ve her hata
        beklemeyi ikiye katlar (acilista ~40 sn cevrimdisi, olculdu). Saat
        yoksa NTP'yi kendimiz isteriz (3 sn'den 30 sn'ye uzayan aralikla);
        bu bekleme baglanti hatasi sayilmaz."""
        if time.localtime()[0] >= 2025:
            self._saat_bekle = 0
            return True
        try:
            import settings
            if not settings.get('ntp', True):
                return True                 # NTP kapali: saati baska yol kurar
            import netmgr
            if netmgr.saat_ayarla(sessiz=True):
                self._saat_bekle = 0
                return True
        except Exception:
            pass
        self._saat_bekle = min(max(self._saat_bekle * 2, 3000), 30000)
        self._sonraki = time.ticks_add(simdi, self._saat_bekle)
        if self.not_ != 'saat bekleniyor (NTP)':
            self._yaz('saat bekleniyor (NTP)')
        return False

    def bagli(self):
        return self.s is not None

    def _yaz(self, msg):
        self.not_ = msg
        try:
            self.mgr.push('bulut', msg)
        except Exception:
            pass

    # ----------------------------------------------------- WebSocket
    def _ws_gonder(self, veri):
        # Istemci cerceveleri maskeli olmali (RFC 6455); maske anahtari 0:
        # yuk kopyalanip XOR'lanmaz (RAM ve sure). Gizlilik TLS'ten gelir.
        n = len(veri)
        if n < 126:
            bas = bytes((0x82, 0x80 | n, 0, 0, 0, 0))
        else:
            bas = bytes((0x82, 0x80 | 126, n >> 8, n & 0xFF, 0, 0, 0, 0))
        self._gonder(bas)
        self._gonder(veri)
        self._son_giden = time.ticks_ms()

    # Soket BLOKE ETMEYEN modda: MicroPython'da read(n) bloke modda n baytin
    # TAMAMINI bekler (6 baytlik CONNACK icin 64 isteyince zaman asimi).
    # Bloke etmeyen read() o an ne varsa verir, yoksa None. Yazma da yarim
    # kalabilir; kalan kisim sure dolana kadar yeniden denenir.
    def _gonder(self, b):
        mv = memoryview(b)
        t0 = time.ticks_ms()
        while len(mv):
            n = self.s.write(mv)
            if n:
                mv = mv[n:]
                continue
            if time.ticks_diff(time.ticks_ms(), t0) > 10000:
                raise OSError('yazma zaman asimi')
            time.sleep_ms(5)

    def _bekle_oku(self, n, sure=10000):
        t0 = time.ticks_ms()
        while True:
            p = self.s.read(n)
            if p:
                return p
            if p == b'':
                raise OSError('baglanti kapandi')
            if time.ticks_diff(time.ticks_ms(), t0) > sure:
                raise OSError('cevap zaman asimi')
            time.sleep_ms(10)

    def _el_sikis(self):
        import os
        import binascii
        anahtar = binascii.b2a_base64(os.urandom(16)).strip().decode()
        self._gonder(('GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n'
                      'Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n'
                      'Sec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: '
                      'mqtt\r\nUser-Agent: cyd-studio\r\n\r\n'
                      % (self.yol, self.sunucu, anahtar)).encode())
        bas = b''
        while b'\r\n\r\n' not in bas:
            bas += self._bekle_oku(128)
            if len(bas) > 2048:
                raise OSError('ws: baslik cok uzun')
        bas, _, artik = bas.partition(b'\r\n\r\n')
        if b' 101 ' not in bas.split(b'\r\n', 1)[0]:
            raise OSError('ws: %s' % bas.split(b'\r\n', 1)[0].decode())
        self._al[:] = artik

    def _ws_cozu(self):
        """Gelen tampondaki tam cerceveleri MQTT tamponuna aktarir."""
        a = self._al
        while len(a) >= 2:
            op = a[0] & 0x0F
            n = a[1] & 0x7F
            i = 2
            if n == 126:
                if len(a) < 4:
                    return
                n = (a[2] << 8) | a[3]
                i = 4
            elif n == 127:
                raise OSError('ws: cerceve cok buyuk')
            if a[1] & 0x80:             # sunucu maskelememeli
                raise OSError('ws: maskeli cerceve')
            if len(a) < i + n:
                return
            if op in (0, 1, 2):
                self._mq.extend(a[i:i + n])
            elif op == 8:
                raise OSError('ws: sunucu kapatti')
            elif op == 9:               # ping -> pong
                self._gonder(bytes((0x8A, 0x80 | n, 0, 0, 0, 0)) + a[i:i + n])
            a[:] = a[i + n:]

    # --------------------------------------------------------- MQTT
    def _paket(self, tur, govde):
        self._ws_gonder(bytes((tur,)) + _uzunluk(len(govde)) + govde)

    def yayinla(self, alt, veri, kalici=False, parcalar=None):
        """veri: dict/bytes; parcalar: art arda gonderilecek bayt parcalari
        (birlestirilmez). Butun ayirmalar yazmadan ONCE yapilir: bellek
        yetmezse hata cagirana gider, baglanti kopmaz (eskiden konu+yuk+paket
        birlestirmesi 4 KB'lik mesajda bellek hatasi verip buluta yeniden
        baglaniyordu, o arada site istekleri 503 aliyordu - olculdu)."""
        if self.s is None:
            return False
        if parcalar is None:
            if not isinstance(veri, (bytes, bytearray)):
                veri = json.dumps(veri).encode()
            parcalar = (veri,)
        konu = _metin(self.kok + 'o/' + alt)
        n = len(konu)
        for p in parcalar:
            n += len(p)
        bas = bytes((0x30 | (1 if kalici else 0),)) + _uzunluk(n)
        n += len(bas)
        ws = bytes((0x82, 0x80 | n, 0, 0, 0, 0)) if n < 126 else \
            bytes((0x82, 0x80 | 126, n >> 8, n & 0xFF, 0, 0, 0, 0))
        try:
            self._gonder(ws)
            self._gonder(bas)
            self._gonder(konu)
            for p in parcalar:
                self._gonder(p)
            self._son_giden = time.ticks_ms()
            return True
        except Exception as e:
            self._kop(e)
            return False

    def _adres(self):
        """Siradaki sunucu. Kopunca ilk deneme yine ana ada: DNS en yakin
        siteyi verir. O da olmazsa siteler adlariyla, sonra basa.
        Kendi sunucusunu yazan (bulut_ws) hep yalniz onu dener."""
        if self.sunucu != SUNUCU or not self.tls:
            return self.sunucu
        i = max(self._hata - 1, 0) % (len(YEDEKLER) + 1)
        return YEDEKLER[i - 1] if i else SUNUCU

    def _baglan(self):
        adres = self._adres()
        self._yaz('baglaniyor: %s' % adres)
        if self.tls:
            self.s = _baglan_tls(adres)
            self.s.setblocking(False)
        else:
            s = socket.socket()
            s.settimeout(10)
            try:
                s.connect(socket.getaddrinfo(self.sunucu, self.port)[0][-1])
            except Exception:
                s.close()
                raise
            s.setblocking(False)
            self.s = s
        try:
            self._el_sikis()
            vasiyet = json.dumps({'cevrimici': False})
            bayrak = 0x80 | 0x40 | 0x20 | 0x04 | 0x02   # kullanici, sifre, vasiyet kalici, vasiyet, temiz oturum
            govde = (b'\x00\x04MQTT\x04' + bytes((bayrak, 0, self.CANLI)) +
                     _metin(self.id) + _metin(self.kok + 'o/durum') +
                     _metin(vasiyet) + _metin(self.id) + _metin(self.anahtar))
            self._paket(0x10, govde)
            # CONNACK bekle (bloke, en cok 10 sn)
            t0 = time.ticks_ms()
            while len(self._mq) < 4:
                self._al.extend(self._bekle_oku(64))
                self._ws_cozu()
                if time.ticks_diff(time.ticks_ms(), t0) > 10000:
                    raise OSError('connack zaman asimi')
            if self._mq[0] != 0x20 or self._mq[3] != 0:
                raise OSError('broker reddetti (kod %d)' % self._mq[3])
            self._mq[:] = self._mq[4:]
            self._paket(0x82, b'\x00\x01' + _metin(self.kok + 'i') + b'\x00')
        except Exception:
            self._kapat()
            raise
        self._son_gelen = time.ticks_ms()
        self._bagli_zaman = self._son_gelen
        self._ping = 0
        self._son_durum = ''
        self._yaz('bagli')
        try:
            import runtime
            if runtime._paylasilan_proje:
                runtime._abone_degisti[0] = True   # yeniden baglaninca abonelikler tazelensin
        except Exception:
            pass
        self._durum_yolla(True)

    def _kapat(self):
        try:
            self.s.close()
        except Exception:
            pass
        self.s = None
        self._al = bytearray()
        self._mq = bytearray()
        if self._ekran is not None:    # izleyici baglantiyla gider
            self._ekran_kapat()
        gc.collect()

    def _kop(self, e):
        simdi = time.ticks_ms()
        # Bir dakikadan uzun suren baglanti saglam sayilir: bekleme basa doner.
        # Hemen kopan baglanti hata sayilir ki kart ayni siteye asilmasin.
        if self.s is not None and time.ticks_diff(simdi, self._bagli_zaman) > 60000:
            self._bekle = 5000
            self._hata = 0
        self._kapat()
        self._hata += 1
        # Her site bir kez denenene kadar kisa beklenir, sonra ikiye katlanir
        # (en cok 5 dk). Rastgele pay: sunucu donunce kartlar ayni anda gelmesin.
        import os
        sure = self._bekle + os.urandom(1)[0] * self._bekle // 1024
        self._sonraki = time.ticks_add(simdi, sure)
        self._yaz('koptu (%s), %d sn sonra yeniden' % (e, sure // 1000))
        if self._hata > len(YEDEKLER) + 1:
            self._bekle = min(self._bekle * 2, 300000)

    def _mqtt_cozu(self):
        m = self._mq
        while len(m) >= 2:
            n = 0
            k = 0
            i = 1
            while True:
                if i >= len(m):
                    return
                b = m[i]
                n |= (b & 0x7F) << k
                k += 7
                i += 1
                if not b & 0x80:
                    break
            if len(m) < i + n:
                return
            tur = m[0] & 0xF0
            if tur == 0x30:
                tl = (m[i] << 8) | m[i + 1]
                bas = i + 2 + tl + (2 if m[0] & 0x06 else 0)
                yuk = bytes(m[bas:i + n])
                m[:] = m[i + n:]
                self._komut(yuk)
                continue
            m[:] = m[i + n:]            # SUBACK, PINGRESP vb.

    # ------------------------------------------------------- komutlar
    def _komut(self, yuk):
        try:
            k = json.loads(yuk)
        except Exception:
            return
        op = k.get('op')
        c = {'n': k.get('n', ''), 'ok': True}
        m = self.mgr
        try:
            if op == 'liste':
                # Sayfali: adlar ucuz (ilistdir), boyut icin yalniz istenen
                # sayfadaki dosyalara bakilir (FAT'te her stat klasoru tarar).
                import store
                import os
                b = store.base()
                adlar = [e for e in os.ilistdir(b) if e[1] != 0x4000]
                adlar.sort(key=lambda e: (not e[0].endswith('.py'), e[0].lower()))
                adet = max(1, min(int(k.get('adet', 80)), 80))
                bas = max(0, int(k.get('sayfa', 0))) * adet
                c['toplam'] = len(adlar)
                c['dosyalar'] = [[e[0], e[3] if len(e) > 3 and e[3] >= 0 else os.stat(b + '/' + e[0])[6]]
                                 for e in adlar[bas:bas + adet]]
                del adlar
                c['calisan'] = [j.name for j in m.running_jobs()]
            elif op == 'calistir':
                import store
                ad = store.safe(k.get('ad', ''))
                if m.mod_bul(ad) == 'solo':
                    raise ValueError('solo projeler uzaktan baslatilamaz')
                p = store.path(ad)
                import os
                os.stat(p)
                c['ok'], c['hata'] = m.start(ad, p)
            elif op == 'durdur':
                c['ok'], c['hata'] = m.stop(k.get('ad', ''))
            elif op == 'hepsini_durdur':
                c['durdu'] = m.stop_all()
            elif op == 'durum':
                c['durum'] = self._durum()
            elif op == 'ayarlar':
                import server
                c['ayarlar'] = server.ayarlar(m)
            elif op == 'ayar':
                import server
                a = k.get('a')
                if not isinstance(a, dict):
                    raise ValueError('ayar yok')
                c['kaydedilen'], c['yeniden'] = server.ayar_uygula(a, m, True)
            elif op == 'deger':
                # cyd.olcum: dinlenen bir olcumun yeni degeri (cevap yollanmaz)
                import runtime
                kk = k.get('k', '')
                if kk in runtime._paylasilan_proje:
                    runtime._paylasilan[kk] = None if k.get('yok') else k.get('v')
                return
            elif op == 'pay':
                # proje ayarlari: kayitli degerler (varsayilanlari site kaynaktan okur)
                import runtime
                import store
                c['ayar'] = runtime.ayar_proje(store.safe(k.get('ad', '')))
            elif op == 'pay_yaz':
                import runtime
                import store
                d = k.get('d')
                if d is not None and not isinstance(d, dict):
                    raise ValueError('ayar sozluk olmali')
                ad = store.safe(k.get('ad', ''))
                c['ayar'] = runtime.ayar_kaydet(ad, d)
                j = m.jobs.get(ad)
                c['calisiyor'] = bool(j and j.running)
            elif op in ('oku', 'yaz', 'sil', 'ad', 'var'):
                self._dosya(op, k, c)
            elif op == 'ekran':
                # izleyici ac/tazele (sure sn), kip degistir; sure 0: kapat
                sure = min(int(k.get('sure', 60)), 300)
                if sure <= 0:
                    self._ekran_kapat()
                else:
                    if self._ekran is None:
                        import ekran_izle
                        self._ekran = ekran_izle.Izle(m, k.get('kip', 'komut'))
                    else:
                        self._ekran.kip_degis(k.get('kip', self._ekran.kip))
                    if k.get('tam'):
                        self._ekran.tam = True
                    self._ekran_bitis = time.ticks_add(time.ticks_ms(), sure * 1000)
                    c['kip'] = self._ekran.kip
            elif op == 'http':
                # Site uzerinden web paneli: istek panelin kendi isleyicisine
                # gider, cevap 'o/http' ile parca parca doner (yanit yok).
                if self._tunel(k, c):
                    return
            elif op == 'dokun':
                if self._ekran is None:
                    raise ValueError('ekran izlenmiyor')
                self._ekran.dokun(k.get('x', 0), k.get('y', 0))
            elif op == 'log':
                sure = min(int(k.get('sure', 90)), 300)
                if not self._log_bitis:
                    # izleyici yeni acildi: son 20 satiri da gonder (bos ekran olmasin)
                    self._log_seq = max(0, m.log_since(1 << 30)[1] - 20)
                self._log_bitis = time.ticks_add(time.ticks_ms(), sure * 1000)
                return
            elif op == 'yeniden':
                self.yayinla('yanit', c)
                self.yayinla('durum', {'cevrimici': False, 'yeniden': True},
                             kalici=True)
                self._yaz('uzaktan yeniden baslatma')
                time.sleep_ms(600)          # TLS'teki son baytlar gitsin
                import machine
                machine.reset()
            elif op == 'unut':
                self._yaz('cihaz hesaptan kaldirildi; bulut kapatildi')
                unut()
                self.durdur()
                return
            else:
                c['ok'] = False
                c['hata'] = 'bilinmeyen komut'
        except Exception as e:
            c['ok'] = False
            c['hata'] = str(e)
        self.yayinla('yanit', c)
        if op in ('calistir', 'durdur', 'hepsini_durdur'):
            self._durum_yolla(True)

    # Govde en cok bu kadar (panelin kendisi de govdeyi RAM'de tutar); site
    # 2 KB'lik parcalarla yollar (dosya yazmayla ayni boy: buyuk JSON mesaji
    # parcali bellekte cozulemeyip sessizce dusuyordu, olculdu).
    HTTP_GOVDE = 16 * 1024

    def _tunel(self, k, c):
        """Govde parcasi geldiyse biriktirir (cevap: yanit); son parcada
        istegi isler ve True doner (cevap o/http ile gitti)."""
        import binascii
        n = k.get('n', '')
        g = binascii.a2b_base64(k.get('g', '')) if k.get('g') else b''
        h = self._http
        if h is None or h[0] != n:
            h = self._http = (n, bytearray())
        if len(h[1]) + len(g) > self.HTTP_GOVDE:
            self._http = None
            raise ValueError('govde cok buyuk')
        h[1].extend(g)
        if not k.get('son'):
            return False                    # ara parca: yanit ile onay
        govde = h[1]                         # kopyasiz: bytearray (json/decode/yazma kabul eder)
        self._http = h = None
        srv = getattr(self.mgr, 'panel', None)
        if srv is None:
            raise ValueError('panel yok')
        yol = k.get('p', '/')
        yol, _, qs = yol.partition('?')
        import server
        gc.collect()                        # cevap parcalari icin bitisik yer
        t = _Tunel(self, n)
        try:
            srv._route(t, k.get('y', 'GET'), yol, server._parse_qs(qs), govde)
        except Exception as e:
            if not t.i and not t.b:
                t.write(('HTTP/1.1 500 Internal Server Error\r\nContent-Type: '
                         'text/plain\r\n\r\n%s' % e).encode())
        t.bitir()
        return True

    def _ekran_kapat(self):
        if self._ekran is not None:
            try:
                self._ekran.dur()
            except Exception:
                pass
        self._ekran = None
        self._ekran_bitis = 0
        import sys
        sys.modules.pop('ekran_izle', None)
        sys.modules.pop('ekran_oku', None)
        import gc
        gc.collect()

    def _ekran_tik(self, simdi):
        if time.ticks_diff(self._ekran_bitis, simdi) <= 0:
            self._ekran_kapat()
            return
        try:
            self._ekran.tik(self.yayinla)
        except Exception as e:
            self._yaz('ekran izleme kapandi: %s' % e)
            self._ekran_kapat()

    # Dosyalar yalniz proje klasorunde (store); sunucu buyuk dosyayi
    # PARCA parca (en cok 2 KB) okur/yazar: kartta tek seferde kucuk tampon.
    PARCA = 2048

    def _dosya(self, op, k, c):
        import store
        import os
        import binascii
        ad = store.safe(k.get('ad', ''))
        p = store.path(ad)
        if op == 'var':
            try:
                c['boyut'] = os.stat(p)[6]
            except OSError:
                c['boyut'] = -1
            return
        if op == 'oku':
            ofs = int(k.get('ofs', 0))
            c['boyut'] = os.stat(p)[6]
            with open(p, 'rb') as f:
                f.seek(ofs)
                v = f.read(self.PARCA)
            c['v'] = binascii.b2a_base64(v).strip().decode()
            return
        j = self.mgr.jobs.get(ad)
        if j and j.running:
            raise ValueError('once durdur')
        if op == 'yaz':
            # Once gecici dosyaya; son parca gelince yerine konur: yarim
            # kalan yukleme eski dosyayi bozmaz.
            g = p + '.~'
            ofs = int(k.get('ofs', 0))
            if ofs and os.stat(g)[6] != ofs:
                raise ValueError('parca sirasi bozuk')
            with open(g, 'wb' if ofs == 0 else 'ab') as f:
                f.write(binascii.a2b_base64(k.get('v', '')))
            if k.get('son'):
                c['boyut'] = os.stat(g)[6]
                try:
                    os.remove(p)
                except OSError:
                    pass
                os.rename(g, p)
        elif op == 'sil':
            os.remove(p)
            self._oto(ad, None)
        else:
            yeni = store.safe(k.get('yeni', ''))
            try:
                os.stat(store.path(yeni))
                raise ValueError('bu adda dosya var')
            except OSError:
                pass
            os.rename(p, store.path(yeni))
            self._oto(ad, yeni)

    def _oto(self, eski, yeni):
        # otomatik baslatma listesi panelin yaptigi gibi guncellenir
        S = _ayar()
        a = list(S.get('autostart', []) or [])
        if eski in a:
            if yeni:
                a[a.index(eski)] = yeni
            else:
                a.remove(eski)
            S.save(autostart=a)

    def _durum(self):
        import sys
        # Toplamadan olcmek siteye cop yuzunden dalgali (12-35 KB) RAM
        # gosteriyordu; 15 sn'de bir toplamak birkac ms.
        gc.collect()
        try:
            import sysinfo
            sure = time.ticks_diff(time.ticks_ms(), sysinfo._BOOT_MS) // 1000
        except Exception:
            sure = time.ticks_ms() // 1000
        d = {'cevrimici': True, 'surum': SURUM, 'kart': _kart(),
             'ram': gc.mem_free(), 'calisma': sure,
             'calisan': [j.name for j in self.mgr.running_jobs()][:10],
             'fw': sys.version.split(';')[-1].strip()[:40]}
        try:
            import network
            w = network.WLAN(network.STA_IF)
            d['ip'] = w.ifconfig()[0]
            d['rssi'] = w.status('rssi')
        except Exception:
            pass
        return d

    def _durum_yolla(self, zorla=False):
        d = self._durum()
        ozet = '%s|%s' % (d.get('calisan'), d.get('ip'))
        simdi = time.ticks_ms()
        if zorla or ozet != self._son_durum or \
                time.ticks_diff(simdi, self._durum_zaman) > 120000:
            self._son_durum = ozet
            self._durum_zaman = simdi
            self.yayinla('durum', d, kalici=True)

    def _log_yolla(self, simdi):
        if time.ticks_diff(self._log_bitis, simdi) <= 0:
            self._log_bitis = 0
            return
        if time.ticks_diff(simdi, self._log_zaman) < 700:
            return
        self._log_zaman = simdi
        satirlar, ust = self.mgr.log_since(self._log_seq)
        if not satirlar:
            return
        satirlar = satirlar[-20:]
        self._log_seq = ust
        self.yayinla('log', {'s': [[r[1], r[2][:160]] for r in satirlar]})

    # ----------------------------------------------------------- tik
    def tik(self):
        """Bos tur kancasindan her turda; isi yoksa hemen doner."""
        if self.bitti:
            return
        simdi = time.ticks_ms()
        # Bos tur kancasi ~20 ms'de bir doner; 100 ms'de bir bakmak yeter.
        if time.ticks_diff(simdi, self._son_bak) < 100:
            return
        self._son_bak = simdi
        if self.s is None:
            if time.ticks_diff(simdi, self._sonraki) < 0:
                return
            if self.tls and not self._saat_var(simdi):
                return
            try:
                self._baglan()
            except Exception as e:
                self._kop(e)
            return
        try:
            mv = memoryview(self._tampon)
            # Normalde tek okuma bosa doner; dosya parcasi gelirken (2-3 KB)
            # ayni turda hepsini al.
            for _ in range(24):
                n = self.s.readinto(self._tampon)
                if n is None:
                    break
                if not n:
                    raise OSError('baglanti kapandi')
                self._al.extend(mv[:n])
                self._son_gelen = simdi
                self._ping = 0
                if len(self._al) > 20000:
                    raise OSError('tampon tasti')
            if len(self._al) > 512:
                self._iri = True
            if self._al:
                self._ws_cozu()
            if len(self._mq) > 512:
                self._iri = True
            if self._mq:
                self._mqtt_cozu()
            # Bosalan bytearray kapasitesini tutar (a[:] = a[n:] kucultmez):
            # dosya parcasi gelince _al/_mq 3-6 KB'ye buyuyup oyle kaliyordu
            # (olculdu, 20 Ara 2026: 6 KB okuma sonrasi bos tampon 6144 B
            # tutuyordu). Buyuk bir gelisten sonra bos kalinca yenilenir.
            if self._iri and not self._al and not self._mq:
                self._iri = False
                self._al = bytearray()
                self._mq = bytearray()
            if self.s is None:
                return
            if time.ticks_diff(simdi, self._son_giden) > self.CANLI * 1000 - 5000:
                self._ws_gonder(b'\xc0\x00')          # PINGREQ
                self._ping = simdi or 1
            # Sunucu PINGREQ'e hemen cevap verir; 20 sn ses yoksa hat olu
            # (makine kapandi: soket kendiliginden kapanmaz).
            if self._ping and time.ticks_diff(simdi, self._ping) > 20000:
                raise OSError('sunucu cevap vermiyor')
            if time.ticks_diff(simdi, self._son_gelen) > self.CANLI * 2500:
                raise OSError('sunucudan ses yok')
            if self._log_bitis:
                self._log_yolla(simdi)
            if self._ekran is not None:
                self._ekran_tik(simdi)
            self._kuyruk_yolla(simdi)
            if time.ticks_diff(simdi, self._durum_zaman) > 15000:
                self._durum_yolla()
        except Exception as e:
            if self.s is not None:
                self._kop(e)


    def _kuyruk_yolla(self, simdi):
        """cyd.bildir() kuyrugu her turda, cyd.kaydet() ozeti dakikada bir.
        Projeler sokete yazmaz; bu is parcacigi yazar."""
        import runtime
        a = getattr(runtime, '_abone_degisti', None)
        if a and a[0]:
            a[0] = False
            if not self.yayinla('abone', {'k': list(runtime._paylasilan_proje)}):
                a[0] = True
                return
        g = runtime._giden
        while g:
            tur, veri = g.pop(0)
            if not self.yayinla(tur, veri):
                return
        if time.ticks_diff(simdi, self._olcum_zaman) >= 60000:
            self._olcum_zaman = simdi
            d = runtime._olcum_al()
            if d:
                self.yayinla('veri', {'d': d})

    def durdur(self):
        """Bulutu kapat (ayar kapatildi ya da cihaz unutuldu)."""
        global _tek
        self.bitti = True
        if self.s is not None:
            try:
                self.yayinla('durum', {'cevrimici': False}, kalici=True)
                self._ws_gonder(b'\xe0\x00')        # DISCONNECT
            except Exception:
                pass
        self._kapat()
        _tek = None
        # Modulu de bellekten at (ilke: kapali ozellik RAM tutmaz); acmak
        # yeniden baslatmayla olur, o zaman yine yuklenir.
        import sys
        sys.modules.pop('bulut', None)
        sys.modules.pop('kokler', None)
        gc.collect()


def baslat(mgr):
    """main.py: ayar acik ve kart eslenmisse cagirir; Bulut nesnesi doner."""
    global _tek
    S = _ayar()
    if not (S.get('bulut', False) and S.get('bulut_id', '') and S.get('bulut_anahtar', '')):
        return None
    _tek = Bulut(mgr)
    return _tek

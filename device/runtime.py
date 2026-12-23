# runtime.py - projelerin calisma ortami. Karttan BAGIMSIZ.
#
# Durdurma bayraklari, ekran sahipligi, bellek ve ag yardimcilari burada
# durur; her kartin kendi `cyd.py` dosyasi bunlari disari acar. Boylece
# CYD ile OLED kartinda ayni proje kodu calisir.
import time

# Acilis ani: runtime main.py'nin ilk importlarinda yuklenir ve hic bellekten
# atilmaz; sysinfo ise bir proje calisirken ilk kez yuklenirse proje bitince
# atiliyordu ve calisma suresi sifirlaniyordu (olculdu, 19 Ara 2026).
ACILIS_MS = time.ticks_ms()

# ---------------------------------------------------------- kart yetenekleri
# Ayni cekirdek ESP32'de de ESP8266'da da calissin diye, ne oldugunu
# varsaymak yerine OLCUYORUZ. ESP8266'da _thread yoktur: orada projeler
# ayri thread'de kosamaz, sistem kendiliginden solo moda duser.
try:
    import _thread
    HAS_THREADS = True
except ImportError:
    _thread = None
    HAS_THREADS = False


class _SahteKilit:
    """_thread yoksa kilit de yok - tek is parcacigi var, gerek de yok."""

    def acquire(self, *a):
        return True

    def release(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def kilit():
    return _thread.allocate_lock() if HAS_THREADS else _SahteKilit()


def _tid():
    return _thread.get_ident() if HAS_THREADS else 0


# Seri porta yazan iki yol: projelerin loglari (jobs.push) ve USB koprusunun
# cevap cerceveleri (~CYDP~). UART yazarken GIL birakiliyor; kilitsiz bir
# proje print'i cercevenin ortasina giriyor, cevap bozuluyordu (sanal kartta
# 'invalid literal for int()', 22 Ara 2026).
cikis_kilidi = kilit()


# ---------------------------------------------------------------- ozellikler
# Sistem her kartta AYNI sistem; farklar veri olarak burada duruyor.
# Kartin `cyd.py` dosyasi OZELLIKLER sozlugu tanimlayip bunlari ezer.
# Panel de bu haritaya bakip desteklenmeyen dugmeleri gizler.
_VARSAYILAN = {
    'display': False,        # ekran var mi
    'touch': False,          # dokunmatik
    'sd': False,             # SD kart yuvasi
    'rgb_led': False,        # kart uzerinde RGB LED
    'light': False,          # isik sensoru (LDR)
    'speaker': False,        # hoparlor / buzzer
    'ble': False,            # Bluetooth LE (solo modda)
    'tls': False,            # HTTPS (solo modda)
    'wifi_config': True,     # panelden ag ayari
    'docs': True,            # panelde dokuman sekmesi
    'persistent_log': True,  # proje basina kalici log
    'lite_ui': False,        # sade panel kullaniliyor mu
}


def yetenekler():
    """Cekirdek yetenekleri - donanim modulunu import ETMEDEN.
    jobs.py bunu modul yuklenirken cagiriyor, o yuzden hafif olmali."""
    import sys
    return {
        'threads': HAS_THREADS,
        'platform': sys.platform,
        # Ayni anda kac proje (normal mod, olculdu 10 Eyl 2026): CYD'de 7 kostu,
        # 8 tavan; ESP8266'da 24 KB heap ile 3 (19 -> 9 KB). Thread tavani
        # ayri: jobs.MAX_THREAD.
        'max_jobs': 8 if HAS_THREADS else 3,
        # Thread'siz kartta proje sunucuyla AYNI is parcaciginda kosar ve
        # cyd.sleep() icindeki pompa sunucuya tur verir (bkz. pompala).
        # Solo hala bir secenek, artik zorunluluk degil.
        'solo_only': False,
        'inline': not HAS_THREADS,
    }


def ozellikler():
    """Cekirdek yetenekleri + kartin kendi bildirdigi ozellikler."""
    o = dict(_VARSAYILAN)
    o.update(yetenekler())
    try:
        import cyd
        o.update(getattr(cyd, 'OZELLIKLER', {}))
    except Exception:
        pass
    return o

# Ayni anda birden fazla proje calisabildigi icin durdurma bayragi
# thread basina tutulmali, tek bir modul degiskeni olamaz.
_stop_checks = {}
_job_names = {}
_display_owner = None

# "Normal mod" (jobs.py): birden cok proje TEK is parcaciginda asyncio
# gorevi olarak kosar. Thread kimligi hepsinde ayni oldugu icin proje
# adi/durdurma bayragi gorev nesnesine gore tutulur. _normal_aktif False
# iken asyncio hic import edilmez - thread modundaki projeler bedel odemez.
_normal_aktif = False
_gorev_adi = {}          # id(task) -> proje adi
_gorev_bayrak = {}       # id(task) -> durdurma bayragi fonksiyonu


def _gorev():
    if not _normal_aktif:
        return None
    try:
        import asyncio
        return asyncio.current_task()
    except Exception:
        return None


def _gorev_kaydet(task, name, fn):
    _gorev_adi[id(task)] = name
    _gorev_bayrak[id(task)] = fn


def _gorev_sil(task):
    global _display_owner
    name = _gorev_adi.pop(id(task), None)
    _gorev_bayrak.pop(id(task), None)
    if name and _display_owner == name:
        _display_owner = None
_warned = set()


def _register_stop(fn, name=None):
    tid = _tid()
    _stop_checks[tid] = fn
    if name:
        _job_names[tid] = name


def _unregister_stop():
    global _display_owner
    tid = _tid()
    _stop_checks.pop(tid, None)
    name = _job_names.pop(tid, None)
    if name and _display_owner == name:
        _display_owner = None          # biten is ekrani elinde tutmasin


def job_name():
    """Bu thread'de calisan projenin adi ('' ise web sunucusu)."""
    t = _gorev()
    if t is not None and id(t) in _gorev_adi:
        return _gorev_adi[id(t)]
    return _job_names.get(_tid(), '')


class Durduruldu(BaseException):
    """Durdur'a basildi, uyku False dondu, proje bunu yok sayip yeniden uyumak
    istedi: proje burada biter. `while True: time.sleep(1)` gibi duz dongulerde
    uyku hemen donuyordu, dongu bekleme yapmadan donup kart 5 sn sonra
    resetleniyordu (sanal kartta olculdu, 22 Ara 2026). BaseException: projenin
    `except Exception` bloklari yutmasin."""


_durdu_uyudu = {}       # ad -> Durdur'dan sonra kac kez uyumak istedi


def _durdu(ad):
    """Durdurulmus proje uyumak istiyor. Ilk sefer False (dongusunden kendisi ciksin),
    ikincide Durduruldu. Sonrakiler temizlik kodudur (finally icinde motoru yavaslatmak
    gibi): kisa uyku verilir; 60'i asarsa yine Durduruldu (ciplak except'li dongu)."""
    n = _durdu_uyudu.get(ad, 0) + 1
    _durdu_uyudu[ad] = n
    if n == 2 or n > 60:
        raise Durduruldu()
    if n > 2:
        time.sleep_ms(20)
    return False


def _zaman_kur():
    """Projelere `time` modulunun durdurulabilir esini ver. `time.sleep(1)` ve `from time
    import sleep` Durdur'u duymuyordu: thread modunda duz dongu durdurulunca kart
    resetleniyor, normal modda ortak calisan kilitleniyordu. sys.modules'e konur; proje
    disindan (sunucu, sistem) cagrilinca ozgun uyku calisir. Modul degil sinif: icindeki
    ticks_ms vb. dogrudan ozgun fonksiyonlar, ek maliyetleri yok."""
    import sys
    if not HAS_THREADS or getattr(sys.modules.get('time'), '_cyd', False):
        return

    def uyu_ms(ms):
        ad = job_name()
        if not ad:
            return time.sleep_ms(int(ms))
        if ms >= 20:
            sleep(ms / 1000)
        else:                      # kisa bekleme: zamanlama bozulmasin
            time.sleep_ms(int(ms))
            if should_stop():
                _durdu(ad)

    def uyu(sn):
        if sn < 0.02 or not job_name():
            time.sleep(sn)
            if sn < 0.02 and should_stop():
                _durdu(job_name())
        else:
            sleep(sn)

    class zaman:
        _cyd = True
    for k in dir(time):
        if k[0] != '_':
            setattr(zaman, k, getattr(time, k))
    zaman.sleep = uyu
    zaman.sleep_ms = uyu_ms
    sys.modules['time'] = sys.modules['utime'] = zaman


def should_stop():
    """Bu proje icin Durdur'a basildi mi? Donguleerde bunu yokla."""
    t = _gorev()
    if t is not None and id(t) in _gorev_bayrak:
        return bool(_gorev_bayrak[id(t)]())
    fn = _stop_checks.get(_tid())
    return bool(fn and fn())


# ---------------------------------------------------------- isbirlikci pompa
# Thread'i olmayan kartta (ESP8266) proje ile web sunucusu AYNI is
# parcaciginda kosar. Proje cyd.sleep() dedigi her turda pompa sunucuya bir
# tur verir: istek varsa islenir, panel ayakta kalir. Eski PC'lerdeki tek
# cekirdekli cok gorevlilik gibi - gercekten ayni anda degil, ama insan
# fark etmeyecek kadar sik sirayla.
#
# Bedeli: cyd.sleep() cagirmayan bir proje sunucuya hic sira vermez ve
# panel duser. Thread'li kartta (ESP32) pompa kayitli degildir, sleep
# eskisi gibi calisir.
_pompa = None
_pompada = False
_bekci = None
_son_pompa = 0
_son_bekci = 0
_timer = None


def pompa_kaydet(fn):
    """Sunucunun bloke etmeyen tek tur fonksiyonunu kaydeder."""
    global _pompa
    _pompa = fn


def pompala():
    """Sunucuya bir tur ver. Yeniden girise kapali: bir istek islenirken
    icerden tekrar cagrilirsa hicbir sey yapmaz."""
    global _pompada, _son_pompa, _son_bekci
    if _pompa is None or _pompada:
        return
    _pompada = True
    try:
        _pompa()
    except Exception as e:
        print('pompa hatasi:', e)
    finally:
        _pompada = False
        _son_pompa = time.ticks_ms()
    # Durdurulamayan projeyi yakalayan bekci - saniyede bir yeter.
    if _bekci and time.ticks_diff(_son_pompa, _son_bekci) > 1000:
        _son_bekci = _son_pompa
        try:
            _bekci()
        except Exception as e:
            print('bekci hatasi:', e)


def kesici_baslat(pompa_fn, bekci_fn=None, aralik_ms=100, esik_ms=400):
    """Thread'siz kartta ZAMANLAYICI KESICISI - acemi kodun sigortasi.

    Proje cyd.sleep() cagirmadan sıkı dongude donerse pompa hic calismaz,
    panel duser. Bu zamanlayici her aralik_ms'de bakar: son pompadan beri
    esik_ms gectiyse micropython.schedule ile pompayi ARAYA SOKAR - iki
    bytecode arasinda, projenin haberi olmadan. Eski tek cekirdekli PC'lerin
    zaman dilimlemesi gibi: gercekten ayni anda degil, ama insan fark etmez.

    Sinir: bloke eden bir C cagrisinin (uart.write, buyuk SPI transferi)
    icine giremez; o milisaniyelik bir aralik. Saf Python dongusunu keser.
    bekci_fn: durdurma istegini yoksayan projeyi resetleyen kontrol
    (jobs.Manager.bekci_tik) - CYD'deki bekci thread'inin karsiligi.
    """
    global _bekci, _timer, _son_pompa
    pompa_kaydet(pompa_fn)
    _bekci = bekci_fn
    _son_pompa = time.ticks_ms()
    import machine
    import micropython

    def _zorla(_):
        pompala()

    def _tik(t):
        if time.ticks_diff(time.ticks_ms(), _son_pompa) > esik_ms:
            try:
                micropython.schedule(_zorla, 0)
            except RuntimeError:
                pass                       # kuyruk dolu - bir sonraki tikte
    _timer = machine.Timer(-1)
    _timer.init(period=aralik_ms, mode=machine.Timer.PERIODIC, callback=_tik)
    return _timer


# ---------------------------------------------------------- proje rotalari
# Bir projenin kendi web sayfasi / API'si icin IKINCI BIR SUNUCU ACMASINA
# GEREK YOK. CYD'de ikinci dinleyici soket lwIP tamponlariyla dahili DRAM'i
# tuketip paneli kilitliyordu (olculdu, kopru ve yuk_kontrol). Proje
# rotasini buraya kaydeder; ana sunucu /api disindaki istekleri once buraya
# bakar. Tek soket, tek dongu. Proje bitince rotalari kendiliginden silinir.
#
#   def sayfa(istek):                 # istek: {'yontem','yol','sorgu','govde'}
#       return '<h1>merhaba</h1>'     # str -> html/text, dict/list -> json,
#   cyd.rota('/selam', sayfa)         # bytes -> ham, (durum, tip, govde) -> ozel
#
# Isleyici ana sunucunun is parcaciginda kosar (CYD'de projeninkinde DEGIL):
# kisa tut, icinde cyd.sleep bekleme, paylasilan durumu basit degiskenlerde
# tut. print() projenin loguna gider (fonksiyonun globalleri projenin).
_rotalar = {}          # yol -> (fn, proje adi)


def rota(yol, fn):
    if not yol.startswith('/') or yol == '/' or yol.startswith('/api'):
        raise ValueError("rota '/' ya da '/api/...' olamaz: %s" % yol)
    _rotalar[yol] = (fn, job_name() or 'sistem')


def rota_sil(yol=None):
    """Tek rotayi ya da (yol verilmezse) bu projenin tum rotalarini kaldirir."""
    if yol is None:
        _rotalari_temizle(job_name() or 'sistem')
    else:
        _rotalar.pop(yol, None)


def _rotalari_temizle(proje):
    for y in [y for y, v in _rotalar.items() if v[1] == proje]:
        _rotalar.pop(y, None)


def rota_bul(yol):
    v = _rotalar.get(yol)
    return v[0] if v else None


def rotalar():
    return [{'yol': y, 'proje': v[1]} for y, v in _rotalar.items()]


def sleep(seconds):
    """Durdurulabilir bekleme. Erken kesilirse False doner.

    Thread'siz kartta her turda sunucuya da sira verir (pompala)."""
    end = time.ticks_add(time.ticks_ms(), int(seconds * 1000))
    proje = job_name() or 'sistem'
    while True:
        if should_stop():
            return _durdu(proje)
        pompala()
        if _mqtt:
            _mqtt_tik(proje)
        kalan = time.ticks_diff(end, time.ticks_ms())
        if kalan <= 0:
            break
        time.sleep_ms(min(50, max(1, kalan)))
    return True if not should_stop() else _durdu(proje)


# ---------------------------------------------------------- ekran sahipligi
# Tek panel var ve ikinci bir framebuffer'a yer yok. Iki proje ayni anda
# cizerse veri bozulmaz (surucude kilit var) ama ust uste yazarlar.
def claim_display():
    """(True, None) ya da (False, 'sahip projenin adi')."""
    global _display_owner
    me = job_name() or 'sistem'
    if _display_owner and _display_owner != me:
        return False, _display_owner
    _display_owner = me
    return True, None


def release_display():
    global _display_owner
    if _display_owner == (job_name() or 'sistem'):
        _display_owner = None


def display_owner():
    return _display_owner


def warn_shared_display():
    """Baska bir proje ekrani kullaniyorsa bir kez uyarir."""
    me = job_name()
    if me and _display_owner and _display_owner != me and me not in _warned:
        _warned.add(me)
        print('[uyari] ekrani "%s" kullaniyor - ikiniz de ayni panele '
              'cizeceksiniz' % _display_owner)


# ------------------------------------------------------------------ bellek
def dram():
    """Bos dahili DRAM (bayt). BLE ve TLS'in sinirlandigi yer burasi -
    gc.mem_free() degil."""
    try:
        import esp32
        return sum(r[1] for r in esp32.idf_heap_info(esp32.HEAP_DATA))
    except Exception:
        return 0


# --------------------------------------------------------------------- ag
def wifi():
    """Zaten bagli olan istemci arayuzu.

    Kullan, ama active(False) ya da disconnect() CAGIRMA - web panelini de
    dusurursun. Ag ayarlarini degistirmek icin arayuzu kullan.
    """
    import network
    return network.WLAN(network.STA_IF)


# ---------------------------------------------------------------- buton
# Giris yakalama ZAMANLAMADAN BAGIMSIZ olmali. Olculdu (10 Eyl 2026): normal
# modda 10 ms'lik yoklayici, ekrana cizen komsuyla 973 ms, CPU birakmayan
# thread'le 3,4 sn bosluk gordu - insan basisi (50-100 ms) kacar. Kesme
# (Pin.irq) donanimdan gelir: hangi proje kosarsa kossun basis ANINDA
# sayilir; proje sirasi gelince okur. Basis kaybolmaz, gec fark edilir.
#
#   b = cyd.buton(22)                 # GPIO22 <-> GND arasi buton, dahili pull-up
#   b = cyd.buton(22, fn=lambda b: print('basildi', b.sayac))
#   while not cyd.should_stop():
#       if b.basildi():               # son sorudan beri basis var mi (tuketir)
#           ...
#       cyd.sleep(0.05)
#
# fn kisa tutulmali: micropython.schedule ile kesme disinda, ama o an hangi
# thread kosuyorsa onun icinde calisir. Proje bitince kesme kendiliginden
# kapanir (_butonlari_temizle).
_butonlar = []       # (proje adi, Buton)


class Buton:
    def __init__(self, pin, fn=None, pull=None, aktif=0, sekme_ms=40):
        from machine import Pin
        import micropython
        self._sched = micropython.schedule
        if pull is None:
            pull = Pin.PULL_UP if aktif == 0 else Pin.PULL_DOWN
        self.pin = Pin(pin, Pin.IN, pull) if isinstance(pin, int) else pin
        self.fn = fn
        self.sekme = sekme_ms
        self._aktif = aktif
        self._say = 0           # toplam basis (kesme sayar)
        self._okunan = 0        # basildi() ile tuketilen
        self._son = 0
        self._bekleyen = False
        self._cagir_ref = self._cagir
        self.pin.irq(handler=self._isr,
                     trigger=Pin.IRQ_FALLING if aktif == 0 else Pin.IRQ_RISING)
        _butonlar.append((job_name(), self))

    def _isr(self, p):
        # Kesme baglami: bellek ayirma yok, sadece sayac ve zaman.
        now = time.ticks_ms()
        if time.ticks_diff(now, self._son) < self.sekme:
            return
        self._son = now
        self._say += 1
        if self.fn and not self._bekleyen:
            self._bekleyen = True
            try:
                self._sched(self._cagir_ref, 0)
            except RuntimeError:
                self._bekleyen = False      # kuyruk dolu; sayac yine artti

    def _cagir(self, _):
        self._bekleyen = False
        try:
            self.fn(self)
        except Exception as e:
            print('buton hatasi:', e)

    @property
    def sayac(self):
        return self._say

    def basildi(self):
        """Son sorudan beri kac basis oldu (tuketir)."""
        n = self._say - self._okunan
        self._okunan = self._say
        return n

    def basili(self):
        return self.pin.value() == self._aktif

    def kapat(self):
        try:
            self.pin.irq(handler=None)
        except Exception:
            pass


def buton(pin, fn=None, **k):
    return Buton(pin, fn, **k)


def _butonlari_temizle(proje):
    global _butonlar
    kalan = []
    for ad, b in _butonlar:
        if ad == proje:
            b.kapat()
        else:
            kalan.append((ad, b))
    _butonlar = kalan


# ---------------------------------------------------------------- MQTT
# cyd.mqtt(): projeler (ve ileride ekosistem) icin MQTT istemcisi. Ayri bir
# import gerekmez; umqtt.simple firmware'de gomulu. Kendi is parcacigi YOK:
# mesajlar projenin cyd.sleep() turlarinda islenir (thread modunda
# runtime.sleep, normal modda jobs.Job._uyu cagirir). Kopunca artan
# araliklarla yeniden baglanir ve abonelikleri yeniler. Proje durunca
# baglanti kapanir (_mqtt_temizle). TLS varsayilan; panel acikken TLS
# baglanti ~5 KB dahili DRAM tutuyor (dinamik mbedTLS tamponu, olculdu
# 15 Ara 2026). Sertifika dogrulamasi saatin dogru olmasini ister: netmgr
# acilista NTP ile ayarlar.
_mqtt = {}               # proje -> [Mqtt, ...]
_log_kanca = None        # jobs.Manager.push: sistem mesajlari projenin loguna


def _mqtt_yaz(proje, msg):
    if _log_kanca is not None:
        try:
            _log_kanca(proje, '[mqtt] ' + msg)
            return
        except Exception:
            pass
    print('[mqtt] ' + msg)


def _mqtt_kimlik(proje):
    try:
        import network
        from binascii import hexlify
        mac = hexlify(network.WLAN(network.STA_IF).config('mac')).decode()[-6:]
    except Exception:
        mac = '000000'
    ad = ''.join(c for c in proje if c.isalpha() or c.isdigit())[:16]
    return 'cyd-%s-%s' % (mac, ad or 'proje')


def _konu_uyar(desen, konu):
    """MQTT joker eslesmesi: + tek seviye, # kalan her sey."""
    d = desen.split('/')
    k = konu.split('/')
    for i, p in enumerate(d):
        if p == '#':
            return True
        if i >= len(k) or (p != '+' and p != k[i]):
            return False
    return len(d) == len(k)


class Mqtt:
    """m = cyd.mqtt(sunucu, port, kullanici, sifre, tls, ca, kimlik)
    m.yayinla(konu, deger, kalici=False)   m.dinle(konu, fn(konu, mesaj))
    Ingilizce adlar da var: publish, subscribe, close."""

    def __init__(self, sunucu=None, port=None, kullanici=None, sifre=None,
                 tls=None, ca=None, kimlik=None, canli=30):
        import settings
        # Birden cok adres (liste ya da virgulle): biri dusemezse sonraki
        # denenir. Cok bolgeli altyapida cihaz ev bolgesine, o yoksa
        # yedegine baglanir.
        s = sunucu or settings.get('mqtt_sunucu')
        if isinstance(s, str):
            s = [x.strip() for x in s.split(',') if x.strip()]
        self.sunucular = list(s or [])
        if not self.sunucular:
            raise ValueError('MQTT sunucusu yok: cyd.mqtt("adres") ya da '
                             'config.json mqtt_sunucu')
        self._i = 0
        self.sunucu = self.sunucular[0]
        self.tls = bool(settings.get('mqtt_tls', True) if tls is None else tls)
        self.port = int(port or settings.get('mqtt_port') or
                        (8883 if self.tls else 1883))
        self.kullanici = kullanici if kullanici is not None else \
            settings.get('mqtt_kullanici')
        self.sifre = sifre if sifre is not None else settings.get('mqtt_sifre')
        self.ca = ca
        self.proje = job_name() or 'sistem'
        self.kimlik = kimlik or _mqtt_kimlik(self.proje)
        self.canli = int(canli)
        self._abone = {}
        self._c = None
        self._son = 0
        self._sonraki = 0
        self._bekle = 2000
        _mqtt.setdefault(self.proje, []).append(self)
        self._baglan()

    # -------------------------------------------------------- baglanti
    def _baglan(self):
        from umqtt.simple import MQTTClient
        ctx = None
        if self.tls:
            try:
                import tls as _tls
                # Her baglantida yeni baglam: mbedTLS el sikismadan sonra
                # sertifika/anahtar verisini birakiyor (DYNAMIC_FREE_*).
                ctx = _tls.SSLContext(_tls.PROTOCOL_TLS_CLIENT)
                if self.ca:
                    ctx.verify_mode = _tls.CERT_REQUIRED
                    ctx.load_verify_locations(self.ca)
                else:
                    ctx.verify_mode = _tls.CERT_NONE
            except ImportError:
                # ESP8266: tls modulu yok; eski ssl modulu wrap_socket sunar,
                # umqtt onu da kabul eder (sertifika dogrulamasi yok).
                import ssl as ctx
        self.sunucu = self.sunucular[self._i % len(self.sunucular)]
        c = MQTTClient(self.kimlik, self.sunucu, port=self.port,
                       user=self.kullanici, password=self.sifre,
                       keepalive=self.canli, ssl=ctx)
        c.set_callback(self._geldi)
        try:
            c.connect()
            for konu in self._abone:
                c.subscribe(konu.encode())
        except Exception as e:
            try:
                c.sock.close()
            except Exception:
                pass
            self._c = None
            self._i += 1                    # sonraki adres
            if len(self.sunucular) > 1 and self._i % len(self.sunucular):
                self._sonraki = time.ticks_ms()    # yedege hemen gec
                _mqtt_yaz(self.proje, '%s baglanamadi (%s), sonraki adres '
                          'denenecek' % (self.sunucu, e))
                return False
            self._sonraki = time.ticks_add(time.ticks_ms(), self._bekle)
            _mqtt_yaz(self.proje, 'baglanamadi (%s): %d sn sonra yeniden'
                      % (e, self._bekle // 1000))
            self._bekle = min(self._bekle * 2, 60000)
            return False
        self._c = c
        self._son = time.ticks_ms()
        self._bekle = 2000
        _mqtt_yaz(self.proje, 'baglandi: %s:%d%s' % (
            self.sunucu, self.port, ' (TLS)' if self.tls else ''))
        if self.tls and not self.ca:
            _mqtt_yaz(self.proje, 'uyari: sertifika dogrulanmiyor (ca= '
                      'verilmedi); baglanti sifreli ama sunucu kimligi '
                      'kontrol edilmiyor')
        return True

    def _kopuk(self, e):
        _mqtt_yaz(self.proje, 'baglanti koptu: %s' % e)
        try:
            self._c.sock.close()
        except Exception:
            pass
        self._c = None
        self._sonraki = time.ticks_add(time.ticks_ms(), self._bekle)

    def bagli(self):
        return self._c is not None

    # ----------------------------------------------------------- mesaj
    def _geldi(self, konu, mesaj):
        try:
            konu = konu.decode()
            mesaj = mesaj.decode()
        except Exception:
            pass
        for desen, fn in self._abone.items():
            if _konu_uyar(desen, konu):
                try:
                    fn(konu, mesaj)
                except Exception as e:
                    _mqtt_yaz(self.proje, 'dinleyici hatasi (%s): %s'
                              % (desen, e))

    def yayinla(self, konu, deger, kalici=False):
        """deger: metin, sayi, bayt ya da sozluk/liste (JSON). Bagli degilse
        False doner (mesaj kuyruga alinmaz)."""
        if isinstance(deger, (dict, list)):
            import json
            deger = json.dumps(deger)
        if not isinstance(deger, (bytes, bytearray)):
            deger = str(deger).encode()
        if self._c is None:
            return False
        try:
            self._c.publish(konu.encode(), deger, bool(kalici))
            self._son = time.ticks_ms()
            return True
        except Exception as e:
            self._kopuk(e)
            return False

    def dinle(self, konu, fn):
        self._abone[konu] = fn
        if self._c is not None:
            try:
                self._c.subscribe(konu.encode())
            except Exception as e:
                self._kopuk(e)

    def birak(self, konu):
        self._abone.pop(konu, None)

    def tik(self):
        """Gelen mesajlari isle, canli tut, kopunca yeniden baglan.
        cyd.sleep() turlarinda kendiliginden cagrilir."""
        now = time.ticks_ms()
        if self._c is None:
            if time.ticks_diff(now, self._sonraki) >= 0:
                self._baglan()
            return
        try:
            self._c.check_msg()
            if time.ticks_diff(now, self._son) > self.canli * 500:
                self._c.ping()
                self._son = now
        except Exception as e:
            self._kopuk(e)

    def kapat(self):
        try:
            if self._c is not None:
                self._c.disconnect()
        except Exception:
            pass
        self._c = None
        try:
            _mqtt.get(self.proje, []).remove(self)
        except ValueError:
            pass

    publish = yayinla
    subscribe = dinle
    unsubscribe = birak
    close = kapat


def mqtt(*a, **k):
    """cyd.mqtt(...): MQTT istemcisi. Bkz. Mqtt."""
    return Mqtt(*a, **k)


def _mqtt_tik(proje):
    for m in _mqtt.get(proje, ()):
        m.tik()


def _mqtt_temizle(proje):
    for m in _mqtt.pop(proje, []):
        try:
            if m._c is not None:
                m._c.disconnect()
        except Exception:
            pass
        m._c = None


# ------------------------------------------------ bildirim, olcum, proje ayari
# cyd.bildir() telefona/e-postaya bildirim, cyd.kaydet() sitede grafik ve Home
# Assistant'ta sensor, cyd.ayarlar() kodsuz degistirilen proje ayarlari.
# Ilke: kapali ozellik RAM tutmaz. Bulut da Home Assistant da kapaliysa
# bildir/kaydet hicbir sey saklamadan False doner. Gonderimi projenin is
# parcacigi YAPMAZ (ayni sokete iki is parcacigi yazmasin): kucuk bir kuyruga
# girer, bulut.tik() / ha.tik() kendi turunda gonderir.
_giden = []            # [(tur, dict)] - bulut gonderir; en cok 6
_bildir_son = {}       # proje -> ticks_ms (hiz siniri)
_olcum = {}            # ad -> [toplam, adet, en_az, en_cok, son] (dakikalik ozet)
_olcum_yeni = {}       # ad -> son deger (Home Assistant hemen yollar)
_OLCUM_EN_COK = 16


def _bulut_acik():
    import sys
    b = sys.modules.get('bulut')
    return b is not None and getattr(b, '_tek', None) is not None


def _ha_acik():
    import sys
    h = sys.modules.get('ha')
    return h is not None and getattr(h, '_tek', None) is not None


def _kuyruga(tur, veri):
    if len(_giden) >= 6:
        _giden.pop(0)                 # en eskisini at: kuyruk sinirsiz buyumesin
    _giden.append((tur, veri))


def bildir(metin, baslik=None):
    """Hesabina bildirim yolla (tarayici bildirimi / e-posta, sitedeki ayara
    gore). Ayni projeden en cok 10 saniyede bir; uzun metin kisaltilir.
    Bulut bagli degilse False doner (bildirim saklanmaz)."""
    proje = job_name()
    metin = str(metin)[:200]
    print('[bildirim]', metin)        # projenin loguna da duser
    if not _bulut_acik():
        return False
    simdi = time.ticks_ms()
    son = _bildir_son.get(proje)
    if son is not None and time.ticks_diff(simdi, son) < 10000:
        return False
    _bildir_son[proje] = simdi
    d = {'p': proje, 'm': metin}
    if baslik:
        d['b'] = str(baslik)[:60]
    _kuyruga('bildir', d)
    return True


def _sistem_bildir(metin, proje=''):
    """Sistemden bildirim (proje coktu): hiz siniri ayni."""
    if not _bulut_acik():
        return False
    simdi = time.ticks_ms()
    son = _bildir_son.get('#' + proje)
    if son is not None and time.ticks_diff(simdi, son) < 60000:
        return False
    _bildir_son['#' + proje] = simdi
    _kuyruga('bildir', {'p': proje, 'm': str(metin)[:200], 's': 1})
    return True


def _olcum_adi(ad):
    ad = str(ad).strip().lower()
    out = ''
    for c in ad:
        out += c if ('a' <= c <= 'z' or '0' <= c <= '9' or c == '_') else '_'
    return out[:24]


def kaydet(ad, deger):
    """Bir olcumu kaydet: sitede grafik (dakikalik ortalama/en az/en cok),
    Home Assistant aciksa orada sensor. Ad: harf, rakam, _ (en cok 24),
    kartta en cok 16 farkli ad. Ikisi de kapaliysa hicbir sey tutulmaz."""
    bulut = _bulut_acik()
    ha = _ha_acik()
    if not (bulut or ha):
        return False
    ad = _olcum_adi(ad)
    try:
        v = float(deger)
    except (TypeError, ValueError):
        return False
    if not ad or v != v:              # bos ad ya da NaN
        return False
    if bulut:
        o = _olcum.get(ad)
        if o is None:
            if len(_olcum) >= _OLCUM_EN_COK:
                return False
            _olcum[ad] = [v, 1, v, v, v]
        else:
            o[0] += v
            o[1] += 1
            if v < o[2]:
                o[2] = v
            if v > o[3]:
                o[3] = v
            o[4] = v
    if ha:
        if ad in _olcum_yeni or len(_olcum_yeni) < _OLCUM_EN_COK:
            _olcum_yeni[ad] = v
    return True


def _olcum_al():
    """bulut.tik() dakikada bir: ozetleri al ve sifirla."""
    global _olcum
    if not _olcum:
        return None
    d = {}
    for ad, o in _olcum.items():
        d[ad] = [round(o[0] / o[1], 4), round(o[2], 4), round(o[3], 4), round(o[4], 4), o[1]]
    _olcum = {}
    return d


# Kartlar arasi: cyd.olcum('Mutfak OLED', 'sicaklik') ayni hesaptaki baska
# bir kartin son olcumu. Sunucu dakikalik ozet gelince yollar (bulut.tik
# isler); bulut kapaliyken hicbir sey tutulmaz, None doner.
_paylasilan = {}       # 'Kart/olcum' -> son deger (None: henuz gelmedi)
_paylasilan_proje = {}  # 'Kart/olcum' -> {projeler}: proje bitince birakilir
_abone_degisti = [False]


def olcum(kart, ad):
    """Baska bir kartin son olcumu (kartin Cihazlarim'daki adi ve
    cyd.kaydet adi). Ilk cagri dinlemeye baslar, deger gelene kadar None.
    Dakikada bir tazelenir; kart basina en cok 8 olcum."""
    if not _bulut_acik():
        return None
    k = '%s/%s' % (str(kart).strip()[:32], _olcum_adi(ad))
    p = _paylasilan_proje.get(k)
    if p is None:
        if len(_paylasilan_proje) >= 8:
            raise ValueError('en cok 8 olcum dinlenebilir')
        p = _paylasilan_proje[k] = set()
        _paylasilan.setdefault(k, None)
        _abone_degisti[0] = True
    p.add(job_name())
    return _paylasilan.get(k)


def _paylasim_temizle(proje):
    """jobs: proje bitince yalniz onun dinledikleri birakilir."""
    for k in list(_paylasilan_proje):
        s = _paylasilan_proje[k]
        s.discard(proje)
        if not s:
            del _paylasilan_proje[k]
            _paylasilan.pop(k, None)
            _abone_degisti[0] = True


AYAR_DOSYA = '/ayarlar.json'


def _ayar_oku():
    try:
        import json
        with open(AYAR_DOSYA) as f:
            return json.load(f)
    except Exception:
        return {}


def ayarlar(varsayilan):
    """Projenin degistirilebilir ayarlari. Panelde ve sitede kod acmadan
    duzenlenir; kaydedilen degerler varsayilanin ustune yazilir:

        A = cyd.ayarlar({'esik': 25, 'renk': ['kirmizi', 'yesil'], 'sesli': True})
        if sicaklik > A['esik']: ...

    Liste verilirse secenektir: ilk eleman varsayilan, donen deger secilen."""
    out = {}
    for k, v in varsayilan.items():
        out[k] = v[0] if isinstance(v, (list, tuple)) and v else v
    kayit = _ayar_oku().get(job_name(), {})
    for k, v in kayit.items():
        if k not in out:
            continue
        d = varsayilan[k]
        try:
            if isinstance(d, bool):
                out[k] = bool(v)
            elif isinstance(d, int):
                out[k] = int(v)
            elif isinstance(d, float):
                out[k] = float(v)
            elif isinstance(d, (list, tuple)):
                if v in d:
                    out[k] = v
            else:
                out[k] = str(v)
        except (TypeError, ValueError):
            pass
    return out


def ayar_kaydet(proje, degerler):
    """Panel / bulut: bir projenin ayarlarini yaz (None: sil)."""
    import json
    t = _ayar_oku()
    if degerler:
        t[proje] = degerler
    else:
        t.pop(proje, None)
    with open(AYAR_DOSYA, 'w') as f:
        json.dump(t, f)
    return t.get(proje, {})


def ayar_proje(proje):
    return _ayar_oku().get(proje, {})

# cyd.py - SANAL KART (QEMU'nun ESP32 makinesi, CYD Studio sanal kart API'si).
#
# CYD'nin cyd modulunun aynisi: projeler gercek kartla ayni API'yi gorur.
# Yalniz QEMU'nun taklit etmedigi donanim sanal suruculerle degisir:
#   ekran     -> SanalEkran: piksel tutmaz (320x240 ekran 150 KB eder, yigina
#                sigmaz); cizim komutlarini gercek suruculeki 'kayit' bicimiyle
#                halka listede tutar (site ekran yansitmasinin bicimi)
#   dokunmatik-> SanalDokunma: dokunuslar disaridan (API) kuyruga konur
#   LED, isik sensoru, hoparlor -> durum tutan sanal parcalar
#   SD        -> yok (QEMU'da SPI veri yolu yok; ekran ve SD SPI'da beklerken
#                C seviyesinde takiliyordu, olculdu 21 Ara 2026)
# Gercek CYD modulu firmware'e 'cyd_gercek' adiyla gomulur; donanim disindaki
# her sey (runtime yardimcilari, sabitler, i2c) oradan gelir.
from binascii import hexlify as _hex   # modul yuklenirken bir kez: fonksiyon icinde tekrar
# tekrar 'import binascii' koprunun is parcaciginda sanal karti kilitliyordu (QEMU, 21 Ara 2026)
import cyd_gercek as _g
from cyd_gercek import *   # noqa: F401,F403  sabitler, runtime yardimcilari
import ili9341 as _ili

_g.OZELLIKLER.update(sd=False, kabuk=False, ble=False, sanal=True)
OZELLIKLER = _g.OZELLIKLER


class SanalEkran:
    """ILI9341 API'si; cizimler 'olaylar' halkasina (son KAYIT_EN komut) ve
    biri izliyorsa 'kayit' listesine gercek surucuyle ayni bicimde yazilir."""
    KAYIT_EN = 300

    def __init__(self, rotation=0, bgr=False):
        self.kayit = None
        # Sabit halka: emulasyon yavas (gercek kartin ~1/5'i); her cizimde listenin
        # basindan silmek cember ceken projeyi bogup karti cevapsiz birakiyordu.
        self._halka = [None] * self.KAYIT_EN
        self._i = 0
        self._n = 0
        self.toplam = 0
        self.isik = True
        self._rot = 0
        self.width, self.height = 320, 240
        self.rotation(rotation, bgr)

    def _k(self, op):
        # Ekrani tamamen kaplayan dolgu oncekileri gecersiz kilar: halka bastan
        # (boylece son KAYIT_EN komut cogu projede ekranin tamamini yeniden cizer)
        if op[0] == 'f' and op[1] <= 0 and op[2] <= 0 and op[3] >= self.width and op[4] >= self.height:
            self._i = 0
            self._n = 0
        self._halka[self._i] = op
        self._i = (self._i + 1) % self.KAYIT_EN
        self._n += 1
        self.toplam += 1
        if self.kayit is not None:
            self.kayit.append(op)

    @property
    def olaylar(self):
        """Son KAYIT_EN cizim komutu, eskiden yeniye."""
        if self._n < self.KAYIT_EN:
            return self._halka[:self._n]
        return self._halka[self._i:] + self._halka[:self._i]

    def reset(self):
        pass

    def rotation(self, rot, bgr=None):
        self._rot = int(rot) & 3
        self.width, self.height = (320, 240) if self._rot in (0, 2) else (240, 320)
        self._k(('r', self.width, self.height))

    def backlight(self, on):
        self.isik = bool(on)

    def fill_rect(self, x, y, w, h, color):
        self._k(('f', int(x), int(y), int(w), int(h), color))

    def fill(self, color=_ili.BLACK):
        self.fill_rect(0, 0, self.width, self.height, color)

    def pixel(self, x, y, color):
        self._k(('p', int(x), int(y), color))

    def line(self, x0, y0, x1, y1, color):
        self._k(('l', int(x0), int(y0), int(x1), int(y1), color))

    def text(self, s, x, y, color=_ili.WHITE, bg=_ili.BLACK, scale=1):
        s = str(s)
        self._k(('t', s, int(x), int(y), color, bg, scale))
        return int(x) + len(s) * 8 * scale

    def yuvarlak(self, x, y, w, h, renk, zemin, kose):
        self._k(('y', int(x), int(y), int(w), int(h), renk, zemin, kose))

    def blit(self, buf, x, y, w, h):
        self._k(('b', int(x), int(y), int(w), int(h)))

    def blit_akis(self, veri, x, y, w, h):
        self.blit(veri, x, y, w, h)

    def ikon(self, veri, x, y, renk, zemin, s):
        self._k(('i', bytes(veri[:32]), int(x), int(y), renk, zemin, s))

    # Sekiller gercek surucunun algoritmasi (fill_rect/pixel uzerinden)
    hline = _ili.ILI9341.hline
    vline = _ili.ILI9341.vline
    rect = _ili.ILI9341.rect
    circle = _ili.ILI9341.circle


class SanalDokunma:
    """XPT2046 API'si. Dokunuslar disaridan bas(x, y) ile kuyruga konur;
    touch() siradakini verir, pressed() kuyrukta dokunus var mi."""

    def __init__(self, width=320, height=240):
        self.width, self.height = width, height
        self.rotation = 0
        self._kuyruk = []

    def bas(self, x, y):
        if len(self._kuyruk) < 32:
            self._kuyruk.append((int(x), int(y)))

    def pressed(self):
        return bool(self._kuyruk)

    def touch(self):
        return self._kuyruk.pop(0) if self._kuyruk else None

    def raw(self):
        return self.touch()


_sanal = {'led': (False, False, False), 'isik': 2000, 'ses': []}


def display(rotation=None, bgr=None):
    _g.warn_shared_display()
    j = _g.job_name()
    if j:
        _g._ekran_proje = j
    if _g._display is None:
        if rotation is None:
            try:
                import settings
                rotation = settings.get('rotation', 0)
            except Exception:
                rotation = 0
        _g._display = SanalEkran(rotation, bgr)
    return _g._display


def touch(rotation=None):
    if _g._touch is None:
        d = display()
        _g._touch = SanalDokunma(d.width, d.height)
    return _g._touch


def backlight(on=True):
    display().backlight(on)


def surucu_birak(isik=False):
    _g._display = None
    _g._touch = None


def parlaklik(yuzde=None):
    if yuzde is None:
        return _g._parlak
    _g._parlak = max(5, min(100, int(yuzde)))
    display().backlight(True)
    return _g._parlak


def led(r=False, g=False, b=False):
    _sanal['led'] = (bool(r), bool(g), bool(b))


def led_off():
    led(False, False, False)


def light():
    """Sanal isik sensoru 0..4095 (buyudukce karanlik); disaridan isik_ayarla()."""
    return _sanal['isik']


def isik_mv():
    return _sanal['isik'] * 3300 // 4095 // 10


def isik_ayarla(deger):
    _sanal['isik'] = max(0, min(4095, int(deger)))


def beep(freq=1000, ms=100, volume=512):
    s = _sanal['ses']
    s.append((int(freq), int(ms)))
    if len(s) > 32:
        del s[0]
    _g.time.sleep_ms(int(ms))


def tone_off():
    pass


def mount_sd(path='/sd'):
    return None


def _site_bicimi(r):
    """Kayit komutu -> sitenin ekran cizicisinin bicimi (ekran_izle._komutlar ile ayni;
    bayt alanlari hex: JSON'a girer)."""
    t = r[0]
    if t == 't':
        return ('t', r[2], r[3], r[4], r[5], r[6], r[1])
    if t == 'y':
        return ('y',) + tuple(r[1:7]) + (_hex(r[7]).decode(),)
    if t == 'i':
        return ('i', r[2], r[3], r[4], r[5], r[6], _hex(r[1]).decode())
    if t == 'b':                       # resim: piksel yok, gri kutu
        return ('f', r[1], r[2], r[3], r[4], 0x8410)
    return r


def sanal_durum():
    """Sanal donanimin durumu (sanal kart API'si okur). 'ekran.k' sitenin
    cizicisine aynen verilir: son tam ekran dolgusundan bu yana komutlar."""
    d = _g._display
    return {'led': _sanal['led'], 'isik': _sanal['isik'], 'ses': list(_sanal['ses']),
            'ekran': None if d is None else {'w': d.width, 'h': d.height, 'isik': d.isik,
                                             'cizim': d.toplam,
                                             'k': [_site_bicimi(r) for r in d.olaylar]},
            'ekran_projesi': _g.ekran_projesi()}


# Gercek moduldeki ic cagrilar (splash, set_display, test_pattern, touch_yon,
# backlight...) modulun kendi adlarina bakar: onlar da sanal surucuyu gorsun.
for _ad in ('display', 'touch', 'backlight', 'surucu_birak', 'parlaklik', 'led', 'led_off',
            'light', 'isik_mv', 'beep', 'tone_off', 'mount_sd'):
    setattr(_g, _ad, globals()[_ad])

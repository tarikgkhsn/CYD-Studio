# cyd.py - ESP32-2432S028R ("Cheap Yellow Display") donanim katmani.
#
# Karttan bagimsiz olan her sey (durdurma, DRAM, wifi, ekran sahipligi)
# runtime.py icinde; burada sadece bu kartin donanimi var. Her sey tembel
# olusturulur: ekrana hic dokunmayan bir proje SPI veri yolunu acmaz.
from machine import Pin, SPI, SoftSPI, ADC, PWM
import time

import ili9341
from ili9341 import (color565, BLACK, WHITE, RED, GREEN, BLUE, CYAN,
                     MAGENTA, YELLOW, ORANGE, PURPLE, GREY, NAVY)
from xpt2046 import XPT2046
from runtime import (rota, rota_sil, rotalar, should_stop, sleep, job_name, claim_display,
                     release_display, display_owner, warn_shared_display,
                     dram, wifi, buton, Buton, _register_stop, _unregister_stop)
try:
    from runtime import mqtt   # cyd.mqtt(); eski gomulu cekirdekte yok
except ImportError:
    pass
try:
    # cyd.bildir() telefona bildirim, cyd.kaydet() grafik/Home Assistant,
    # cyd.ayarlar() kodsuz proje ayari; eski gomulu cekirdekte yok
    from runtime import bildir, kaydet, ayarlar, olcum
    notify, record, options, reading = bildir, kaydet, ayarlar, olcum
except ImportError:
    pass

# Bu kartin sundugu ozellikler. Sistem her kartta AYNI sistem; farklar
# veri olarak burada duruyor. Panel bu haritaya bakip desteklenmeyen
# dugmeleri gizler, cekirdek de davranisini buna gore ayarlar.
OZELLIKLER = {
    'display': True,
    'touch': True,
    'sd': True,
    'rgb_led': True,
    'light': True,
    'speaker': True,
    'ble': True,           # solo modda
    'tls': True,           # solo modda
    'wifi_config': True,
    'docs': True,
    'lite_ui': False,
    'kabuk': True,         # dokunmatik ekran kabugu (kabuk.py) - sadece CYD
}

# ---------------------------------------------------------------- pin map
TFT_SCK = 14
TFT_MOSI = 13
TFT_MISO = 12
TFT_CS = 15
TFT_DC = 2
TFT_BL = 21

TOUCH_SCK = 25
TOUCH_MOSI = 32
TOUCH_MISO = 39
TOUCH_CS = 33
TOUCH_IRQ = 36

SD_SCK = 18
SD_MOSI = 23
SD_MISO = 19
SD_CS = 5

LED_R = 4
LED_G = 16
LED_B = 17
LDR = 34
SPEAKER = 26

_display = None
_touch = None
_ekran_proje = None    # ekrana en son cizen proje (kabuk buna bakip cekilir)
_bl_pwm = None
_parlak = 100
_led = {}
_ldr = None
_spk = None


# ---------------------------------------------------------------- display
def display(rotation=None, bgr=None):
    """ILI9341'i tembel olusturur. Varsayilanlar kayitli ayarlardan gelir,
    boylece arayuzden sectigin yon yeniden baslatmada da kalir."""
    global _display, _ekran_proje
    warn_shared_display()
    j = job_name()
    if j:
        _ekran_proje = j
    if _display is None:
        if rotation is None or bgr is None:
            try:
                import settings
                if rotation is None:
                    rotation = settings.get('rotation', 0)
                if bgr is None:
                    bgr = settings.get('bgr', False)
            except Exception:
                rotation = 0 if rotation is None else rotation
                bgr = False if bgr is None else bgr
        spi = SPI(1, baudrate=40000000, polarity=0, phase=0,
                  sck=Pin(TFT_SCK), mosi=Pin(TFT_MOSI), miso=Pin(TFT_MISO))
        _display = ili9341.ILI9341(spi, cs=Pin(TFT_CS), dc=Pin(TFT_DC),
                                   bl=Pin(TFT_BL), rotation=rotation, bgr=bgr)
        _display.fill(BLACK)
    return _display


def set_display(rotation, bgr):
    """Yonu/renk duzenini aninda uygular, yeniden baslatma gerekmez."""
    d = display()
    d.rotation(int(rotation), bool(bgr))
    return d


def test_pattern(label=''):
    """Dort kenara degen cerceve + KIRMIZI kare. Cerceve kesiliyorsa yon,
    kare mavi gorunuyorsa BGR biti yanlis."""
    d = display()
    w, h = d.width, d.height
    d.fill(BLACK)
    for i in range(3):
        d.rect(i, i, w - 2 * i, h - 2 * i, WHITE)
    d.fill_rect(w - 74, h - 74, 60, 60, RED)
    d.text('KARE KIRMIZI MI?', 10, 16, WHITE, BLACK, 2)
    d.text('cerceve 4 kenarda mi?', 10, 42, GREY, BLACK, 1)
    if label:
        d.text(label, 10, 62, YELLOW, BLACK, 2)
    return d


# Ekran yonu -> dokunmatik surucusunun yonu. ili9341._ROT bu karta gore
# olculup ayarlandi; dokunmatigin 1 ve 3 donusleri ona gore ters dusuyordu
# (olculdu, 15 Ara 2026: dikeyde dort kose de caprazdakine gidiyordu).
_DOKUNMA_YON = (0, 3, 2, 1)


def touch(rotation=None):
    """XPT2046'yi ekran yonuyle eslesecek sekilde olusturur."""
    global _touch
    if _touch is None:
        d = display()
        if rotation is None:
            rotation = d._rot
        spi = SoftSPI(baudrate=1000000, polarity=0, phase=0,
                      sck=Pin(TOUCH_SCK), mosi=Pin(TOUCH_MOSI),
                      miso=Pin(TOUCH_MISO))
        # Bu kartta panelin X'i ekranin dikeyini, Y'si yatayini okuyor ve
        # ikisi de ters (olculdu, 15 Ara 2026: sol ust ham ~3700/3700, sag
        # alt ~450/350; Ayarlar'a basinca Ag/Sistem sinirina dusuyordu).
        # Kosegen koseler eksen degisimini gostermez - yalniz ters cevirme
        # yetmiyordu. Farkli CYD surumleri icin config.json'dan
        # 'dokunma_degis' / 'dokunma_ters_x' / 'dokunma_ters_y'.
        try:
            import settings
            sw = bool(settings.get('dokunma_degis', True))
            tx = bool(settings.get('dokunma_ters_x', True))
            ty = bool(settings.get('dokunma_ters_y', True))
        except Exception:
            sw = tx = ty = True
        _touch = XPT2046(spi, cs=Pin(TOUCH_CS), irq=Pin(TOUCH_IRQ, Pin.IN),
                         width=d.width, height=d.height,
                         rotation=_DOKUNMA_YON[rotation & 3],
                         swap_xy=sw, invert_x=tx, invert_y=ty)
    return _touch


class _PwmIsik:
    """ILI9341.backlight() arka isigi bl(1)/bl(0) ile surer. PWM acilinca
    pin yerine bu konur; boylece eski cagrilar parlakligi bozmaz."""

    def __init__(self, pwm):
        self.pwm = pwm

    def __call__(self, v):
        self.pwm.duty(_parlak * 1023 // 100 if v else 0)


def backlight(on=True):
    display().backlight(on)


def surucu_birak(isik=False):
    """Ekran ve dokunmatik suruculerini birak (RAM geri doner). Arka isik
    duz pine doner: isik=False ise kapali kalir. PWM de birakilir; ekran
    yeniden olusunca parlaklik() onu bastan kurar."""
    global _display, _touch, _bl_pwm
    if _bl_pwm is not None:
        try:
            _bl_pwm.deinit()
        except Exception:
            pass
        _bl_pwm = None
    _display = None
    _touch = None
    Pin(TFT_BL, Pin.OUT, value=1 if isik else 0)


def parlaklik(yuzde=None):
    """Arka isik parlakligi, %5..100. %100'de PWM acilmaz (duz pin)."""
    global _bl_pwm, _parlak
    if yuzde is None:
        return _parlak
    _parlak = max(5, min(100, int(yuzde)))
    d = display()
    if _bl_pwm is None:
        if _parlak >= 100:
            d.backlight(True)
            return _parlak
        _bl_pwm = PWM(Pin(TFT_BL), freq=2000)
        d.bl = _PwmIsik(_bl_pwm)
    d.backlight(True)
    return _parlak


def ekran_projesi():
    """Ekrana cizen proje (adi) ya da None. claim_display() de sayilir."""
    o = display_owner()
    if o and o != 'sistem':
        return o
    return _ekran_proje


def ekran_birak(ad=None):
    global _ekran_proje
    if ad is None or _ekran_proje == ad:
        _ekran_proje = None


def touch_yon(rotation):
    """Ekran donunce dokunmatigi da ayni yone cevirir."""
    t = touch()
    d = display()
    t.rotation = _DOKUNMA_YON[rotation & 3]
    t.width = d.width
    t.height = d.height
    return t


# ---------------------------------------------------------------- rgb led
def led(r=False, g=False, b=False):
    """Kart uzerindeki RGB LED (ortak anot - dusukte yanar)."""
    for name, pin, state in (('r', LED_R, r), ('g', LED_G, g), ('b', LED_B, b)):
        p = _led.get(name)
        if p is None:
            p = _led[name] = Pin(pin, Pin.OUT)
        p.value(0 if state else 1)


def led_off():
    led(False, False, False)


# ---------------------------------------------------------------- sensors
def light():
    """LDR ile ortam isigi, 0..4095 (buyudukce karanlik)."""
    global _ldr
    if _ldr is None:
        _ldr = ADC(Pin(LDR))
        _ldr.atten(ADC.ATTN_11DB)
    return _ldr.read()


def isik_mv():
    """Isik sensoru, kalibre milivolt (buyudukce KARANLIK). light()'in
    11 dB ayari oda isiginda dibe vuruyor (hep 0); 0 dB ile okur, sonra
    11 dB'ye geri doner ki light() kullanan projeler etkilenmesin.
    Olculdu (15 Ara 2026): oda isigi ~75 mV, sensor kapali ~135 mV."""
    light()
    _ldr.atten(ADC.ATTN_0DB)
    try:
        return sum(_ldr.read_uv() for _ in range(4)) // 4000
    finally:
        _ldr.atten(ADC.ATTN_11DB)


def beep(freq=1000, ms=100, volume=512):
    global _spk
    if _spk is None:
        _spk = PWM(Pin(SPEAKER))
    _spk.freq(int(freq))
    _spk.duty(int(volume))
    time.sleep_ms(int(ms))
    _spk.duty(0)


def tone_off():
    if _spk:
        _spk.duty(0)


# ---------------------------------------------------------------- sd card
def mount_sd(path='/sd'):
    """SD karti baglar. Yolu ya da None doner."""
    import os
    try:
        os.listdir(path)
        return path
    except OSError:
        pass

    # machine.SDCard(slot=3) KULLANMA: MicroPython v1.28'de ekranin SPI(1)'i
    # ile ayni donanim hattini istiyor (olculdu, 15 Ara 2026). Once SD
    # baglaninca ekran 'SPI host already in use' veriyor, once ekran acilinca
    # SDCard ESP_ERR_INVALID_STATE. sdcard.py + SPI(2) ikisiyle birlikte
    # calisiyor.
    # Kart bir islemin ortasinda resetlenirse (guc kesilmeden) SD kart SPI
    # kipinde takili kalir ve ilk CMD0'a cevap vermez ('no SD card'). CS
    # yuksekken bos saat darbeleri verip birkac kez denemek uyandiriyor
    # (olculdu, 19 Ara 2026: ucuncu denemede acildi); tek deneme projeleri
    # 'dahili flash'a dusuruyordu.
    spi = None
    try:
        import sdcard
        import time
        cs = Pin(SD_CS, Pin.OUT, value=1)
        spi = SPI(2, baudrate=1000000, polarity=0, phase=0,
                  sck=Pin(SD_SCK), mosi=Pin(SD_MOSI), miso=Pin(SD_MISO))
        card = None
        for i in range(4):
            try:
                card = sdcard.SDCard(spi, cs)
                break
            except OSError:
                if i == 3:
                    raise
                spi.write(b'\xff' * 80)
                time.sleep_ms(50)
        os.mount(card, path)
        spi.init(baudrate=20000000)
        return path
    except Exception:
        if spi is not None:
            try:
                spi.deinit()
            except Exception:
                pass
        return None


def i2c(sda=22, scl=27, freq=100000):
    """Harici sensorler icin I2C. CYD'de kullanilabilir tek cift 22/27."""
    from machine import SoftI2C
    return SoftI2C(sda=Pin(sda), scl=Pin(scl), freq=freq)


def splash(lines, rotation=None, color=WHITE, bg=NAVY, scale=2):
    d = display()
    d.fill(bg)
    y = 10
    for ln in lines:
        d.text(str(ln), 8, y, color, bg, scale)
        y += 10 * scale
    return d

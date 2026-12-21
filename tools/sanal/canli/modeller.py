# Canli sanal kartin donanim modelleri. QEMU (lcgamboa, PICSimLab ESP32 makinesi) kartin pin,
# SPI ve I2C olaylarini buraya verir; modeller gercek bir ekran/sensor gibi cevap verir.
# Hepsi QEMU'nun is parcaciginda calisir: kisa ve kilitsiz olmali.

ADC1 = {36: 0, 37: 1, 38: 2, 39: 3, 32: 4, 33: 5, 34: 6, 35: 7}
ADC2 = {4: 0, 0: 1, 2: 2, 15: 3, 13: 4, 12: 5, 14: 6, 27: 7, 25: 8, 26: 9}


def adc_kanal(gpio):
    """QEMU'nun ADC_values dizisindeki yer: ADC1 0..7, ADC2 8..17."""
    if gpio in ADC1:
        return ADC1[gpio]
    if gpio in ADC2:
        return ADC2[gpio] + 8
    return None


class Kirli:
    """Ekranin degisen bolgesi (gonderilmemis)."""
    def __init__(s):
        s.temizle()

    def temizle(s):
        s.x0 = s.y0 = 1 << 30
        s.x1 = s.y1 = -1

    def ekle(s, x0, y0, x1, y1):
        if x0 < s.x0: s.x0 = x0
        if y0 < s.y0: s.y0 = y0
        if x1 > s.x1: s.x1 = x1
        if y1 > s.y1: s.y1 = y1

    def var(s):
        return s.x1 >= 0


class Ili9341:
    """SPI ILI9341: CASET/PASET/RAMWR/MADCTL. Cerceve tamponu RGB565 (buyuk uclu), MADCTL'e
    gore 240x320 ya da 320x240."""
    ad = 'ili9341'

    def __init__(s, cs, dc, bl=None):
        s.cs, s.dc, s.bl = cs, dc, bl
        s.fb = bytearray(320 * 240 * 2)
        s.cmd = 0; s.arg = bytearray(); s.yaz = False; s.yarim = -1
        s.x0 = s.y0 = 0; s.x1 = 239; s.y1 = 319; s.x = s.y = 0
        s.madctl = 0; s.acik = False; s.kirli = Kirli(); s.surum = 0

    def boyut(s):
        # Bu kartin paneli MV kapaliyken 320x240 (yatay): surucunun _ROT tablosu ve olcum (21 Ara 2026)
        return (240, 320) if s.madctl & 0x20 else (320, 240)

    def yon(s):
        """MADCTL -> surucunun rotation degeri (ili9341._ROT)."""
        return {0x40: 0, 0x20: 1, 0x80: 2, 0xE0: 3}.get(s.madctl & 0xF7, 0)

    def bayt(s, dc, b):
        if not dc:
            s.cmd = b; s.arg = bytearray(); s.yarim = -1
            s.yaz = b == 0x2C
            if s.yaz:
                s.x, s.y = s.x0, s.y0
                s.kirli.ekle(s.x0, s.y0, s.x1, s.y1)
            elif b == 0x29: s.acik = True
            elif b == 0x28: s.acik = False
            return
        if s.yaz:
            if s.yarim < 0:
                s.yarim = b; return
            w, h = s.boyut(); x, y = s.x, s.y
            if x < w and y < h:
                o = (y * w + x) * 2; fb = s.fb
                fb[o] = s.yarim; fb[o + 1] = b
            s.yarim = -1; x += 1
            if x > s.x1:
                x = s.x0; s.y = y + 1
            s.x = x
            return
        s.arg.append(b)
        if len(s.arg) == 4 and s.cmd in (0x2A, 0x2B):
            a = s.arg
            if s.cmd == 0x2A:
                s.x0 = a[0] << 8 | a[1]; s.x1 = a[2] << 8 | a[3]; s.en_x = max(getattr(s, 'en_x', 0), s.x1)
            else:
                s.y0 = a[0] << 8 | a[1]; s.y1 = a[2] << 8 | a[3]; s.en_y = max(getattr(s, 'en_y', 0), s.y1)
        elif s.cmd == 0x36 and len(s.arg) == 1:
            if (s.madctl ^ b) & 0x20:
                s.kirli.ekle(0, 0, 319, 319)
            s.madctl = b; s.surum += 1


class Xpt2046:
    """Yazilim SPI'li (bit bit) XPT2046 dokunmatik: CLK yukselen kenarda MOSI'yi okur, MISO'yu
    surer. Dokunulunca IRQ dusuk. Koordinat: ekran pikseli -> ham deger (200..3900)."""
    ad = 'xpt2046'

    def __init__(s, kart, sck, mosi, miso, cs, irq, ham=(200, 3900)):
        s.k = kart; s.sck, s.mosi, s.miso, s.cs, s.irq = sck, mosi, miso, cs, irq
        s.ham = ham; s.basili = False; s.hx = s.hy = 0
        s.giris = 0; s.bit = 0; s.cikis = 0; s.cbit = 0; s.son_sck = 0

    def dokun(s, x, y, bas, ekran_yon=0):
        """x, y: ekranda gorunen goruntude 0..1. CYD surucusunun (cyd.touch + xpt2046.touch)
        donusumunun tersi: ekran yonu -> dokunma yonu (_DOKUNMA_YON), eksen degisimi ve iki ters
        cevirme (ayarlarin varsayilani), 300..3800 kalibrasyonu."""
        tr = (0, 3, 2, 1)[ekran_yon & 3]
        if tr == 0: nx, ny = x, y
        elif tr == 1: ny, nx = x, 1.0 - y
        elif tr == 2: nx, ny = 1.0 - x, 1.0 - y
        else: ny, nx = 1.0 - x, y
        nx, ny = 1.0 - nx, 1.0 - ny            # ters_x, ters_y
        rx, ry = ny, nx                        # eksen degisimi
        s.hx = int(300 + 3500 * rx); s.hy = int(300 + 3500 * ry)
        import time, threading
        if bas:
            if not s.basili: s.bas_zaman = time.time()
            s.basili = True; s.k.pin_sur(s.irq, 0)
            return
        # Tarayicidaki tiklama milisaniyelik; emulasyon gercek karttan ~5 kat yavas, kabuk bu kadar
        # kisa basisi kacirir. Parmak gibi en az 0.6 sn basili tut.
        kalan = 0.6 - (time.time() - getattr(s, 'bas_zaman', 0))
        def birak():
            s.basili = False; s.k.pin_sur(s.irq, 1)
        if kalan > 0: threading.Timer(kalan, birak).start()
        else: birak()

    def pin(s, g, v):
        if g == s.cs:
            if v:  # secim bitti
                s.bit = 0; s.giris = 0; s.cbit = 0
            return
        if g != s.sck or s.k.pin[s.cs]:
            return
        if v and not s.son_sck:          # yukselen kenar
            s.giris = (s.giris << 1) | (s.k.pin[s.mosi] & 1); s.bit += 1
            if s.bit == 8 and s.giris & 0x80:
                kanal = (s.giris >> 4) & 7
                if kanal == 5: d = s.hx if s.basili else 0          # X
                elif kanal == 1: d = s.hy if s.basili else 0        # Y
                elif kanal == 3: d = 400 if s.basili else 0         # Z1
                elif kanal == 4: d = 3000 if s.basili else 4095     # Z2
                else: d = 0
                # 16 bit: mesgul (0) + 12 bit veri + 3 sifir. MicroPython SoftSPI MISO'yu yukselen
                # kenardan sonra okur: komutun 8. kenarinda veri yok, ilk bit 9. kenarda.
                s.cikis = (d & 0xFFF) << 3; s.cbit = 16; s.bit = 0; s.giris = 0
                s.k.pin_sur(s.miso, 0)
            elif s.cbit:
                s.cbit -= 1
                s.k.pin_sur(s.miso, (s.cikis >> s.cbit) & 1)
            else:
                s.k.pin_sur(s.miso, 0)
        s.son_sck = v


class Ssd1306:
    """I2C SSD1306 128x64 (yatay/sayfa adresleme, gorduklerimiz). Kontrol bayti 0x00 komut,
    0x40 veri."""
    ad = 'ssd1306'

    def __init__(s, adres=0x3C, w=128, h=64):
        s.adres = adres; s.w = w; s.h = h
        s.ram = bytearray(w * h // 8); s.kirli = Kirli(); s.surum = 0
        s.ilk = True; s.veri = False; s.cmd = []; s.bekle = 0
        s.c0 = 0; s.c1 = w - 1; s.p0 = 0; s.p1 = h // 8 - 1; s.c = 0; s.p = 0
        s.acik = False; s.ters = False; s.kontrast = 0xCF

    def baslat(s):
        s.ilk = True

    def yaz(s, b):
        if s.ilk:
            s.ilk = False; s.veri = bool(b & 0x40); return 0
        if s.veri:
            o = s.p * s.w + s.c
            if 0 <= o < len(s.ram):
                s.ram[o] = b
                s.kirli.ekle(s.c, s.p * 8, s.c, s.p * 8 + 7)
            s.c += 1
            if s.c > s.c1:
                s.c = s.c0; s.p += 1
                if s.p > s.p1: s.p = s.p0
            return 0
        s.komut(b)
        return 0

    def komut(s, b):
        if s.bekle:
            s.cmd.append(b); s.bekle -= 1
            if s.bekle == 0:
                c = s.cmd
                if c[0] == 0x21: s.c0, s.c1 = c[1] & 127, c[2] & 127; s.c = s.c0
                elif c[0] == 0x22: s.p0, s.p1 = c[1] & 7, c[2] & 7; s.p = s.p0
                elif c[0] == 0x81: s.kontrast = c[1]
            return
        if b in (0x21, 0x22):
            s.cmd = [b]; s.bekle = 2
        elif b in (0x81, 0x20, 0xA8, 0xD3, 0xD5, 0xD9, 0xDA, 0xDB, 0x8D):
            s.cmd = [b]; s.bekle = 1
        elif b == 0xAF: s.acik = True; s.kirli.ekle(0, 0, s.w - 1, s.h - 1)
        elif b == 0xAE: s.acik = False; s.kirli.ekle(0, 0, s.w - 1, s.h - 1)
        elif b in (0xA6, 0xA7): s.ters = b == 0xA7; s.kirli.ekle(0, 0, s.w - 1, s.h - 1)
        elif 0xB0 <= b <= 0xB7: s.p = b & 7
        elif b <= 0x0F: s.c = (s.c & 0xF0) | b
        elif 0x10 <= b <= 0x1F: s.c = (s.c & 0x0F) | ((b & 0x0F) << 4)

    def oku(s):
        return 0


class Bmp280:
    """BMP280 sicaklik/basinc. Sabit kalibrasyonla ham degerleri, kullanicinin sectigi
    sicaklik ve basinca gore geri hesaplar (Bosch formullerinin tersi, tamsayi yaklasik)."""
    ad = 'bmp280'
    # Bosch veri sayfasindaki ornek kalibrasyon
    T = (27504, 26435, -1000)
    P = (36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000)

    def __init__(s, adres=0x76, sicaklik=24.0, basinc=1013.25):
        s.adres = adres; s.sicaklik = sicaklik; s.basinc = basinc
        s.reg = bytearray(256); s.ptr = 0; s.ilk = True
        s.reg[0xD0] = 0x58
        import struct
        kal = struct.pack('<HhhHhhhhhhhh', *(s.T + s.P))
        s.reg[0x88:0x88 + 24] = kal
        s.hesapla()

    def hesapla(s):
        t1, t2, t3 = s.T
        # sicakliktan ham adc_T: t_fine ~ sicaklik*5120 ; ikili arama
        hedef = s.sicaklik
        lo, hi = 0, 1 << 20
        for _ in range(40):
            m = (lo + hi) // 2
            v1 = (m / 16384.0 - t1 / 1024.0) * t2
            v2 = ((m / 131072.0 - t1 / 8192.0) ** 2) * t3
            if (v1 + v2) / 5120.0 < hedef: lo = m
            else: hi = m
        adc_t = lo
        v1 = (adc_t / 16384.0 - t1 / 1024.0) * t2; v2 = ((adc_t / 131072.0 - t1 / 8192.0) ** 2) * t3
        tf = v1 + v2
        p = s.P
        def bas(adc_p):
            a = tf / 2.0 - 64000.0; b = a * a * p[5] / 32768.0; b = b + a * p[4] * 2.0
            b = b / 4.0 + p[3] * 65536.0; a = (p[2] * a * a / 524288.0 + p[1] * a) / 524288.0
            a = (1.0 + a / 32768.0) * p[0]
            if a == 0: return 0
            x = 1048576.0 - adc_p; x = (x - b / 4096.0) * 6250.0 / a
            a = p[8] * x * x / 2147483648.0; b = x * p[7] / 32768.0
            return (x + (a + b + p[6]) / 16.0) / 100.0
        lo, hi = 0, 1 << 20
        for _ in range(40):
            m = (lo + hi) // 2
            if bas(m) > s.basinc: lo = m
            else: hi = m
        adc_p = lo
        r = s.reg
        r[0xF7] = (adc_p >> 12) & 255; r[0xF8] = (adc_p >> 4) & 255; r[0xF9] = (adc_p << 4) & 255
        r[0xFA] = (adc_t >> 12) & 255; r[0xFB] = (adc_t >> 4) & 255; r[0xFC] = (adc_t << 4) & 255

    def ayarla(s, d):
        s.sicaklik = float(d.get('sicaklik', s.sicaklik)); s.basinc = float(d.get('basinc', s.basinc))
        s.hesapla()

    def baslat(s):
        s.ilk = True

    def yaz(s, b):
        if s.ilk:
            s.ptr = b; s.ilk = False
        else:
            if s.ptr not in (0xD0,) and s.ptr < 0x88 or s.ptr >= 0xF2:
                s.reg[s.ptr] = b
            s.ptr = (s.ptr + 1) & 255
        return 0

    def oku(s):
        v = s.reg[s.ptr]; s.ptr = (s.ptr + 1) & 255
        return v


class Aht20:
    """AHT20 sicaklik/nem: 0xAC ile olcum, 7 bayt okunur (durum + 20 bit nem + 20 bit sicaklik + crc)."""
    ad = 'aht20'

    def __init__(s, adres=0x38, sicaklik=24.0, nem=45.0):
        s.adres = adres; s.sicaklik = sicaklik; s.nem = nem; s.cevap = bytearray(b'\x1c'); s.i = 0

    def ayarla(s, d):
        s.sicaklik = float(d.get('sicaklik', s.sicaklik)); s.nem = float(d.get('nem', s.nem))

    def baslat(s):
        s.i = 0

    def yaz(s, b):
        if b == 0xAC:
            h = int(max(0, min(100, s.nem)) / 100 * (1 << 20)) & 0xFFFFF
            t = int((s.sicaklik + 50) / 200 * (1 << 20)) & 0xFFFFF
            d = bytearray([0x1C, h >> 12, (h >> 4) & 255, ((h & 15) << 4) | (t >> 16), (t >> 8) & 255, t & 255])
            crc = 0xFF
            for x in d:
                crc ^= x
                for _ in range(8):
                    crc = ((crc << 1) ^ 0x31) & 255 if crc & 0x80 else (crc << 1) & 255
            s.cevap = d + bytes([crc])
        return 0

    def oku(s):
        v = s.cevap[s.i] if s.i < len(s.cevap) else 0
        s.i += 1
        return v


I2C_TURLER = {'ssd1306': Ssd1306, 'bmp280': Bmp280, 'aht20': Aht20}


# ---------------------------------------------------------------- 21 Ara: katalog modelleri
class _I2cKayit:
    """Kayit tabanli I2C aygitlari icin taban: ilk yazilan bayt adres, sonra ardisik okuma/yazma."""
    def __init__(s, adres):
        s.adres = adres; s.reg = bytearray(256); s.ptr = 0; s.ilk = True

    def baslat(s):
        s.ilk = True

    def yaz(s, b):
        if s.ilk:
            s.ptr = b; s.ilk = False
        else:
            s.yazildi(s.ptr, b); s.ptr = (s.ptr + 1) & 255
        return 0

    def yazildi(s, r, b):
        s.reg[r] = b

    def oku(s):
        v = s.reg[s.ptr]; s.ptr = (s.ptr + 1) & 255
        return v


def _crc8(d, poly=0x31, ilk=0xFF):
    c = ilk
    for x in d:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ poly) & 255 if c & 0x80 else (c << 1) & 255
    return c


class Sht31:
    """SHT31: 0x2400 (tek olcum) komutu, 6 bayt: T (2+crc), H (2+crc)."""
    ad = 'sht31'

    def __init__(s, adres=0x44, sicaklik=24.0, nem=45.0):
        s.adres = adres; s.sicaklik = sicaklik; s.nem = nem; s.cevap = b''; s.i = 0; s.komut = []

    def ayarla(s, d):
        s.sicaklik = float(d.get('sicaklik', s.sicaklik)); s.nem = float(d.get('nem', s.nem))

    def baslat(s):
        s.i = 0; s.komut = []

    def yaz(s, b):
        s.komut.append(b)
        if len(s.komut) == 2:
            t = int(max(0, min(65535, (s.sicaklik + 45) * 65535 / 175)))
            h = int(max(0, min(65535, s.nem * 65535 / 100)))
            tb, hb = bytes([t >> 8, t & 255]), bytes([h >> 8, h & 255])
            s.cevap = tb + bytes([_crc8(tb)]) + hb + bytes([_crc8(hb)])
        return 0

    def oku(s):
        v = s.cevap[s.i] if s.i < len(s.cevap) else 0
        s.i += 1
        return v


class Bh1750:
    """BH1750: komut yaz (0x10 surekli yuksek cozunurluk vb.), 2 bayt oku: lux * 1.2."""
    ad = 'bh1750'

    def __init__(s, adres=0x23, lux=300.0):
        s.adres = adres; s.lux = lux; s.i = 0

    def ayarla(s, d):
        s.lux = float(d.get('lux', s.lux))

    def baslat(s):
        s.i = 0

    def yaz(s, b):
        return 0

    def oku(s):
        v = int(max(0, min(65535, s.lux * 1.2)))
        b = (v >> 8) if s.i == 0 else (v & 255)
        s.i += 1
        return b & 255


class Mpu6050(_I2cKayit):
    """MPU6050: WHO_AM_I (0x75) = 0x68, ivme 0x3B.., sicaklik 0x41, jiroskop 0x43.. (+-2 g: 16384/g)."""
    ad = 'mpu6050'

    def __init__(s, adres=0x68, ax=0.0, ay=0.0, az=1.0):
        _I2cKayit.__init__(s, adres); s.reg[0x75] = 0x68; s.reg[0x6B] = 0x40
        s.d = {'ax': ax, 'ay': ay, 'az': az}; s.hesapla()

    def ayarla(s, d):
        for k in ('ax', 'ay', 'az'):
            if k in d: s.d[k] = float(d[k])
        s.hesapla()

    def hesapla(s):
        import struct
        a = [int(max(-32768, min(32767, s.d[k] * 16384))) for k in ('ax', 'ay', 'az')]
        t = int((24.0 - 36.53) * 340)
        s.reg[0x3B:0x49] = struct.pack('>hhhhhhh', a[0], a[1], a[2], t, 0, 0, 0)

    def yazildi(s, r, b):
        if r not in range(0x3B, 0x49) and r != 0x75: s.reg[r] = b


class Ds3231(_I2cKayit):
    """DS3231: 0x00-0x06 BCD saat (sunucunun yerel saati, Turkiye UTC+3), 0x11-0x12 sicaklik."""
    ad = 'ds3231'

    def __init__(s, adres=0x68):
        _I2cKayit.__init__(s, adres); s.fark = 0

    def baslat(s):
        s.ilk = True
        import time
        t = time.gmtime(time.time() + 3 * 3600 + s.fark)
        bcd = lambda v: ((v // 10) << 4) | (v % 10)
        s.reg[0:7] = bytes([bcd(t[5]), bcd(t[4]), bcd(t[3]), bcd(t[6] + 1), bcd(t[2]), bcd(t[1]), bcd(t[0] % 100)])
        s.reg[0x11] = 24; s.reg[0x12] = 0

    def yazildi(s, r, b):
        if r <= 6:   # saati kurmak: fark olarak tut
            import time, calendar
            s.reg[r] = b
            dc = lambda v: (v >> 4) * 10 + (v & 15)
            try:
                t = calendar.timegm((2000 + dc(s.reg[6]), dc(s.reg[5] & 0x1F), dc(s.reg[4]), dc(s.reg[2] & 0x3F), dc(s.reg[1]), dc(s.reg[0] & 0x7F), 0, 0, 0))
                s.fark = t - (time.time() + 3 * 3600)
            except Exception:
                pass
        else:
            s.reg[r] = b


class Pcf8574:
    """PCF8574: yazilan bayt cikislar; okuma = cikis & giris (dis dunyadan 0'a cekilenler). Degisince durum."""
    ad = 'pcf8574'

    def __init__(s, adres=0x20, giris=255):
        s.adres = adres; s.cikis = 255; s.giris = giris; s.surum = 0

    def ayarla(s, d):
        s.giris = int(d.get('giris', s.giris)) & 255; s.surum += 1

    def baslat(s):
        pass

    def yaz(s, b):
        if b != s.cikis: s.cikis = b; s.surum += 1
        return 0

    def oku(s):
        return s.cikis & s.giris

    def durum(s):
        return {'cikis': s.cikis & s.giris}


class Lcd1602:
    """PCF8574 sirtlikli HD44780 (I2C 0x27): bit duzeni P0=RS P1=RW P2=E P3=isik P4-7=D4-7, 4 bit kip.
    E'nin dusen kenarinda yarim bayt alinir; iki yarim = komut ya da karakter. 16x2 metin + isik."""
    ad = 'lcd1602'

    def __init__(s, adres=0x27):
        s.adres = adres; s.son = 0; s.yarim = None; s.ram = bytearray(b' ' * 80)
        s.adr = 0; s.isik = False; s.surum = 0; s.dort = False; s.artis = 1; s.acik = True

    def baslat(s):
        pass

    def yaz(s, b):
        isik = bool(b & 8)
        if isik != s.isik: s.isik = isik; s.surum += 1
        if (s.son & 4) and not (b & 4):           # E dustu: veri al
            n = b >> 4
            if not s.dort:
                # acilis: 8 bit kipte 0x3/0x2 yarim baytlar; 0x2 gelince 4 bit kip
                if n == 2: s.dort = True; s.yarim = None
            elif s.yarim is None:
                s.yarim = n
            else:
                s.bayt((s.yarim << 4) | n, bool(b & 1)); s.yarim = None
        s.son = b
        return 0

    def bayt(s, v, rs):
        if rs:
            if 0 <= s.adr < 80: s.ram[s.adr] = v
            s.adr = (s.adr + s.artis) % 80; s.surum += 1
        elif v == 0x01:
            s.ram[:] = b' ' * 80; s.adr = 0; s.surum += 1
        elif v & 0x80:
            s.adr = v & 0x7F
        elif v & 0x40:
            pass                                  # CGRAM (ozel karakter): gosterilmez
        elif v & 0x08:
            s.acik = bool(v & 4); s.surum += 1
        elif v & 0x04:
            s.artis = 1 if v & 2 else -1
        elif v == 0x02:
            s.adr = 0

    def oku(s):
        return 0

    def durum(s):
        if not s.acik: return {'satir': ['', ''], 'isik': s.isik}
        c = lambda b: ''.join(chr(x) if 32 <= x < 127 else ' ' for x in b)
        return {'satir': [c(s.ram[0:16]), c(s.ram[0x40:0x50])], 'isik': s.isik}


I2C_TURLER.update({'sht31': Sht31, 'bh1750': Bh1750, 'mpu6050': Mpu6050, 'ds3231': Ds3231, 'pcf8574': Pcf8574, 'lcd1602': Lcd1602})

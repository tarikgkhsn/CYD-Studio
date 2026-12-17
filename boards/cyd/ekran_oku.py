# Ekranin piksellerini okur (ekran_izle'nin piksel yolu; sitede "Ekrani goruntule").
#
# Kare tamponu tutmuyoruz (320x240x2 = 150 KB): goruntu ILI9341'in kendi
# belleginden (GRAM) okunur - RAMRD (0x2E), MISO hatti CYD'de bagli. Ekran
# hangi projede ne cizdiyse o gelir. Bant bant (SATIR satir) okunur, RGB565'e
# cevrilir ve basit tekrar sikistirmasiyla (RLE) paketlenir; duz renkli
# ekranlar birkac KB'a iner. Tamponlar her cagrida ayrilir, sonra birakilir:
# modul kalici RAM tutmaz (bulut cagridan sonra modulu de atar).
#
# RLE: bayt h; h < 128 -> ardindan h+1 piksel duz (2'ser bayt, buyuk uclu);
# h >= 128 -> ardindan tek renk (2 bayt), h-126 kez (2..129).
#
# Okuma 40 MHz'te olmaz (ILI9341 okumada en cok ~6,6 MHz; 8 MHz'te tek bit
# hatalari olculdu): bant boyunca SPI 6 MHz'e iner, sonra geri alinir. Veri
# bir kukla bayttan kisa bir gecikmeyle gelir (CYD'de 6. bitte basliyor);
# kayma, 18 bitlik renklerin alt 2 biti hep 0 oldugundan ilk bantta olculur.

import micropython

SATIR = 4
_kayma = None


@micropython.viper
def _cevir(src: ptr8, n: int, o: int, dst: ptr8):
    # o: bit kaymasi (bayt + bit). Piksel basina 3 bayt -> RGB565 (2 bayt).
    i = o >> 3
    sh = o & 7
    ters = 8 - sh
    k = 0
    j = 0
    while k < n:
        b0 = ((src[i] << sh) | (src[i + 1] >> ters)) & 0xff
        b1 = ((src[i + 1] << sh) | (src[i + 2] >> ters)) & 0xff
        b2 = ((src[i + 2] << sh) | (src[i + 3] >> ters)) & 0xff
        c = ((b0 & 0xf8) << 8) | ((b1 & 0xfc) << 3) | (b2 >> 3)
        dst[j] = c >> 8
        dst[j + 1] = c & 0xff
        i += 3
        j += 2
        k += 1


@micropython.viper
def _uyum(src: ptr8, n: int, o: int) -> int:
    # Bu kaymayla okunan renk baytlarinin alt 2 biti 0 mi (dogru hizalama)?
    i = o >> 3
    sh = o & 7
    ters = 8 - sh
    hata = 0
    k = 0
    while k < n:
        b = ((src[i] << sh) | (src[i + 1] >> ters)) & 0xff
        hata += b & 3
        i += 1
        k += 1
    return hata


@micropython.viper
def _rle(src: ptr8, n: int, dst: ptr8, p: int) -> int:
    i = 0
    while i < n:
        c0 = src[2 * i]
        c1 = src[2 * i + 1]
        j = i + 1
        while j < n and j - i < 129 and src[2 * j] == c0 and src[2 * j + 1] == c1:
            j += 1
        if j - i >= 2:
            dst[p] = j - i + 126
            dst[p + 1] = c0
            dst[p + 2] = c1
            p += 3
            i = j
        else:
            s = i
            i += 1
            while i < n and i - s < 128:
                if i + 1 < n and src[2 * i] == src[2 * i + 2] and \
                        src[2 * i + 1] == src[2 * i + 3]:
                    break
                i += 1
            dst[p] = i - s - 1
            p += 1
            k = s
            while k < i:
                dst[p] = src[2 * k]
                dst[p + 1] = src[2 * k + 1]
                p += 2
                k += 1
    return p


def _bant(d, x, y, w, h, raw):
    s = d.spi
    k4 = bytearray(4)
    with d._lock:
        d.cs(0)
        d.dc(0)
        s.write(b'\x2a')
        d.dc(1)
        x2 = x + w - 1
        k4[0] = x >> 8
        k4[1] = x & 0xff
        k4[2] = x2 >> 8
        k4[3] = x2 & 0xff
        s.write(k4)
        d.dc(0)
        s.write(b'\x2b')
        d.dc(1)
        y2 = y + h - 1
        k4[0] = y >> 8
        k4[1] = y & 0xff
        k4[2] = y2 >> 8
        k4[3] = y2 & 0xff
        s.write(k4)
        d.dc(0)
        s.write(b'\x2e')
        d.dc(1)
        try:
            s.init(baudrate=6000000)
            s.readinto(raw, 0)
        finally:
            d.cs(1)
            s.init(baudrate=40000000)


def oku(x, y, w, h, y0=None, butce=3000):
    """(x, y, w, h) bolgesini y0 satirindan baslayip yaklasik butce bayt RLE
    dolana kadar okur. (sonraki_y, rle_baytlari) doner; sonraki_y == y + h
    ise bolge bitti. Ekran hic acilmadiysa ValueError."""
    global _kayma
    import cyd
    d = cyd._display
    if d is None:
        raise ValueError('ekran kullanilmiyor')
    x = max(0, min(int(x), d.width - 1))
    w = max(1, min(int(w), d.width - x))
    son = max(0, min(int(y) + int(h), d.height))
    y = max(0, int(y) if y0 is None else int(y0))
    satir = max(1, min(SATIR * 320 // w, 64))
    n = w * satir
    raw = bytearray(3 * n + 3)
    tmp = bytearray(2 * n)
    dst = bytearray(butce + 2 * n + n // 128 + 2)
    p = 0
    while y < son and p < butce:
        r = min(satir, son - y)
        m = w * r
        _bant(d, x, y, w, r, memoryview(raw)[:3 * m + 3])
        if _kayma is None:
            # en az hatali kayma (0..15 bit; CYD'de 6-8 MHz'te 6 olculdu: kukla
            # bayt 6 bit); duz siyahta hepsi 0 verir, o zaman olagan deger
            en, hata = 6, _uyum(raw, 3 * m - 2, 6)
            for o in range(16):
                e = _uyum(raw, 3 * m - 2, o)
                if e < hata:
                    en, hata = o, e
            if hata == 0 and any(raw[2:64]):
                _kayma = en
            o = en
        else:
            o = _kayma
        _cevir(raw, m, o, tmp)
        p = _rle(tmp, m, dst, p)
        y += r
    return y, bytes(dst[:p])

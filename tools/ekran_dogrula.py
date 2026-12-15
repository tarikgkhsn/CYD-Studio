# ekran_dogrula.py - C ekran surucusu (_ekran) Python surucusuyle ayni mi?
#
# Kartta calisir:  mpremote connect /dev/ttyUSB0 run tools/ekran_dogrula.py
# (main'i keser; bitince karti yeniden baslat).
#
# Her sekli bir kez C ile (sol yari), bir kez Python yoluyla (sag yari)
# cizer, ekranin belleginden geri okur (ILI9341 RAMRD, MISO) ve pikselleri
# karsilastirir. Geri okuma 8 MHz'de bazen bayt bozuyor: 4 MHz'de 3 kez
# okunup cogunluk alinir. Beklenen: "sonuc: N/N ayni".
import cyd, kabuk, time
d = cyd.display()
print('C surucusu:', d._c is not None)
spi = d.spi

def oku(x, y, w, h):
    # ILI9341 RAMRD: 1 bos bayt + piksel basina 3 bayt (R,G,B, ust 6 bit)
    with d._lock:
        spi.init(baudrate=4000000)
        d._window(x, y, w, h)
        d.cs(0); d.dc(0); spi.write(b'\x2e'); d.dc(1)
        spi.read(1)
        b = spi.read(w * h * 3)
        d.cs(1)
        spi.init(baudrate=40000000)
    return bytes(b)

def oku3(x, y, w, h):
    r = [oku(x, y, w, h) for _ in range(3)]
    out = bytearray(len(r[0]))
    for i in range(0, len(out), 3):
        p = [q[i:i + 3] for q in r]
        out[i:i + 3] = p[0] if p[0] == p[1] or p[0] == p[2] else p[1]
    return bytes(out)

def ciz(fn):
    fn(0)                       # C ile, sol yarida
    c = d._c; d._c = None
    import ili9341
    if d._yazi is None:
        d._yazi = bytearray(ili9341._TAMPON); d._kaynak = bytearray(ili9341._TAMPON // 4)
    try:
        fn(160)                 # Python ile, sag yarida
    finally:
        d._c = c

testler = [
    ('yazi x1', lambda o: d.text('Ab*09 ~zq', o + 2, 10, 0xF800, 0x001F), (0, 10, 100, 8)),
    ('yazi x2', lambda o: d.text('Gy%', o + 3, 22, 0x07E0, 0x2104, 2), (0, 22, 60, 16)),
    ('yazi x3', lambda o: d.text('W', o + 1, 40, 0xFFE0, 0x0000, 3), (0, 40, 30, 24)),
    ('kutu', lambda o: kabuk.yuvarlak(d, o + 5, 70, 90, 30, 0x9EF7, 0x18E3), (0, 70, 100, 30)),
    ('ikon', lambda o: kabuk.ikon(d, kabuk._I_ATOLYE, o + 4, 104, 0xFFFF, 0x4208), (0, 104, 40, 32)),
    ('cizgi', lambda o: d.line(o + 2, 140, o + 70, 175, 0xFD20), (0, 140, 80, 40)),
    ('dik cizgi', lambda o: d.line(o + 150, 100, o + 120, 230, 0x07FF), (115, 100, 40, 135)),
    ('ters cizgi', lambda o: d.line(o + 80, 235, o + 2, 200, 0xF81F), (0, 198, 85, 40)),
    ('nokta', lambda o: d.pixel(o + 90, 150, 0x1234), (85, 145, 10, 10)),
    ('dolgu', lambda o: d.fill_rect(o + 100, 10, 30, 20, 0x7BEF), (95, 5, 40, 30)),
]
d.fill_rect(0, 0, 320, 240, 0)
import gc
tamam = 0
for ad, fn, (x, y, w, h) in testler:
    ciz(fn)
    fark = dolu = 0
    for sy in range(y, y + h, 8):
        sh = min(8, y + h - sy)
        gc.collect()
        a = oku3(x, sy, w, sh); b = oku3(x + 160, sy, w, sh)
        fark += sum(1 for i in range(0, len(a), 3) if a[i:i + 3] != b[i:i + 3])
        dolu += sum(1 for i in range(0, len(a), 3) if a[i:i + 3] != b'\x00\x00\x00')
    print('%-8s %s  (farkli piksel %d / %d, siyah olmayan %d)' % (ad, 'AYNI' if fark == 0 else 'FARKLI', fark, w * h, dolu))
    tamam += fark == 0
print('sonuc: %d/%d ayni' % (tamam, len(testler)))

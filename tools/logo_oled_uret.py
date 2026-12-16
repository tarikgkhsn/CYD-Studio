"""OLED acilis logosunu uretir: boards/oled/logo_oled.py (firmware'e gomulur).

CYD'deki logonun (tools/logo_uret.py) 128x64 tek renk SSD1306 karsiligi:
solda C + ok + nokta simgesi ve kesik halka, sagda "CYD" / "STUDIO".
PC'de 4x buyuk cizilip kucultulur ve esiklenir (kartta yumusatma yok).
Cikti dogrudan SSD1306 tamponunun bicimindedir (MONO_VLSB, 1024 bayt):
kart onu tampona kopyalar, framebuf kurmaz, RAM'de ikinci kopya tutmaz.

    pip install Pillow
    python tools/logo_oled_uret.py [--onizleme onizleme.png]
"""
import math
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from logo_uret import font  # noqa: E402  (ayni yazi tipi ve eksen ayari)

HERE = os.path.dirname(os.path.abspath(__file__))
CIKTI = os.path.join(os.path.dirname(HERE), 'boards', 'oled', 'logo_oled.py')
W, H = 128, 64
K = 4
ESIK = 110


def ciz():
    img = Image.new('L', (W * K, H * K), 0)
    d = ImageDraw.Draw(img)
    cx, cy = 31 * K, 32 * K

    rr = 29 * K                        # kesik dis halka
    for a in range(0, 360, 15):
        d.arc((cx - rr, cy - rr, cx + rr, cy + rr), a, a + 8, fill=255,
              width=K)

    cr = 21 * K                        # C yayi, yuvarlak uclu
    kal = 4 * K
    d.arc((cx - cr, cy - cr, cx + cr, cy + cr), 50, 310, fill=255, width=kal)
    for a in (50, 310):
        r = cr - kal / 2
        x = cx + r * math.cos(math.radians(a))
        y = cy + r * math.sin(math.radians(a))
        d.ellipse((x - kal / 2, y - kal / 2, x + kal / 2, y + kal / 2),
                  fill=255)

    ok = [(cx - 6 * K, cy - 7 * K), (cx + 3 * K, cy), (cx - 6 * K, cy + 7 * K)]
    d.line(ok, fill=255, width=3 * K, joint='curve')
    for x, y in (ok[0], ok[2]):
        d.ellipse((x - 1.5 * K, y - 1.5 * K, x + 1.5 * K, y + 1.5 * K),
                  fill=255)
    nr = 3 * K                         # nokta
    d.ellipse((cx + 11 * K - nr, cy - nr, cx + 11 * K + nr, cy + nr),
              fill=255)

    def yaz(metin, px, kalinlik, aralik, y):
        f = font(px * K, kalinlik, px)
        x = 70 * K
        for c in metin:
            b = f.getbbox(c)
            d.text((x - b[0], y * K - b[1]), c, font=f, fill=255)
            x += (b[2] - b[0]) + aralik * K
        return x // K

    yaz('CYD', 22, 800, 2, 16)
    yaz('STUDIO', 9, 650, 1, 42)
    return img.resize((W, H), Image.LANCZOS).point(
        lambda v: 255 if v >= ESIK else 0)


def vlsb(img):
    """SSD1306 tampon bicimi: her bayt 8 dikey piksel, alt bit ustte."""
    px = img.load()
    out = bytearray(W * H // 8)
    for sayfa in range(H // 8):
        for x in range(W):
            b = 0
            for bit in range(8):
                if px[x, sayfa * 8 + bit]:
                    b |= 1 << bit
            out[sayfa * W + x] = b
    return bytes(out)


def main():
    img = ciz()
    with open(CIKTI, 'w') as f:
        f.write('# logo_oled.py - tools/logo_oled_uret.py URETIR, elle duzenleme.\n'
                '# 128x64 acilis logosu, SSD1306 tampon bicimi (MONO_VLSB).\n'
                '# Firmware\'e gomulunce flash\'ta durur, RAM yemez.\n')
        f.write('W = %d\nH = %d\nLOGO = %r\n' % (W, H, vlsb(img)))
    if '--onizleme' in sys.argv:
        img.convert('RGB').resize((W * 4, H * 4), Image.NEAREST).save(
            sys.argv[sys.argv.index('--onizleme') + 1])
    print('yazildi: %s (%d bayt)' % (CIKTI, os.path.getsize(CIKTI)))


if __name__ == '__main__':
    main()

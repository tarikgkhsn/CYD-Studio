"""CYD acilis logosunu uretir: boards/cyd/logo_veri.py (firmware'e gomulur).

Kartta yumusatma (anti-aliasing) yok ve yerlesik yazi tipi 8x8; buyutunce
basamakli gorunuyor. Logo hic degismedigi icin burada, PC'de 4x buyuk cizilip
yumusak kenarlarla kucultulur ve kartin ekran bicimine (RGB565, yuksek bayt
once) cevrilir. Gomulu veri flash'ta durur, RAM yemez; kart yalniz donen
halka animasyonunu ustune cizer (boards/cyd/kabuk.py -> acilis).

    pip install Pillow
    python tools/logo_uret.py [--font /yol/AdwaitaSans-Regular.ttf]
                              [--onizleme onizleme.png]

Varsayilan yazi tipi Adwaita Sans (Inter'den turetilmis, degisken kalinlik).
"""
import os
import sys

import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
CIKTI = os.path.join(os.path.dirname(HERE), 'boards', 'cyd', 'logo_veri.py')

FONT = '/usr/share/fonts/Adwaita/AdwaitaSans-Regular.ttf'
if '--font' in sys.argv:
    FONT = sys.argv[sys.argv.index('--font') + 1]

K = 4                                  # supersampling katsayisi
ZEMIN = (8, 13, 23)
MAVI = (139, 220, 255)
MAVI2 = (112, 200, 255)
BEYAZ = (232, 248, 255)
GRI = (127, 155, 181)

# Kartla ortak olculer (kabuk.py ayni degerleri kullanir)
R1, R2, R3 = 46, 54, 38
S = 2 * R2 + 6                         # logo karesi 114x114


def font(boyut, kalinlik, px):
    """boyut: cizim boyutu (K kat), px: ekrandaki gercek boyut. Adwaita
    Sans'in eksenleri [optik boyut 14-32, kalinlik 100-900] sirasinda."""
    f = ImageFont.truetype(FONT, boyut)
    try:
        eksen = [x['name'] for x in f.get_variation_axes()]
        deger = []
        for e in eksen:
            if e == b'Weight':
                deger.append(kalinlik)
            elif e == b'Optical size':
                deger.append(max(14, min(32, px)))
            else:
                deger.append(0)
        f.set_variation_by_axes(deger)
    except Exception:
        pass                           # degisken degilse oldugu gibi
    return f


def rgb565(img):
    """RGB goruntu -> ekranin bekledigi big-endian RGB565 baytlari."""
    out = bytearray()
    veri = img.get_flattened_data() if hasattr(img, 'get_flattened_data') \
        else img.getdata()
    for r, g, b in veri:
        v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out += bytes((v >> 8, v & 0xFF))
    return bytes(out)


def logo():
    n = S * K
    o = n / 2
    img = Image.new('RGB', (n, n), ZEMIN)

    # cekirdek parlamasi: gercek bulaniklik (CSS blur gibi)
    glow = Image.new('RGB', (n, n), ZEMIN)
    g = ImageDraw.Draw(glow)
    r = 26 * K
    g.ellipse((o - r, o - r, o + r, o + r), fill=(40, 120, 190))
    glow = glow.filter(ImageFilter.GaussianBlur(14 * K))
    img = Image.blend(img, glow, 0.55)
    d = ImageDraw.Draw(img)

    def halka(rr, renk, kal=1):
        rr *= K
        d.ellipse((o - rr, o - rr, o + rr, o + rr), outline=renk,
                  width=kal * K)

    halka(R2, (20, 34, 50))
    halka(R1, (29, 50, 69))
    rr = R3 * K                        # kesik cizgili ic halka
    for a in range(0, 360, 12):
        d.arc((o - rr, o - rr, o + rr, o + rr), a, a + 6, fill=(24, 40, 58),
              width=K)

    # logo: C yayi (uclari yuvarlak), > oku, nokta - hafif isilti ile
    cr = 20 * K
    isik = Image.new('RGB', (n, n), (0, 0, 0))
    ImageDraw.Draw(isik).arc((o - cr, o - cr, o + cr, o + cr), 50, 310,
                             fill=MAVI, width=5 * K)
    isik = isik.filter(ImageFilter.GaussianBlur(4 * K))
    img = ImageChops.add(img, isik.point(lambda v: int(v * 0.45)))
    d = ImageDraw.Draw(img)
    d.arc((o - cr, o - cr, o + cr, o + cr), 50, 310, fill=MAVI, width=5 * K)
    for a in (50, 310):                # yuvarlak uclar
        x = o + cr * math.cos(math.radians(a)) - 2.5 * K * math.cos(math.radians(a))
        y = o + cr * math.sin(math.radians(a)) - 2.5 * K * math.sin(math.radians(a))
        d.ellipse((x - 2.5 * K, y - 2.5 * K, x + 2.5 * K, y + 2.5 * K),
                  fill=MAVI)
    ok = [(o - 7 * K, o - 9 * K), (o + 6 * K, o), (o - 7 * K, o + 9 * K)]
    d.line(ok, fill=BEYAZ, width=3 * K, joint='curve')
    for x, y in (ok[0], ok[2]):
        d.ellipse((x - 1.5 * K, y - 1.5 * K, x + 1.5 * K, y + 1.5 * K),
                  fill=BEYAZ)
    d.ellipse((o + 10 * K - 2.5 * K, o - 2.5 * K, o + 10 * K + 2.5 * K,
               o + 2.5 * K), fill=MAVI)
    return img.resize((S, S), Image.LANCZOS)


def yazi(metin, boyut, kalinlik, aralik, renk):
    """Harf aralikli yazi, siki kutuya kirpilmis."""
    f = font(boyut * K, kalinlik, boyut)
    gen = [f.getbbox(c) for c in metin]
    w = sum(b[2] - b[0] for b in gen) + aralik * K * (len(metin) - 1)
    asc, desc = f.getmetrics()
    img = Image.new('RGB', (int(w) + 4 * K, asc + desc), ZEMIN)
    d = ImageDraw.Draw(img)
    x = 2 * K
    for c, b in zip(metin, gen):
        d.text((x - b[0], 0), c, font=f, fill=renk)
        x += (b[2] - b[0]) + aralik * K
    kutu = img.point(lambda v: 255 if v > ZEMIN[2] + 6 else 0).convert('L').getbbox()
    if kutu:
        img = img.crop((kutu[0] - K, kutu[1] - K, kutu[2] + K, kutu[3] + K))
    w, h = img.size
    return img.resize((max(1, w // K), max(1, h // K)), Image.LANCZOS)


def main():
    lg = logo()
    cyd = yazi('CYD', 40, 750, 10, BEYAZ)
    st = yazi('STUDIO', 10, 600, 6, GRI)
    with open(CIKTI, 'w') as f:
        f.write('# logo_veri.py - tools/logo_uret.py URETIR, elle duzenleme.\n'
                '# Acilis logosu, RGB565 (yuksek bayt once). Firmware\'e\n'
                '# gomulunce flash\'ta durur, RAM yemez.\n')
        for ad, img in (('LOGO', lg), ('CYD', cyd), ('STUDIO', st)):
            w, h = img.size
            f.write('%s_W = %d\n%s_H = %d\n%s = %r\n'
                    % (ad, w, ad, h, ad, rgb565(img)))
    onizle = Image.new('RGB', (320, 240), ZEMIN)
    onizle.paste(lg, (160 - S // 2, 82 - S // 2))
    onizle.paste(cyd, (160 - cyd.size[0] // 2, 148))
    onizle.paste(st, (160 - st.size[0] // 2, 148 + cyd.size[1] + 8))
    if '--onizleme' in sys.argv:
        onizle.save(sys.argv[sys.argv.index('--onizleme') + 1])
    print('yazildi: %s  (logo %dx%d, CYD %dx%d, STUDIO %dx%d, toplam %d KB)'
          % (CIKTI, S, S, cyd.size[0], cyd.size[1], st.size[0], st.size[1],
             os.path.getsize(CIKTI) // 1024))


if __name__ == '__main__':
    main()

"""Tarayicidan kurulum (cyd.nuvaka.com/install) icin kart paketleri.

Her kart icin tek bir JSON yazar: firmware adresi, boyutu, sha256'si ve
firmware'den sonra dosya sistemine yazilacak dosyalar (metin olarak).
Sitedeki sihirbaz bunu indirir, firmware'i esptool-js ile yazar, dosyalari
ham REPL'den gonderir. Dosyalar tek pakette: karttaki index.html sitede ayri
bir sayfa gibi acilmasin.

    python tools/kurulum_paketi.py [site_kok]
        site_kok varsayilan: ../nuvaka/cyd-site/site
"""
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEV = os.path.join(ROOT, 'device')
SITE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    ROOT, '..', 'nuvaka', 'cyd-site', 'site')

# kart: (firmware dosyasi, yazma adresi, cip, kart klasoru)
KARTLAR = {
    'cyd': ('micropython-esp32-cydstudio.bin', 0x1000, 'ESP32', 'cyd'),
    'oled': ('micropython-esp32-oled.bin', 0x1000, 'ESP32', 'oled'),
    'nodemcu': ('micropython-esp8266-frozen.bin', 0x0, 'ESP8266', 'nodemcu'),
}
# dosya sisteminde kalanlar (cekirdek firmware'in icinde, dondurulmus)
AYNEN = ['boot.py', 'main.py', 'index.html', 'docs.md', 'docs_en.md', 'usbkopru.py']
# Ana kod firmware'de gomulu (cyd_main): main.py derlenip RAM'e alinmaz (~14 KB,
# olculdu 20 Ara 2026). Kurtarma ayni: main.py'yi silmek/adini degistirmek yeter.
TEK_SATIR_MAIN = 'import cyd_main  # asil kod firmware icinde (cyd_main)\n'
# ESP32 kartlarinda boot.py ve usbkopru.py de gomulu (20 Ara 2026): kartta tek
# satirlik boot.py kalir, eski usbkopru.py silinir (dosya gomulu olani golgeler).
TEK_SATIR_BOOT = 'import cyd_boot  # asil kod firmware icinde (cyd_boot)\n'


def oku(yol):
    with open(yol, encoding='utf-8') as f:
        return f.read()


def surum():
    try:
        return subprocess.run(['git', '-C', ROOT, 'log', '-1', '--format=%cs-%h'],
                              capture_output=True, text=True).stdout.strip()
    except Exception:
        return ''


def paket(kart):
    fw, adres, cip, klasor = KARTLAR[kart]
    bd = os.path.join(ROOT, 'boards', klasor)
    with open(os.path.join(ROOT, 'firmware', fw), 'rb') as f:
        veri = f.read()
    dosyalar = {}
    for ad in AYNEN:
        yol = os.path.join(bd, ad)              # kart kendi surumunu verirse o
        if not os.path.exists(yol):
            yol = os.path.join(DEV, ad)
        dosyalar[ad] = oku(yol)
    dosyalar['main.py'] = TEK_SATIR_MAIN
    sil = []
    if kart != 'nodemcu':
        dosyalar['boot.py'] = TEK_SATIR_BOOT
        dosyalar.pop('usbkopru.py', None)
        sil.append('usbkopru.py')
    ornek = {}
    sd = os.path.join(DEV, 'samples')
    for ad in sorted(os.listdir(sd)):
        if ad.endswith('.py'):
            ornek['projects/' + ad] = oku(os.path.join(sd, ad))
    m = re.search(rb'MicroPython v[0-9.]+[-\w]* on (\d{4}-\d{2}-\d{2})', veri)
    return {
        'kart': kart, 'cip': cip, 'surum': surum(), 'fw_tarih': m.group(1).decode() if m else '',
        'firmware': {'url': '/assets/' + fw, 'adres': adres, 'boyut': len(veri),
                     'sha256': hashlib.sha256(veri).hexdigest()},
        'ayar': json.loads(oku(os.path.join(bd, 'config.example.json'))),
        'dosyalar': dosyalar, 'ornekler': ornek, 'sil': sil,
    }


def main():
    hedef = os.path.join(SITE, 'assets', 'kurulum')
    os.makedirs(hedef, exist_ok=True)
    ozet = {}
    for kart in KARTLAR:
        p = paket(kart)
        # sitedeki firmware dosyasi paketteki ile ayni olmali
        site_fw = os.path.join(SITE, 'assets', KARTLAR[kart][0])
        with open(site_fw, 'rb') as f:
            if hashlib.sha256(f.read()).hexdigest() != p['firmware']['sha256']:
                sys.exit('%s: sitedeki firmware depodakinden farkli: %s' % (kart, site_fw))
        yol = os.path.join(hedef, kart + '.json')
        with open(yol, 'w', encoding='utf-8') as f:
            json.dump(p, f, ensure_ascii=False, separators=(',', ':'))
        ozet[kart] = {'fw_tarih': p['fw_tarih'], 'surum': p['surum']}
        print('%-8s %7d B  %d dosya + %d ornek  fw %d B' % (
            kart, os.path.getsize(yol), len(p['dosyalar']), len(p['ornekler']),
            p['firmware']['boyut']))
    # Cihazlarim "yeni firmware var" uyarisi icin kucuk ozet (paketi indirmeden)
    with open(os.path.join(hedef, 'surumler.json'), 'w') as f:
        json.dump(ozet, f, separators=(',', ':'))


if __name__ == '__main__':
    main()

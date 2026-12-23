"""Tarayicidan kurulum (cyd.nuvaka.com/install) icin kart paketleri.

Her kart icin tek bir JSON yazar: firmware adresi, boyutu, sha256'si ve
firmware'den sonra dosya sistemine yazilacak dosyalar (metin olarak).
Sitedeki sihirbaz bunu indirir, firmware'i esptool-js ile yazar, dosyalari
ham REPL'den gonderir. Dosyalar tek pakette: karttaki index.html sitede ayri
bir sayfa gibi acilmasin.

    python tools/kurulum_paketi.py [site_kok] [--kart cyd,oled]
        site_kok varsayilan: ../nuvaka/cyd-site/site
        --kart: yalniz bu kartlarin paketi yenilenir (digerleri sitedeki
        surumunde kalir; ornegin gercek kartta denenmemis bir firmware)
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEV = os.path.join(ROOT, 'device')
_ARG = [a for a in sys.argv[1:] if not a.startswith('--')]
SECILI = None
if '--kart' in sys.argv:
    SECILI = sys.argv[sys.argv.index('--kart') + 1].split(',')
    _ARG.remove(sys.argv[sys.argv.index('--kart') + 1])
SITE = _ARG[0] if _ARG else os.path.join(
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
# usbkopru.py her kartta, boot.py ESP32 kartlarinda gomulu: kartta tek
# satirlik boot.py kalir, eski usbkopru.py silinir (dosya gomulu olani golgeler).
TEK_SATIR_BOOT = 'import cyd_boot  # asil kod firmware icinde (cyd_boot)\n'


def oku(yol):
    with open(yol, encoding='utf-8') as f:
        return f.read()


# Kurulum sayfasinda secilebilen eski surumler: kart basina son ARSIV_SAYI surum.
# Her surum firmware'i VE onunla uyumlu dosyalari (main.py, panel) birlikte tutar:
# eski firmware'e yeni dosya yazmak karti bozar (eskisinde gomulu cyd_main yok).
# Dosyalar ileride HermesStorage'a tasinacak; site yalniz paketteki url'yi izler.
ARSIV_SAYI = 5


def surum(tarih, sha):
    # Git commit'inden degil firmware'in kendisinden: paket commit'ten once
    # uretilince etiket bir adim geride kaliyordu (20 Ara 2026).
    return '%s-%s' % (tarih, sha[:8])


def cfg_surum():
    m = re.search(r'^CFG_SURUM = (\d+)', oku(os.path.join(DEV, 'settings.py')), re.M)
    return int(m.group(1)) if m else 1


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
    dosyalar.pop('usbkopru.py', None)          # hepsinde gomulu (NodeMCU: 23 Ara 2026)
    sil = ['usbkopru.py']
    if kart != 'nodemcu':
        dosyalar['boot.py'] = TEK_SATIR_BOOT
    ornek = {}
    sd = os.path.join(DEV, 'samples')
    for ad in sorted(os.listdir(sd)):
        if ad.endswith('.py'):
            ornek['projects/' + ad] = oku(os.path.join(sd, ad))
    m = re.search(rb'MicroPython v[0-9.]+[-\w]* on (\d{4}-\d{2}-\d{2})', veri)
    tarih = m.group(1).decode() if m else ''
    sha = hashlib.sha256(veri).hexdigest()
    return {
        'kart': kart, 'cip': cip, 'surum': surum(tarih, sha), 'fw_tarih': tarih,
        'cfg_surum': cfg_surum(),
        'firmware': {'url': '/assets/' + fw, 'adres': adres, 'boyut': len(veri),
                     'sha256': sha},
        'ayar': json.loads(oku(os.path.join(bd, 'config.example.json'))),
        'dosyalar': dosyalar, 'ornekler': ornek, 'sil': sil,
    }


def arsivle(kart, p, site_fw):
    """Surumu arsive ekle: firmware assets/fw/<kart>/<surum>.bin, paket
    assets/kurulum/arsiv/<kart>-<surum>.json; liste <kart>-surumler.json (yeni
    once). Listeden dusen surumun dosyalari silinir."""
    import shutil
    kok = os.path.join(SITE, 'assets')
    liste_yol = os.path.join(kok, 'kurulum', kart + '-surumler.json')
    try:
        with open(liste_yol, encoding='utf-8') as f:
            liste = json.load(f)
    except (OSError, ValueError):
        liste = []
    s = p['surum']
    fw_yol = 'fw/%s/%s.bin' % (kart, s)
    os.makedirs(os.path.join(kok, 'fw', kart), exist_ok=True)
    os.makedirs(os.path.join(kok, 'kurulum', 'arsiv'), exist_ok=True)
    if not os.path.exists(os.path.join(kok, fw_yol)):
        shutil.copyfile(site_fw, os.path.join(kok, fw_yol))
    a = dict(p, firmware=dict(p['firmware'], url='/assets/' + fw_yol))
    with open(os.path.join(kok, 'kurulum', 'arsiv', '%s-%s.json' % (kart, s)), 'w', encoding='utf-8') as f:
        json.dump(a, f, ensure_ascii=False, separators=(',', ':'))
    liste = [x for x in liste if x['surum'] != s]
    liste.insert(0, {'surum': s, 'fw_tarih': p['fw_tarih'], 'boyut': p['firmware']['boyut']})
    for eski in liste[ARSIV_SAYI:]:
        for yol in ('fw/%s/%s.bin' % (kart, eski['surum']),
                    'kurulum/arsiv/%s-%s.json' % (kart, eski['surum'])):
            try:
                os.remove(os.path.join(kok, yol))
            except OSError:
                pass
    with open(liste_yol, 'w', encoding='utf-8') as f:
        json.dump(liste[:ARSIV_SAYI], f, separators=(',', ':'))


def main():
    hedef = os.path.join(SITE, 'assets', 'kurulum')
    os.makedirs(hedef, exist_ok=True)
    try:
        with open(os.path.join(hedef, 'surumler.json')) as f:
            ozet = json.load(f)
    except (OSError, ValueError):
        ozet = {}
    for kart in KARTLAR:
        if SECILI and kart not in SECILI:
            continue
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
        arsivle(kart, p, site_fw)
        print('%-8s %7d B  %d dosya + %d ornek  fw %d B' % (
            kart, os.path.getsize(yol), len(p['dosyalar']), len(p['ornekler']),
            p['firmware']['boyut']))
    # Cihazlarim "yeni firmware var" uyarisi icin kucuk ozet (paketi indirmeden)
    with open(os.path.join(hedef, 'surumler.json'), 'w') as f:
        json.dump(ozet, f, separators=(',', ':'))


if __name__ == '__main__':
    main()

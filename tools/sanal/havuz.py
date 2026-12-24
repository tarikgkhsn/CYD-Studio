"""Sanal kart kosturucusu: hazir kart havuzu + is dongusu (tr2, cy-runner-tr2).

cyd.nuvaka.com'dan isi kendisi ceker (gelen port yok), hazir bir sanal kartta
calistirir, sonucu geri yollar. Kullanilan kart atilir, yerine yenisi acilir:
her is temiz bir kartta kosar. Acilis ~40 sn (QEMU, ESP32'yi gercekten ~5 kat
yavas taklit ediyor; anlik goruntu mumkun degil), havuz bunu kullaniciya
gostermez.

Ortam degiskenleri (/etc/cyd-runner/env):
  CYD_URL                 site adresleri, virgulle, tercih sirasiyla (sunucular.py)
  CYD_SANAL_KOSTURUCU_ANAHTAR   sunucudakiyle ayni anahtar
  HAVUZ                   hazir bekleyecek kartlar, ornek "cyd:10"
  EN_COK                  ayni anda en cok kart (hazir + calisan), ornek 40
  KLASOR                  altin.bin ve soket klasorunun yeri
"""
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import uuid

import sunucular
from kopru import SanalKart

ANAHTAR = os.environ['CYD_SANAL_KOSTURUCU_ANAHTAR']
HAVUZ = {k: int(n) for k, n in (x.split(':') for x in os.environ.get('HAVUZ', 'cyd:10').split(','))}
EN_COK = int(os.environ.get('EN_COK', '40'))
KLASOR = os.environ.get('KLASOR', os.path.dirname(os.path.abspath(__file__)))
SOKET = os.path.join(KLASOR, 'soket')
IMAJ = os.environ.get('SANAL_IMAJ', 'cyd-qemu-kucuk:2')
GORUNTU = {'cyd': 'altin.bin'}          # kart turu -> altin flash goruntusu
YAS_EN = 6 * 3600                        # bos bekleyen kart bundan eskiyse yenisiyle degisir
LOG_EN = 2000                            # sonuca giden en cok log satiri

kilit = threading.Lock()
hazir = {k: [] for k in HAVUZ}           # tur -> [Kart]
aciliyor = {k: 0 for k in HAVUZ}
calisan = [0]


def gunluk(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


class Kart:
    def __init__(self, tur):
        self.tur, self.ad = tur, 'sk-' + uuid.uuid4().hex[:10]
        self.dizin = os.path.join(SOKET, self.ad)            # karta ozel: kart otekilerin soketini gormez
        self.soket = os.path.join(self.dizin, 'k.sock')
        self.kopru = None
        self.olusma = time.time()

    def ac(self):
        os.makedirs(self.dizin, exist_ok=True)
        subprocess.run(['docker', 'rm', '-f', self.ad], capture_output=True)
        subprocess.run([
            'docker', 'run', '-d', '--name', self.ad, '--user', '%d:%d' % (os.getuid(), os.getgid()),
            '--network', 'none', '--cpus=1', '--memory=384m', '--cpu-shares=256',   # canli kartlar once
            '--pids-limit=64', '--read-only', '--tmpfs', '/var/tmp:size=16m', '--cap-drop=ALL',
            '--security-opt', 'no-new-privileges', '--label', 'cyd-sanal=1',
            '-v', '%s:/w/flash.bin:ro' % os.path.join(KLASOR, GORUNTU[self.tur]), '-v', '%s:/s' % self.dizin,
            IMAJ, 'qemu-system-xtensa', '-nographic', '-machine', 'esp32', '-snapshot',
            # Kod onbellegi 64 MB (sinirsiz buyuyup 384 MB'i asiyordu). -icount kalkti (23 Ara 2026): CPU kisitliyken
            # gelen sahte bekci resetleri yamali QEMU'da yok (cyd-qemu-esp.patch), saat gercek akiyor.
            '-accel', 'tcg,tb-size=64',
            '-drive', 'file=/w/flash.bin,if=mtd,format=raw', '-nic', 'none',
            '-serial', 'unix:/s/k.sock,server,wait=off', '-monitor', 'none'],
            check=True, capture_output=True)
        for _ in range(100):
            if os.path.exists(self.soket):
                break
            time.sleep(0.1)
        self.kopru = SanalKart(soket=self.soket)
        # Erken bayt gondermeden bekle (acilista UART'a gelen bayt MicroPython'u cokertiyordu)
        if not self.kopru.bekle('=== hazir ===', 120):
            raise RuntimeError('kart hazir olmadi: ' + ' | '.join(self.kopru.konsol[-5:]))
        time.sleep(1)

    def kapat(self):
        subprocess.run(['docker', 'rm', '-f', self.ad], capture_output=True)
        shutil.rmtree(self.dizin, ignore_errors=True)


def havuzu_doldur():
    """Her turden istenen sayida hazir kart olsun (toplam EN_COK'u asmadan)."""
    while True:
        # Uzun bekleyen kart ara sira ilk istege cevap vermiyor (24 Ara 2026: ~20 saat beklemis kart): turunun en eskisini
        # tazele. Teker teker ve yalniz hazir havuz doluyken, ki o an gelen is beklemesin.
        eski = None
        with kilit:
            for tur, l in hazir.items():
                if l and not aciliyor[tur] and time.time() - l[0].olusma > YAS_EN and not eski: eski = l.pop(0)
        if eski: gunluk('eski bos kart yenileniyor', eski.ad); eski.kapat()
        for tur, hedef in HAVUZ.items():
            with kilit:
                toplam = sum(len(v) for v in hazir.values()) + sum(aciliyor.values()) + calisan[0]
                eksik = hedef - len(hazir[tur]) - aciliyor[tur]
                if eksik <= 0 or toplam >= EN_COK:
                    continue
                aciliyor[tur] += 1
            threading.Thread(target=_kart_ac, args=(tur,), daemon=True).start()
        time.sleep(1)


def _kart_ac(tur):
    k = Kart(tur)
    t = time.time()
    try:
        k.ac()
        with kilit:
            hazir[tur].append(k)
        gunluk('hazir', tur, k.ad, '%.0f sn' % (time.time() - t))
    except Exception as e:
        gunluk('acilamadi', tur, k.ad, e)
        k.kapat()
        time.sleep(5)
    finally:
        with kilit:
            aciliyor[tur] -= 1


def istek(yontem, yol, govde=None, sn=40):
    d, b = sunucular.istek(yontem, yol, None if govde is None else json.dumps(govde).encode(),
                           {'Authorization': 'Bearer ' + ANAHTAR, 'Content-Type': 'application/json',
                            'User-Agent': 'cyd-sanal-kosturucu/1'}, sn)
    return d, (json.loads(b) if b else None)


def ilke_donus():
    while True:
        if sunucular.ilk_mi(): time.sleep(10); continue
        if sunucular.ilki_bekle(): gunluk('ilk site dondu'); sunucular.ilke_don()


def is_calistir(k, j):
    """Projeyi yukle, calistir, sure boyunca izle, durdur; sonucu topla."""
    kp, ana, t0 = k.kopru, j['ana'], time.time()
    sonuc = {'kart': k.tur, 'notlar': ['Sanal kart (QEMU): ağ yok, SD yok; ekran çizim komutu olarak kaydedilir. '
                                       'Emülasyon gerçek karttan yavaştır: zamanlama ölçümleri gerçek kartla aynı çıkmaz.']}
    try:
        try:
            _, st = kp.json('GET', '/api/status', sn=15)
        except Exception:
            sonuc['susan_kart'] = True; raise         # proje daha yuklenmedi: is baska kartta denenebilir
        sonuc['ram_bos_baslangic'] = st['sys']['ram_free']
        for ad, kod in j['dosyalar'].items():
            d, r = kp.json('POST', '/api/save', 'name=' + ad, kod.encode())
            if d != 200:
                raise RuntimeError('%s yazılamadı: %s' % (ad, r))
        d, r = kp.json('POST', '/api/run', 'name=' + ana)
        if d != 200 or not r.get('ok'):
            raise RuntimeError('başlatılamadı: %s' % r)
        # Sure boyunca karti sorgulama: emulasyon zaten yavas, her istek projeden pay aliyor
        time.sleep(j['sure'])
        kod = ('import cyd,json,gc\ngc.collect()\nd=cyd.sanal_durum();d["ram_bos"]=gc.mem_free()\n'
               'raise Exception(json.dumps(d))')
        _, r = kp.json('POST', '/api/eval', '', kod, sn=40)
        try:
            sonuc['donanim'] = json.loads(r.get('error') or 'null')
        except ValueError:
            sonuc['donanim_hata'] = r.get('error')
        kp.json('POST', '/api/stop', 'name=' + ana, sn=15)
        # Durdur'a 3 sn icinde uymasi beklenir; bitis isareti gelince beklemeden devam
        log = {}
        for _ in range(8):
            time.sleep(0.6)
            try:
                _, log = kp.json('GET', '/api/log', 'since=0', sn=15)
            except Exception:
                # Uyku vermeyen dongu: bekci karti resetledi (gercek kartta da boyle olur)
                if any('yanit vermiyor' in x for x in kp.konsol[-60:]):
                    sonuc['notlar'].append("Proje Durdur'a uymadı: kart kendini yeniden başlattı. Döngüde cyd.sleep() ya da time.sleep() olmalı.")
                    break
                raise
            if any(x[1] == ana and x[2].startswith('<<<') for x in log.get('lines', log.get('log', []))[-12:]):
                break
        satirlar = [x for x in log.get('lines', log.get('log', [])) if x[1] not in ('sistem', 'konsol')]
        sonuc['log'] = satirlar[-LOG_EN:]
        kendi = [x[2] for x in satirlar if x[1] == ana]
        # Bitis: jobs.py'nin isaretleri. 'bitti' = proje kendisi bitti (Durdur'dan once);
        # 'hata' = !!! HATA; 'yoksaydi' = Durdur'a 3 sn icinde uymadi; isaret yok = kart takildi
        if any('!!! HATA' in s for s in kendi):
            sonuc['bitis'] = 'hata'
            i = max(n for n, s in enumerate(kendi) if '!!! HATA' in s)
            sonuc['hata_satiri'] = next((s for s in reversed(kendi[i:]) if s.strip()), None)
        elif any('yoksaydi' in s for s in kendi) or any('durdurma istegi' in s for s in kendi) \
                and not any(s.startswith('<<<') for s in kendi):
            # Durdur gitti ama proje donmedi: normal modda sleep'siz dongu iptali bile almaz;
            # gercek kartta bekci 5 sn sonra karti resetler
            sonuc['bitis'] = 'durdura_uymadi'
        elif any(s.startswith('<<< durduruldu') for s in kendi):
            sonuc['bitis'] = 'durduruldu'
        elif any(s.startswith('<<< bitti') for s in kendi):
            sonuc['bitis'] = 'kendisi_bitti'
        else:
            sonuc['bitis'] = 'yanit_yok'
        sonuc['ram_bos_en_az'] = (sonuc.get('donanim') or {}).get('ram_bos')
    except Exception as e:
        sonuc['hata'] = str(e)[:500]
    sonuc['konsol_son'] = [s for s in kp.konsol[-40:] if 'Guru Meditation' in s or 'panic' in s or 'Backtrace' in s][:10]
    sonuc['gercek_sure_sn'] = round(time.time() - t0, 1)
    return sonuc


def _is(k, j):
    try:
        sonuc = is_calistir(k, j)
        if sonuc.pop('susan_kart', None):
            gunluk('kart sustu, is yeni karta geciyor', j['id'], k.ad); k.kapat()
            son = time.time() + 45; yeni = None
            while not yeni and time.time() < son:
                with kilit:
                    l = hazir.get(k.tur); yeni = l.pop() if l else None      # en taze kart
                if not yeni: time.sleep(0.5)
            if yeni:
                k = yeni; sonuc = is_calistir(k, j); sonuc.pop('susan_kart', None)
    except Exception as e:
        sonuc = {'hata': 'koşturucu: %s' % e}
    finally:
        k.kapat()
        with kilit:
            calisan[0] -= 1
    # Is veritabaninda bekliyor: site devredilirken (~10-20 sn) cevap gelmezse sonucu atma, yeniden yolla.
    son = time.time() + 75
    while True:
        try:
            istek('POST', '/api/sanal/kosturucu/is/' + j['id'], sonuc, sn=30); break
        except Exception as e:
            kalici = isinstance(e, urllib.error.HTTPError) and e.code < 500      # is artik yok ya da reddedildi
            gunluk('sonuç gönderilemedi', j['id'], e)
            if kalici or time.time() > son: break
            time.sleep(4)
    gunluk('bitti', j['id'], k.tur, sonuc.get('gercek_sure_sn'), sonuc.get('hata') or sonuc.get('bitis'))


def is_dongusu():
    while True:
        with kilit:
            turler = [t for t, v in hazir.items() if v]
        if not turler:
            time.sleep(1)
            continue
        try:
            d, j = istek('GET', '/api/sanal/kosturucu/is?kart=' + ','.join(turler))
        except urllib.error.HTTPError as e:
            gunluk('sunucu', e.code); time.sleep(10); continue
        except Exception as e:
            gunluk('baglanti', e); time.sleep(10); continue
        if d != 200 or not j:
            continue
        with kilit:
            liste = hazir.get(j['kart']) or []
            k = liste.pop(0) if liste else None
            if k:
                calisan[0] += 1
        if not k:                          # yaris: kart baskasina gitti; isi hata olarak bildir
            istek('POST', '/api/sanal/kosturucu/is/' + j['id'], {'hata': 'hazır kart kalmadı, tekrar dene'})
            continue
        threading.Thread(target=_is, args=(k, j), daemon=True).start()


def temizle():
    """Onceki calismadan kalan kartlari kaldir."""
    r = subprocess.run(['docker', 'ps', '-aq', '--filter', 'label=cyd-sanal=1'], capture_output=True, text=True)
    ids = r.stdout.split()
    if ids:
        subprocess.run(['docker', 'rm', '-f'] + ids, capture_output=True)
    shutil.rmtree(SOKET, ignore_errors=True)


if __name__ == '__main__':
    temizle()
    gunluk('koşturucu başladı: havuz', HAVUZ, 'en çok', EN_COK, '->', ' '.join(sunucular.ADRESLER))
    threading.Thread(target=havuzu_doldur, daemon=True).start()
    threading.Thread(target=ilke_donus, daemon=True).start()
    is_dongusu()

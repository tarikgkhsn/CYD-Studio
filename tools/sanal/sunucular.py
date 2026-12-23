"""Kosturucularin (havuz.py, canli/kosturucu.py) konustugu site adresleri.

CYD_URL virgulle birden cok adres alir, sirasi tercih sirasidir:
  CYD_URL=https://tr.cyd.nuvaka.com,https://pl.cyd.nuvaka.com,https://ca.cyd.nuvaka.com
Siteler istegi sanal kartlarin o anki sahibine kendileri aktarir; hangisine baglanildigi sonucu degistirmez.
Tek adres verilirse eskisi gibi davranir.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request

ADRESLER = [a.strip().rstrip('/') for a in os.environ.get('CYD_URL', 'https://cyd.nuvaka.com').split(',') if a.strip()]
_kilit = threading.Lock()
_su_an = 0


def simdiki():
    return ADRESLER[_su_an]


def sonraki(kotu):
    """'kotu' adres cevap vermedi: siradakine gec. Bu arada baskasi gectiyse dokunma."""
    global _su_an
    with _kilit:
        if len(ADRESLER) > 1 and ADRESLER[_su_an] == kotu:
            _su_an = (_su_an + 1) % len(ADRESLER)
            print(time.strftime('%H:%M:%S'), 'site degisti:', kotu, '->', ADRESLER[_su_an], flush=True)
        return ADRESLER[_su_an]


def ilk_mi():
    return _su_an == 0


def ilke_don():
    global _su_an
    with _kilit:
        _su_an = 0


def saglam(adres, sn=4):
    try:
        with urllib.request.urlopen(urllib.request.Request(adres + '/api/ping', headers={'User-Agent': 'cyd-kosturucu/1'}), timeout=sn) as c:
            return c.status == 200 and 'site' in json.loads(c.read())
    except Exception:
        return False


def ilki_bekle(aralik=20, kez=3):
    """Arka planda: yedekteyken tercih edilen site ust uste 'kez' kere saglamsa True doner."""
    n = 0
    while n < kez:
        time.sleep(aralik)
        n = n + 1 if saglam(ADRESLER[0]) else 0
    return True


def istek(yontem, yol, govde, basliklar, sn):
    """Istegi simdiki siteye yollar; site cevap vermezse otekileri de dener. -> (durum, govde)"""
    son = None
    for _ in ADRESLER:
        a = simdiki()
        try:
            r = urllib.request.Request(a + yol, data=govde, method=yontem, headers=basliklar)
            with urllib.request.urlopen(r, timeout=sn) as c:
                return c.status, c.read()
        except urllib.error.HTTPError as e:
            if e.code not in (502, 503, 504):
                raise                       # site ayakta, cevabi bu
            son = e
        except Exception as e:
            son = e
        # Uzun bekleyen istek zaman asimina ugramis olabilir: site ayaktaysa suclama.
        if saglam(a):
            break
        sonraki(a)
    raise son

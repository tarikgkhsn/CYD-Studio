# atolye.py - CYD ekran kabugu icin cyd.nuvaka.com Atolye istemcisi (yalniz CYD).
#
# Kabugun Atolye uygulamasi bunu yalniz o ekran acilinca yukler (gomulu;
# kod flash'ta, RAM yemez). HTTPS istegi sertifika DOGRULAMALI: asagidaki
# kok sertifikalar (Google Trust Services R1/R4, Let's Encrypt ISRG X1/X2)
# firmware'de. Site Cloudflare arkasinda; kok degisirse buraya eklenir.
# Olculdu (15 Ara 2026): el sikisma ~1,6 sn, istek sirasinda ~8 KB dahili
# DRAM, sonra geri birakilir. Saat dogru olmali (netmgr NTP ile ayarlar).
import json
import socket

SUNUCU = 'cyd.nuvaka.com'
API = '/api/atolye'
from kokler import KOKLER  # noqa: E402  (ortak kok sertifikalar)


class AtolyeHatasi(OSError):
    pass


def _baglan():
    """Asamayi hatanin icine yazar: 'tls: [Errno 116]' gibi; hangi adimda
    takildigi kayittan okunur."""
    import tls
    asama = 'dns'
    s = None
    try:
        ai = socket.getaddrinfo(SUNUCU, 443)[0][-1]
        asama = 'baglan'
        s = socket.socket()
        s.settimeout(15)
        s.connect(ai)
        asama = 'tls'
        ctx = tls.SSLContext(tls.PROTOCOL_TLS_CLIENT)
        ctx.verify_mode = tls.CERT_REQUIRED
        ctx.load_verify_locations(KOKLER.encode())
        return ctx.wrap_socket(s, server_hostname=SUNUCU)
    except Exception as e:
        if s is not None:
            s.close()
        raise AtolyeHatasi('%s: %s' % (asama, e))


def _kodla(s):
    """URL icin yuzde kodlama (utf-8)."""
    guvenli = b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.~'
    out = []
    for b in str(s).encode():
        out.append(chr(b) if b in guvenli else '%%%02X' % b)
    return ''.join(out)


def _istek(yol):
    """GET; (durum, soket, artik) - govde soketten okunmaya hazir. Gecici ag
    hatasinda (zaman asimi vb.) bir kez daha dener."""
    try:
        return _istek1(yol)
    except OSError:
        import gc
        gc.collect()
        return _istek1(yol)


def _istek1(yol):
    ss = _baglan()
    ss.write(('GET %s HTTP/1.0\r\nHost: %s\r\nUser-Agent: cyd-studio\r\n'
              'Accept: */*\r\n\r\n' % (yol, SUNUCU)).encode())
    bas = b''
    try:
        while b'\r\n\r\n' not in bas:
            p = ss.read(256)
            if not p:
                break
            bas += p
            if len(bas) > 8192:
                raise OSError('baslik cok uzun')
    except Exception as e:
        ss.close()
        raise AtolyeHatasi('oku: %s' % e)
    bas, _, artik = bas.partition(b'\r\n\r\n')
    try:
        durum = int(bas.split(b' ', 2)[1])
    except Exception:
        durum = 0
    return durum, ss, artik


def getir_json(yol, en_fazla=16000):
    durum, ss, veri = _istek(yol)
    try:
        while len(veri) < en_fazla:
            p = ss.read(512)
            if not p:
                break
            veri += p
    finally:
        ss.close()
    if durum != 200:
        raise OSError('Atolye %d dondu' % durum)
    if len(veri) >= en_fazla:
        raise OSError('cevap cok buyuk')
    return json.loads(veri)


def ara(q='', kart='cyd', sirala='new', sayfa=1, adet=4, kat=''):
    yol = '%s/search?limit=%d&page=%d&sort=%s' % (API, adet, sayfa, sirala)
    if kart:
        yol += '&board=' + _kodla(kart)
    if kat:
        yol += '&cat=' + _kodla(kat)
    if q:
        yol += '&q=' + _kodla(q)
    return getir_json(yol)


def proje(slug):
    return getir_json('%s/projects/%s' % (API, _kodla(slug)))


def indir(slug, fid, hedef, en_fazla=262144):
    """Dosyayi parca parca hedefe yazar (RAM'e toptan almaz). Yazilan bayt."""
    durum, ss, ilk = _istek('%s/projects/%s/files/%s' % (API, _kodla(slug), _kodla(fid)))
    n = 0
    try:
        if durum != 200:
            raise OSError('Atolye %d dondu' % durum)
        gecici = hedef + '.indiriliyor'
        with open(gecici, 'wb') as f:
            if ilk:
                f.write(ilk)
                n += len(ilk)
            while True:
                p = ss.read(1024)
                if not p:
                    break
                n += len(p)
                if n > en_fazla:
                    raise OSError('dosya cok buyuk')
                f.write(p)
    finally:
        ss.close()
    import os
    try:
        os.remove(hedef)
    except OSError:
        pass
    os.rename(gecici, hedef)
    return n

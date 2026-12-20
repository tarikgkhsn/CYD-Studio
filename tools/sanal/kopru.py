"""Sanal karta seri porttan (QEMU'nun TCP'ye bagli UART'i) panel API'si.

Kartin USB koprusu (device/usbkopru.py) web panelinin butun API'sini seri
cerceveyle tasir; ag kapali sanal kartta (QEMU -nic none) kosturucu kartla
yalniz boyle konusur. Cerceve tools/usb_panel.py ile ayni:
  -> ~CYD~<id>~<b64 json {"m","p","q","b"|"f":1}>      istek
  -> ~CYDB~<id>~<b64 parca>   (buyuk govde, parca basina ~CYDA~ onayi)
  <- ~CYDP~<id>~<b64 dilim> ... ~CYDR~<id>~<b64 kalan>  cevap
Cerceve olmayan satirlar kartin konsol ciktisidir (konsol listesinde).
"""
import base64
import json
import socket
import time

GOVDE_ESIK = 64      # ustu parcali gider (kartin seri RX tamponu ~256 B)
PARCA = 128


class KartHatasi(Exception):
    pass


class SanalKart:
    def __init__(self, host='127.0.0.1', port=5555, baglan_sn=10, soket=None):
        """soket: Unix soket yolu (is konteyneri --network none: UART orada)."""
        son = time.time() + baglan_sn
        while True:
            try:
                if soket:
                    self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    self.s.settimeout(1)
                    self.s.connect(soket)
                else:
                    self.s = socket.create_connection((host, port), timeout=1)
                break
            except OSError:
                if time.time() > son:
                    raise
                time.sleep(0.2)
        self.s.settimeout(0.2)
        self._tampon = b''
        self._sayac = 0
        self.konsol = []           # kartin cerceve disi ciktisi (satir satir)

    # ------------------------------------------------------------ dusuk seviye
    def _satir(self, son):
        while b'\n' not in self._tampon:
            if time.time() > son:
                return None
            try:
                d = self.s.recv(4096)
            except socket.timeout:
                continue
            if not d:
                raise KartHatasi('baglanti kapandi')
            self._tampon += d
        s, self._tampon = self._tampon.split(b'\n', 1)
        return s.rstrip(b'\r')

    def yaz(self, b):
        self.s.sendall(b)

    def bekle(self, desen, sn):
        """Konsolda desen gorunene kadar oku (acilis icin)."""
        son = time.time() + sn
        while True:
            # istem (">>> ") satir sonu olmadan gelir: yarim satira da bak
            if desen.encode() in self._tampon:
                return True
            s = self._satir(min(son, time.time() + 0.5))
            if s is None:
                if time.time() >= son:
                    return False
                continue
            t = s.decode('utf-8', 'replace')
            self.konsol.append(t)
            if desen in t:
                return True

    def repl(self, *satirlar, sn=10):
        """Normal REPL'e satir yaz (acilistan once dosya hazirlamak icin). Her
        satirda once yankiyi, sonra YENI istemi bekler: tamponda kalan eski
        istem komutu bitmis sanmaya yol aciyordu, satirlar ust uste biniyordu."""
        for x in satirlar:
            self._tampon = b''
            self.yaz(x.encode() + b'\r\n')
            son = time.time() + sn
            while True:                         # yanki satiri
                s = self._satir(son)
                if s is None:
                    raise KartHatasi('REPL yankisi gelmedi: ' + x[:40])
                self.konsol.append(s.decode('utf-8', 'replace'))
                if x[:30].encode() in s:
                    break
            if not self.bekle('>>> ', sn):
                raise KartHatasi('REPL istemi gelmedi: ' + x[:40])

    # ------------------------------------------------------------ panel API
    def istek(self, yontem, yol, sorgu='', govde=b'', sn=25):
        """(durum, govde) doner. Panel API'si: /api/save, /api/run, /api/log ..."""
        self._sayac += 1
        kimlik = str(self._sayac).encode()
        if isinstance(govde, str):
            govde = govde.encode()
        istek = {'m': yontem, 'p': yol, 'q': sorgu}
        if len(govde) > GOVDE_ESIK:
            istek['f'] = 1
            for i in range(0, len(govde), PARCA):
                self.yaz(b'~CYDB~' + kimlik + b'~' + base64.b64encode(govde[i:i + PARCA]) + b'\n')
                son = time.time() + 5
                while True:
                    s = self._satir(son)
                    if s is None:
                        raise KartHatasi('parca onaylanmadi')
                    if s.startswith(b'~CYDA~' + kimlik + b'~'):
                        if b'HATA' in s:
                            raise KartHatasi(s.decode('utf-8', 'replace'))
                        break
                    self.konsol.append(s.decode('utf-8', 'replace'))
        else:
            istek['b'] = base64.b64encode(govde).decode()
        self.yaz(b'~CYD~' + kimlik + b'~' + base64.b64encode(json.dumps(istek).encode()) + b'\n')
        dilimler = []
        son = time.time() + sn
        while True:
            s = self._satir(son)
            if s is None:
                raise KartHatasi('kart cevap vermedi (%s %s)' % (yontem, yol))
            if s.startswith(b'~CYDP~' + kimlik + b'~'):
                dilimler.append(base64.b64decode(s.split(b'~', 3)[3]))
            elif s.startswith(b'~CYDR~' + kimlik + b'~'):
                ham = b''.join(dilimler) + base64.b64decode(s.split(b'~', 3)[3])
                bas, _, govde = ham.partition(b'\r\n\r\n')
                durum = int(bas.split(b' ', 2)[1]) if bas.startswith(b'HTTP/') else 0
                return durum, govde
            else:
                self.konsol.append(s.decode('utf-8', 'replace'))

    def json(self, yontem, yol, sorgu='', govde=b'', sn=25):
        durum, g = self.istek(yontem, yol, sorgu, govde, sn)
        try:
            return durum, json.loads(g or b'null')
        except ValueError:
            return durum, {'ham': g.decode('utf-8', 'replace')}

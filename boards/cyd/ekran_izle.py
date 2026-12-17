# Uzaktan ekran izleme (sitede "Ekrani goruntule"). Bulut acar, sure dolunca
# ya da site kapatinca birakir; modul de bellekten atilir (kapali ozellik
# RAM tutmaz).
#
# Iki kip:
#   komut  - ekran surucusu (ili9341 .kayit) her cizim cagrisini kisa bir
#            kayit olarak biriktirir; site ayni cizimi kendi tuvalinde
#            tekrarlar. Masaustu degisiminde birkac yuz bayt gider. Ilk kare
#            kabuga yeniden cizdirilir; ekrani bir proje tutuyorsa ya da
#            kayit tasarsa o an piksel okunur (ekran_oku).
#   piksel - cizim kayitlarindan yalniz degisen bolgeler hesaplanir ve o
#            bolgeler ekranin belleginden okunur. Kendi cizen projelerde
#            (surucuyu atlayan, cok hizli cizen) dogru goruntu bunda.
#
# 'o/ekran' mesaji: {'w','h','k': [kayitlar], 'u': uyku}. Kayitlar:
#   ['f',x,y,w,h,renk] ['p',x,y,renk] ['l',x0,y0,x1,y1,renk]
#   ['t',x,y,renk,zemin,olcek,yazi] ['y',x,y,w,h,renk,zemin,kose_hex]
#   ['i',x,y,renk,zemin,olcek,ikon_hex] ['r',w,h]
#   ['g',x,y,w,h,y0,rle_b64]  piksel: bolgenin y0 satirindan itibaren
#                             (RLE bicimi ekran_oku'da)

import binascii
import time
import cyd

TASMA = 500          # bir turda bu kadar kayit birikirse tam kare
PARCA = 80           # mesaj basina kayit
BUTCE = 3000         # tur basina piksel (RLE bayt)


class Izle:
    def __init__(self, mgr, kip='komut'):
        self.mgr = mgr
        self.kip = 'piksel' if kip == 'piksel' else 'komut'
        self.d = cyd._display
        self.kuyruk = []            # okunacak piksel bolgeleri [x,y,w,h,y0]
        self.tam = True             # ilk kare
        self.son_tam = 0
        if self.d is not None:
            self.d.kayit = []

    def kip_degis(self, kip):
        kip = 'piksel' if kip == 'piksel' else 'komut'
        if kip != self.kip:
            self.kip = kip
            self.tam = True

    def dur(self):
        if self.d is not None:
            self.d.kayit = None
        self.kuyruk = []

    def dokun(self, x, y):
        t = cyd._touch
        if t is None and getattr(self.mgr, 'kabuk', None) is not None:
            t = cyd.touch()
        if t is None or not hasattr(t, 'uzak_dokun'):
            raise ValueError('dokunmatik yok')
        k = getattr(self.mgr, 'kabuk', None)
        if k is not None and k.uyku:
            # Sitede bakan ekrani zaten goruyor: uyuyan ekranda ilk dokunus
            # yalniz uyandirirdi; uzaktan dokunma hem uyandirir hem basar.
            k.uyandir()
        t.uzak_dokun(x, y)

    # ------------------------------------------------------------- tur
    def _kabuk(self):
        """Ekrani kabuk mu tutuyor (proje degil)? O zaman kabuk nesnesi."""
        k = getattr(self.mgr, 'kabuk', None)
        if k is None or k.gizli or cyd.ekran_projesi():
            return None
        return k

    def tik(self, yayinla):
        d = self.d
        if d is None:
            d = self.d = cyd._display
            if d is None:
                yayinla('ekran', {'yok': 1})
                return
            d.kayit = []
        simdi = time.ticks_ms()
        k = d.kayit
        if self.tam or len(k) > TASMA:
            if not self.tam and time.ticks_diff(simdi, self.son_tam) < 2000:
                d.kayit = []         # cok hizli ciziliyor: biraz bekle
                return
            self.tam = False
            self.son_tam = simdi
            d.kayit = []
            self.kuyruk = []
            kb = self._kabuk() if self.kip == 'komut' else None
            yayinla('ekran', {'w': d.width, 'h': d.height, 'k': [['r', d.width, d.height]]})
            if kb is not None:
                kb.ciz()             # tam kare = kabugun kendi cizimi
            else:
                self.kuyruk.append([0, 0, d.width, d.height, 0])
            k = d.kayit
        if k:
            d.kayit = []
            if self.kip == 'komut':
                self._komutlar(k, yayinla)
            else:
                self._kirli(k)
        if self.kuyruk:
            self._piksel(yayinla)

    def _komutlar(self, k, yayinla):
        d = self.d
        hexle = binascii.hexlify
        for i in range(0, len(k), PARCA):
            out = []
            for r in k[i:i + PARCA]:
                t = r[0]
                if t == 'f' or t == 'p' or t == 'l' or t == 'r':
                    out.append(r)
                elif t == 't':
                    out.append(('t', r[2], r[3], r[4], r[5], r[6], r[1]))
                elif t == 'y':
                    out.append(('y',) + r[1:7] + (hexle(r[7]).decode(),))
                elif t == 'i':
                    out.append(('i', r[2], r[3], r[4], r[5], r[6],
                                hexle(r[1]).decode()))
                elif t == 'b':              # resim: bolgeyi pikselle oku
                    self.kuyruk.append([r[1], r[2], r[3], r[4], r[2]])
            if out:
                yayinla('ekran', {'w': d.width, 'h': d.height, 'k': out,
                                  'u': _uyku(self.mgr)})

    def _kirli(self, k):
        """Kayitlardan degisen dikdortgenler; cok parcaliysa tek kutu."""
        d = self.d
        W, H = d.width, d.height
        bolge = []
        for r in k:
            t = r[0]
            if t == 'f' or t == 'y' or t == 'b':
                x, y, w, h = r[1], r[2], r[3], r[4]
            elif t == 'p':
                x, y, w, h = r[1], r[2], 1, 1
            elif t == 'l':
                x, y = min(r[1], r[3]), min(r[2], r[4])
                w, h = abs(r[3] - r[1]) + 1, abs(r[4] - r[2]) + 1
            elif t == 't':
                x, y, w, h = r[2], r[3], len(r[1]) * 8 * r[6], 8 * r[6]
            elif t == 'i':
                x, y, w, h = r[2], r[3], 16 * r[6], 16 * r[6]
            else:                            # 'r': yon degisti
                self.tam = True
                return
            if x < 0:
                w += x
                x = 0
            if y < 0:
                h += y
                y = 0
            w = min(w, W - x)
            h = min(h, H - y)
            if w <= 0 or h <= 0:
                continue
            for b in bolge:                   # ortusen/bitisik kutulari birlestir
                if x <= b[0] + b[2] and b[0] <= x + w and \
                        y <= b[1] + b[3] and b[1] <= y + h:
                    x2 = max(b[0] + b[2], x + w)
                    y2 = max(b[1] + b[3], y + h)
                    b[0] = min(b[0], x)
                    b[1] = min(b[1], y)
                    b[2] = x2 - b[0]
                    b[3] = y2 - b[1]
                    break
            else:
                bolge.append([x, y, w, h])
        if len(bolge) > 8:
            x = min(b[0] for b in bolge)
            y = min(b[1] for b in bolge)
            x2 = max(b[0] + b[2] for b in bolge)
            y2 = max(b[1] + b[3] for b in bolge)
            bolge = [[x, y, x2 - x, y2 - y]]
        for b in bolge:
            self.kuyruk.append([b[0], b[1], b[2], b[3], b[1]])

    def _piksel(self, yayinla):
        import ekran_oku
        d = self.d
        butce = BUTCE
        while self.kuyruk and butce > 200:
            b = self.kuyruk[0]
            y0 = b[4]
            yy, v = ekran_oku.oku(b[0], b[1], b[2], b[3], y0, butce)
            butce -= len(v)
            if yy >= b[1] + b[3]:
                self.kuyruk.pop(0)
            else:
                b[4] = yy
            if v:
                yayinla('ekran', {'w': d.width, 'h': d.height, 'u': _uyku(self.mgr),
                                  'k': [('g', b[0], b[1], b[2], b[3], y0,
                                         binascii.b2a_base64(v).strip().decode())]})
            v = None


def _uyku(mgr):
    k = getattr(mgr, 'kabuk', None)
    return k.uyku if k is not None else 0

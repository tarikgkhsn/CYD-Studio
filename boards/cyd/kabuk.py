# kabuk.py - CYD32 dokunmatik kabugu: kartin kendi ekranindan yonetim.
#
# Sadece CYD'de var (dokunmatik ekran baska kartta yok). Kucuk bir isletim
# sistemi masaustu gibi: ana ekran + uygulamalar (Projeler, Gorevler,
# Ayarlar, Ag, Sistem, Kayit), BOOT tusu "ana ekran" tusu.
#
# ISLEMCI BUTCESI - tasarimin ozu bu:
#   * Kendi is parcacigi YOK. Web sunucusu bostayken zaten 20 ms uyuyor;
#     tik() o bosluga takilir (Server.bosta). DRAM harcamaz.
#   * Bostaki tik() = bir pin okumasi (dokunmatigin PENIRQ hatti). Koordinat
#     SPI'dan ancak parmak degdiginde okunur.
#   * Animasyon dongusu yok. Ekran sadece bir sey degisince cizilir; canli
#     ekranlar (Gorevler/Sistem/Kayit) da imzasi degismedikce cizilmez.
#   * Ekran uykudayken yalniz dokunma pini ve BOOT bayragi yoklanir.
#   * Bir proje ekrani kullaniyorsa kabuk tamamen cekilir: ne cizer ne de
#     dokunmatigi okur. Proje bitince ana ekran kendiliginden geri gelir.
import gc
import time
from machine import Pin

import cyd
from ili9341 import color565 as _c

# ------------------------------------------------------------------ renkler
ZEMIN = _c(16, 20, 42)
BAR = _c(27, 33, 66)
CIZGI = _c(38, 44, 85)
SATIR = _c(22, 27, 54)
YAZI = _c(232, 232, 240)
SOLUK = _c(136, 140, 170)
NANE = _c(159, 225, 203)
KEHRIBAR = _c(250, 199, 117)
LAVANTA = _c(206, 203, 246)
GOK = _c(181, 212, 244)
PEMBE = _c(244, 192, 209)
SEFTALI = _c(245, 196, 179)
MERCAN = _c(240, 149, 149)
LIMON = _c(226, 236, 160)
BULUT = _c(196, 206, 232)
BEYAZ = 0xFFFF

BAR_H = 22
SATIR_H = 34
_KOSE = b'\x05\x03\x02\x01\x01'          # yuvarlak kose: satir basina iceri girinti

# 16x16 tek renk ikonlar (satir basina 2 bayt). tools/ yok; elle cizildi.
_I_PROJE = b'\x00\x00\x00\x00\x18\x00\x1e\x00\x1f\x80\x1f\xe0\x1f\xf8\x1f\xfe\x1f\xfe\x1f\xf8\x1f\xe0\x1f\x80\x1e\x00\x18\x00\x00\x00\x00\x00'
_I_GOREV = b'\x00\x00\x00\x06\x00\x06\x00f\x00f\x06f\x06fffffffffffff\x00\x00\xff\xff\x00\x00'
_I_AYAR = b'\x00\x00\x03\xc0\x03\xc07\xec?\xfc\x1f\xf8|>x\x1ex\x1e|>\x1f\xf8?\xfc7\xec\x03\xc0\x03\xc0\x00\x00'
_I_AG = b'\x00\x00\x00\x00\x0f\xf08\x1c`\x06\xc7\xe3\x0c0\x18\x18\x03\xc0\x06`\x00\x00\x01\x80\x03\xc0\x01\x80\x00\x00\x00\x00'
_I_SISTEM = b'\x00\x00\x04\x90\x04\x90\x1f\xf8\x10\x08w\xee\x14(t.\x14(w\xee\x10\x08\x1f\xf8\x04\x90\x04\x90\x00\x00\x00\x00'
_I_KAYIT = b'\x00\x00\x00\x00\xff\xff\x80\x01\xb0\x01\x98\x01\x8c\x01\x98\x01\xb0\x01\x81\xf9\x80\x01\xff\xff\x00\x00\x00\x00\x00\x00\x00\x00'

# (ekran, baslik, ikon, renk)
_I_ATOLYE = b'\x00\x00\x01\x80\x01\x80\x01\x80\x01\x80\x11\x88\x19\x98\x0f\xf0\x07\xe0\x03\xc0\x01\x80\x00\x00`\x06`\x06\x7f\xfe\x00\x00'
_I_UYKU = b'\x00\x00\x03\xe0\x0e\x00\x18\x000\x000\x00`\x00`\x00`\x00`\x000\x080\x18\x1cp\x0f\xe0\x03\x80\x00\x00'

UYGULAMALAR = (
    ('projeler', 'Projeler', _I_PROJE, NANE),
    ('gorevler', 'Gorevler', _I_GOREV, KEHRIBAR),
    ('ayarlar', 'Ayarlar', _I_AYAR, LAVANTA),
    ('ag', 'Ag', _I_AG, GOK),
    ('sistem', 'Sistem', _I_SISTEM, PEMBE),
    ('kayit', 'Kayit', _I_KAYIT, SEFTALI),
    ('atolye', 'Atolye', _I_ATOLYE, LIMON),
    ('uyku', 'Uyku', _I_UYKU, BULUT),
)

_MOD_HARF = {'normal': 'N', 'thread': 'T', 'solo': 'S'}
_MOD_SIRA = ('normal', 'thread', 'solo')
_PARLAKLIK = (25, 50, 75, 100, 'oto')
_UYKU = (30, 60, 120, 300, 0)       # saniye; 0 = kapali
_CPU = (80, 160, 240)
_YON = ('yatay', 'dikey', 'yatay ters', 'dikey ters')

_ibuf = None                        # ikon tamponu, ilk cizimde (2 KB)


# --------------------------------------------------------- cizim yardimcilari
def yuvarlak(d, x, y, w, h, renk, zemin=None):
    """zemin: kutunun altindaki renk (kose pikselleri onunla boyanir)."""
    if hasattr(d, 'yuvarlak'):
        d.yuvarlak(x, y, w, h, renk, ZEMIN if zemin is None else zemin, _KOSE)
        return
    r = len(_KOSE)
    d.fill_rect(x, y + r, w, h - 2 * r, renk)
    for i in range(r):
        k = _KOSE[i]
        d.fill_rect(x + k, y + i, w - 2 * k, 1, renk)
        d.fill_rect(x + k, y + h - 1 - i, w - 2 * k, 1, renk)


def ikon(d, veri, x, y, renk, zemin, s=2):
    """16x16 bitmap'i s katina buyutup tek blit ile basar."""
    global _ibuf
    if hasattr(d, 'ikon') and d.ikon(veri, x, y, renk, zemin, s):
        return
    n = 16 * s
    if _ibuf is None or len(_ibuf) < n * n * 2:
        _ibuf = bytearray(n * n * 2)
    b = memoryview(_ibuf)
    ch, cl = renk >> 8, renk & 0xFF
    zh, zl = zemin >> 8, zemin & 0xFF
    satir = n * 2
    i = 0
    for r in range(16):
        bits = (veri[2 * r] << 8) | veri[2 * r + 1]
        bas = i
        m = 0x8000
        while m:
            if bits & m:
                h, l = ch, cl
            else:
                h, l = zh, zl
            for _ in range(s):
                b[i] = h
                b[i + 1] = l
                i += 2
            m >>= 1
        for _ in range(s - 1):
            b[i:i + satir] = b[bas:bas + satir]
            i += satir
    d.blit(b[:i], x, y, n, n)


def ucgen(d, x, y, h, renk):
    """Saga bakan 'oynat' ucgeni, yuksekligi h."""
    for i in range(h // 2 + 1):
        d.fill_rect(x + i, y + i, 1, h - 2 * i, renk)


def yaz_orta(d, s, cx, y, renk, zemin, olcek=1):
    """Ortalar; sigmazsa kuculur, asla ekranin soluna tasmaz (dikey
    yonde 240 px'e 2x yazi sigmiyordu - negatif x surucuyu cokertti)."""
    s = str(s)
    while olcek > 1 and len(s) * 8 * olcek > d.width:
        olcek -= 1
    d.text(s, max(0, cx - len(s) * 4 * olcek), y, renk, zemin, olcek)


def kisa(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n - 1] + '~'


_TR = {'ı': 'i', 'İ': 'I', 'ş': 's', 'Ş': 'S', 'ğ': 'g', 'Ğ': 'G', 'ü': 'u',
       'Ü': 'U', 'ö': 'o', 'Ö': 'O', 'ç': 'c', 'Ç': 'C', 'â': 'a', 'î': 'i',
       'û': 'u', '—': '-', '–': '-', '’': "'", '“': '"', '”': '"', '…': '...'}


def ascii_yap(s):
    """Yerlesik 8x8 yazi tipi yalniz ASCII: Turkce harfleri karsiliklarina,
    bilinmeyenleri '?' yapar (Atolye basliklari Turkce)."""
    out = []
    for c in str(s):
        if ord(c) < 128:
            out.append(c)
        else:
            out.append(_TR.get(c, '?'))
    return ''.join(out)


def sure(sn):
    if sn < 60:
        return '%ds' % sn
    if sn < 3600:
        return '%ddk%02d' % (sn // 60, sn % 60)
    return '%dsa%02d' % (sn // 3600, (sn // 60) % 60)


def boyut(b):
    if b < 1048576:
        return '%dK' % (b // 1024)
    if b < 1073741824:
        return '%dM' % (b // 1048576)
    return '%d.%dG' % (b // 1073741824, b * 10 // 1073741824 % 10)


# Acilis ekrani renkleri (logo ve yazilar logo_veri.py: tools/logo_uret.py)
_A_ZEMIN = _c(8, 13, 23)
_A_MAVI = _c(139, 220, 255)      # parlak vurgu
_A_MAVI2 = _c(112, 200, 255)
_A_SOLUK = _c(96, 122, 150)
_A_CIZGI = _c(29, 42, 60)


def _halka_tablosu(r, adim):
    """Yaricap r'deki noktalar (adim derecede bir), merkeze gore. Isaretli
    bayt dizisi [dx0, dy0, dx1, dy1, ...]: tuple listesinin ~1/16'si yer."""
    import math
    from array import array
    t = array('b')
    for a in range(0, 360, adim):
        rad = math.radians(a)
        t.append(int(r * math.cos(rad) + 0.5))
        t.append(int(r * math.sin(rad) + 0.5))
    return t


def tampon_ayir():
    """Logo animasyonu icin RAM kopyasi (~26 KB). Acilis sonunda heap parcali
    oldugundan main.py bunu acilisin BASINDA (heap temizken) ayirir."""
    import logo_veri
    return bytearray(len(logo_veri.LOGO))


def acilis(satirlar=(), animasyon=True, tampon=None):
    """Acilis ekrani. Logo ve yazilar PC'de yumusatilmis kenarlarla uretilip
    firmware'e gomuldu (tools/logo_uret.py -> logo_veri.py): flash'tan
    parca parca basilir, RAM yemez. Animasyon (donen iki parlak yay, ~1.3 sn)
    logonun RAM kopyasinda yapilir; tampon yoksa/RAM yetmezse logo durgun."""
    import gc
    import logo_veri as L
    d = cyd.display()
    w, h = d.width, d.height
    d.fill(_A_ZEMIN)
    cx = w // 2
    cy = h // 2 - 38 if w > h else h // 2 - 70
    S = L.LOGO_W
    o = S // 2
    d.blit_akis(L.LOGO, cx - o, cy - o, S, S)
    ty = cy + o + 8
    d.blit_akis(L.CYD, cx - L.CYD_W // 2, ty, L.CYD_W, L.CYD_H)
    sy = ty + L.CYD_H + 8
    d.blit_akis(L.STUDIO, cx - L.STUDIO_W // 2, sy, L.STUDIO_W, L.STUDIO_H)
    by = sy + L.STUDIO_H + 14
    bw = 136
    bx = cx - bw // 2
    d.fill_rect(bx, by, bw, 2, _A_CIZGI)
    if satirlar:
        yaz_orta(d, kisa(satirlar[0], w // 8 - 1), cx, by + 10, _A_SOLUK,
                 _A_ZEMIN)
    if animasyon:
        gc.collect()
        try:
            _logo_animasyon(d, L, cx - o, cy - o, S, bx, by, bw, tampon)
        except MemoryError:
            print('acilis: RAM yetmedi, durgun logo')
    d.fill_rect(bx, by, bw, 2, _A_MAVI)
    gc.collect()
    return d


def _logo_animasyon(d, L, lx, ly, S, bx, by, bw, tampon=None):
    """Logonun RAM kopyasinda iki parlak yay zit yonlerde doner; yay gecince
    pikseller flash'taki asil logodan geri yuklenir (yumusak kenar bozulmaz).
    Kare basina yalniz ~120 piksel degisir, sonra tek blit."""
    taban = L.LOGO
    buf = tampon if tampon is not None and len(tampon) >= len(taban) \
        else bytearray(len(taban))
    buf[:len(taban)] = taban
    o = S // 2
    t1 = _halka_tablosu(46, 2)            # ring-one, 180 nokta
    t2 = _halka_tablosu(54, 2)            # ring-two
    n1, n2 = len(t1) // 2, len(t2) // 2
    p1 = (_A_MAVI >> 8, _A_MAVI & 0xFF)
    p2 = (_A_MAVI2 >> 8, _A_MAVI2 & 0xFF)
    uz1, uz2 = 35, 25
    kare = 14
    e1 = e2 = None
    for i in range(kare):
        b1 = (135 + i * 13) % n1
        b2 = (45 - i * 9) % n2
        for bas, uz, t, n, renk in ((e1, uz1, t1, n1, None),
                                    (e2, uz2, t2, n2, None),
                                    (b1, uz1, t1, n1, p1),
                                    (b2, uz2, t2, n2, p2)):
            if bas is None:
                continue
            for k in range(uz):
                j = 2 * ((bas + k) % n)
                q = ((o + t[j + 1]) * S + o + t[j]) * 2
                if renk is None:            # eski yay: asil logodan geri yukle
                    buf[q] = taban[q]
                    buf[q + 1] = taban[q + 1]
                else:
                    buf[q] = renk[0]
                    buf[q + 1] = renk[1]
        e1, e2 = b1, b2
        d.blit(memoryview(buf)[:len(taban)], lx, ly, S, S)
        d.fill_rect(bx, by, bw * (i + 1) // kare, 2, _A_MAVI)
        time.sleep_ms(40)


# ------------------------------------------------------------------- kabuk
class Kabuk:
    def __init__(self, mgr, hafiza=None):
        import settings
        self.mgr = mgr
        self.ayar = settings
        self.d = cyd.display()
        self.t = cyd.touch()
        self.ekran = 'ana'
        self.sayfa = 0
        self.dugmeler = []        # (x, y, w, h, eylem, arg)
        self.basili = None
        self.dokunuyor = False
        self.gizli = False        # ekrani bir proje kullaniyor
        self.uyku = 0             # 0 uyanik, 1 kisik, 2 kapali
        self.diyalog = None       # (baslik, mesaj, eylem, arg)
        self.tost_bitis = 0
        self.son_dokunma = time.ticks_ms()
        self._tam_tur = 0
        self.sonraki_bar = 0
        self.sonraki_canli = 0
        self.imza = None
        self.bar_imza = None
        self.liste = []
        self.bekleyen_tost = None
        # Atolye: arama, sayfa, son cevap (yeniden cizimde tekrar cekilmez)
        self.bl = ''                      # bulut esleme kodu (ekrandan)
        self.at = {'q': '', 'kart': 'cyd', 'kat': '', 'f_kart': 'cyd', 'f_kat': '',
                   'sira': 'new', 'sayfa': 1,
                   'veri': None, 'hata': None, 'detay': None, 'mod': 'liste'}
        self._ev = False
        self._ev_ms = 0
        try:
            p = Pin(0, Pin.IN, Pin.PULL_UP)
            p.irq(trigger=Pin.IRQ_FALLING, handler=self._ev_isr)
            self._ev_pin = p
        except Exception:
            self._ev_pin = None
        self._oto = 70                 # oto parlaklik: suanki hedef (%)
        self._oto_uygulanan = 0
        self.sonraki_isik = 0
        self.hata_sayisi = 0
        cyd.parlaklik(self._parlak())
        if hafiza:
            self._hafiza_yukle(hafiza)
        else:
            self.ciz()

    # ------------------------------------------- uyku: sayfa hafizasi
    # Ekran uyuyunca kabuk bellekten atilir (server.kabuk_uyut); hangi
    # ekranda, hangi sayfada, Atolye'de ne arandigi kucuk bir demette kalir
    # (~100 B). Atolye listesinin kendisi tutulmaz (KB'larca): uyaninca
    # ayni arama yeniden cekilir.
    _AT_TUT = ('q', 'kart', 'kat', 'f_kart', 'f_kat', 'sira', 'sayfa', 'mod')

    def hafiza(self):
        a = self.at or {}
        return (self.ekran, self.sayfa, self.bl,
                tuple(a.get(k) for k in self._AT_TUT))

    def _hafiza_yukle(self, h):
        try:
            ekran, sayfa, bl, at = h
            if not hasattr(self, '_e_' + ekran):
                ekran = 'ana'
            self.ekran, self.sayfa, self.bl = ekran, sayfa, bl
            for k, v in zip(self._AT_TUT, at):
                if v is not None:
                    self.at[k] = v
            if ekran == 'atolye' and self.at['mod'] in ('liste', 'detay'):
                self.at['mod'] = 'liste'
                self._at_getir()           # ayni arama, ayni sayfa
                return
        except Exception:
            self.ekran, self.sayfa = 'ana', 0
        self.ciz()

    # ---------------------------------------------------------- olaylar
    def _ev_isr(self, _p):
        self._ev = True

    def tik(self):
        """Sunucu dongusu her bos turda cagirir. Ucuz olmak zorunda.

        Bir hata kabugu oldurmesin: loga yazilir, ana ekran yeniden cizilir.
        Hata arka arkaya tekrarlarsa (cizim bile patliyorsa) yukari atilir
        ve sunucu kabugu kapatir - panel her kosulda ayakta kalir."""
        try:
            self._tik()
            self.hata_sayisi = 0
        except Exception as e:
            self.hata_sayisi += 1
            self.mgr.system('!!! ekran kabugu hatasi (%s): %s: %s'
                            % (self.ekran, type(e).__name__, e))
            if self.hata_sayisi >= 3:
                raise
            self.diyalog = None
            self.basili = None
            self.dokunuyor = False
            self.ekran = 'ana'
            try:
                self.ciz()
            except Exception:
                pass                   # bir sonraki turda yeniden denenir

    def _tik(self):
        now = time.ticks_ms()
        # Kisa yol: dokunma, BOOT ya da ekrani tutan proje yoksa tam tur en
        # cok 100 ms'de bir. Zamanlanmis isler (cubuk 5 sn, canli 2 sn, isik
        # 1 sn, uyku) bu gecikmeyi tasir; bos tur 0,39 ms -> ~0,05 ms (CYD).
        if (not self._ev and not self.dokunuyor and not self.gizli
                and time.ticks_diff(now, self._tam_tur) < 0
                and not self.t.pressed()):
            return
        self._tam_tur = time.ticks_add(now, 100)
        if self._ev:
            self._ev = False
            if time.ticks_diff(now, self._ev_ms) > 300:
                self._ev_ms = now
                self._ana_tusu()
        if self._proje_ekrani():
            self.gizli = True
            return
        if self.gizli:                       # proje ekrani birakti
            self.gizli = False
            self.basili = None
            self.dokunuyor = False
            self.uyandir()
            self.ciz()
            return

        if self.t.pressed():
            self.son_dokunma = now
            if self.uyku:                    # ilk dokunus sadece uyandirir
                self.uyandir()
                self.dokunuyor = True
                return
            if not self.dokunuyor:
                p = self.t.touch()
                if p is None:
                    return
                self.dokunuyor = True
                b = self._bul(p[0], p[1])
                if b:
                    self.basili = b
                    self._vurgula(b)
                    if self.ayar.get('tik_sesi', True):
                        try:
                            cyd.beep(2200, 6, 40)
                        except Exception:
                            pass
            return
        if self.dokunuyor:                   # parmak kalkti: eylem simdi
            self.dokunuyor = False
            b = self.basili
            self.basili = None
            if b:
                self._eylem(b[4], b[5])
            return

        if self.uyku == 2:
            return
        self._uyku_kontrol(now)
        if self.uyku:
            return
        if self.tost_bitis and time.ticks_diff(now, self.tost_bitis) >= 0:
            self.tost_bitis = 0
            self.bar_imza = None
            self._bar()
        if time.ticks_diff(now, self.sonraki_bar) >= 0:
            self.sonraki_bar = time.ticks_add(now, 5000)
            if not self.tost_bitis:
                self._bar()
        if time.ticks_diff(now, self.sonraki_canli) >= 0:
            self.sonraki_canli = time.ticks_add(now, 2000)
            if not self.diyalog:
                self._canli()
        if self.ayar.get('parlaklik', 100) == 'oto' and \
                time.ticks_diff(now, self.sonraki_isik) >= 0:
            self.sonraki_isik = time.ticks_add(now, 1000)
            self._oto_isik()

    # ------------------------------------------------- otomatik parlaklik
    def _parlak(self):
        p = self.ayar.get('parlaklik', 100)
        return self._oto if p == 'oto' else p

    def _oto_isik(self):
        """Isik sensorunden (LDR) parlaklik. Saniyede bir 4 ADC okumasi;
        her adimda farkin 2/3'u kapanir (~2-3 sn'de hedefte). PWM'e yalniz
        %3'ten buyuk farkta ya da hedefe varinca dokunur - titreme olmaz."""
        try:
            v = cyd.isik_mv()         # milivolt, buyudukce KARANLIK
        except Exception:
            return
        hedef = oto_parlaklik(v)
        fark = hedef - self._oto
        if -3 <= fark <= 3:
            self._oto = hedef          # son birkac yuzde: dogrudan hedefe
        else:
            self._oto += fark * 2 // 3 if fark > 0 else -((-fark) * 2 // 3)
        if self._oto != self._oto_uygulanan and \
                (abs(self._oto - self._oto_uygulanan) >= 3 or
                 self._oto == hedef):
            self._oto_uygulanan = self._oto
            cyd.parlaklik(self._oto)
            if self.ekran == 'ayarlar' and not self.diyalog:
                self._oto_yaz()

    def _oto_yaz(self):
        """Ayarlar'daki 'oto %xx' yazisini yerinde yeniler (ilk satir)."""
        if self.sayfa:
            return
        d = self.d
        w = d.width
        y = BAR_H + 2
        d.fill_rect(w - 100, y + 8, 96, 16, SATIR)
        s = 'oto %%%d' % self._oto
        d.text(s, w - len(s) * 8 - 10, y + 12, NANE, SATIR)

    def _proje_ekrani(self):
        """Ekrana cizen calisan proje varsa adi, yoksa None."""
        ad = cyd.ekran_projesi()
        if not ad:
            return None
        j = self.mgr.jobs.get(ad)
        if j and j.running:
            return ad
        cyd.ekran_birak(ad)
        return None

    def _ana_tusu(self):
        """BOOT tusu: one cikan uygulamayi kapat, ana ekrana don."""
        ad = self._proje_ekrani()
        self.diyalog = None
        self.ekran = 'ana'
        self.sayfa = 0
        if ad:
            self.mgr.stop(ad)
            self.mgr.system('ana ekran tusu: %s kapatiliyor' % ad)
            self.bekleyen_tost = 'kapatildi: ' + ad
            return                        # proje bitince tik() ciziyor
        self.uyandir()
        self.ciz()

    def _uyku_kontrol(self, now):
        sn = self.ayar.get('ekran_uyku', 120)
        if not sn:
            return
        gecen = time.ticks_diff(now, self.son_dokunma)
        if gecen > sn * 1000:
            self.uyku = 2
            cyd.backlight(False)
        elif gecen > sn * 750 and not self.uyku:
            self.uyku = 1
            cyd.parlaklik(min(15, self._parlak()))

    def uyandir(self):
        self.son_dokunma = time.ticks_ms()
        if self.uyku:
            self.uyku = 0
            cyd.parlaklik(self._parlak())

    def _bul(self, x, y):
        for b in self.dugmeler:
            if b[0] <= x < b[0] + b[2] and b[1] <= y < b[1] + b[3]:
                return b
        return None

    def _vurgula(self, b):
        x, y, w, h = b[0], b[1], b[2], b[3]
        d = self.d
        d.rect(x + 1, y + 1, w - 2, h - 2, BEYAZ)
        d.rect(x + 2, y + 2, w - 4, h - 4, BEYAZ)

    def _dugme(self, x, y, w, h, eylem, arg=None):
        self.dugmeler.append((x, y, w, h, eylem, arg))

    def tost(self, mesaj, renk=NANE):
        d = self.d
        d.fill_rect(0, 0, d.width, BAR_H, renk)
        yaz_orta(d, kisa(mesaj, d.width // 8 - 1), d.width // 2, 7, ZEMIN, renk)
        self.tost_bitis = time.ticks_add(time.ticks_ms(), 2500)

    # ------------------------------------------------------------ cizim
    def git(self, ekran):
        if ekran == 'uyku':               # ekrani simdi kapat; dokununca uyanir
            self.ekran = 'ana'
            self.uyku = 2
            cyd.backlight(False)
            return
        self.ekran = ekran
        self.sayfa = 0
        if ekran == 'atolye':
            self.at['mod'] = 'liste'
            if self.at['veri'] is None:
                self._at_getir()
                return
        self.ciz()

    def ciz(self):
        d = self.d
        self.dugmeler = []
        self.imza = None
        self.bar_imza = None
        self.tost_bitis = 0              # yeni ekran eski bildirimi siler
        d.fill_rect(0, BAR_H, d.width, d.height - BAR_H, ZEMIN)
        self._bar()
        if self.ekran != 'ana':          # bardaki '< Baslik' geri dugmesi
            if self.ekran == 'atolye' and self.at['mod'] != 'liste':
                self._dugme(0, 0, len(self._baslik()) * 8 + 34, BAR_H,
                            'at_geri', None)
            else:
                self._dugme(0, 0, len(self._baslik()) * 8 + 34, BAR_H,
                            'git', 'ayarlar' if self.ekran == 'bulut' else 'ana')
        getattr(self, '_e_' + self.ekran, self._e_ana)()
        if self.diyalog:
            self._diyalog_ciz()
        if self.bekleyen_tost:
            m, self.bekleyen_tost = self.bekleyen_tost, None
            self.tost(m, KEHRIBAR)
        gc.collect()

    def _calisan(self):
        return len(self.mgr.running_jobs())

    def _bar(self):
        if self.tost_bitis:
            return
        d = self.d
        w = d.width
        import netmgr
        ag = netmgr.status()
        n = self._calisan()
        t = time.localtime()
        saat = '%02d:%02d' % (t[3], t[4]) if t[0] >= 2025 else \
            sure(time.ticks_ms() // 1000)
        imza = (self.ekran, ag.get('ip'), n, saat, self._rssi())
        if imza == self.bar_imza:
            return
        self.bar_imza = imza
        d.fill_rect(0, 0, w, BAR_H, BAR)
        if self.ekran == 'ana':
            x = 6
            if ag.get('mode') == 'ap':
                d.text('AP', x, 7, KEHRIBAR, BAR)
                x += 20
            else:
                self._sinyal(x, 4)
                x += 18
            d.text(str(ag.get('ip')), x, 7, NANE, BAR)
        else:
            baslik = self._baslik()
            ucgen_x = 6
            for i in range(5):                # '<' geri oku
                d.fill_rect(ucgen_x + i, 11 - i, 2, 1, YAZI)
                d.fill_rect(ucgen_x + i, 11 + i, 2, 1, YAZI)
            d.text(baslik, 18, 7, YAZI, BAR)
        sag = saat
        if n:
            sag = '%d calisan  %s' % (n, saat)
        d.text(sag, w - len(sag) * 8 - 6, 7, SOLUK, BAR)

    def _baslik(self):
        for a in UYGULAMALAR:
            if a[0] == self.ekran:
                return a[1]
        return 'Bulut' if self.ekran == 'bulut' else ''

    def _rssi(self):
        try:
            import network
            s = network.WLAN(network.STA_IF)
            if s.isconnected():
                return s.status('rssi')
        except Exception:
            pass
        return None

    def _sinyal(self, x, y):
        r = self._rssi()
        seviye = 0 if r is None else (4 if r > -55 else 3 if r > -67
                                      else 2 if r > -78 else 1)
        for i in range(4):
            hh = 4 + i * 3
            renk = NANE if i < seviye else CIZGI
            self.d.fill_rect(x + i * 4, y + 13 - hh, 3, hh, renk)

    # ana ekran -----------------------------------------------------------
    def _e_ana(self):
        d = self.d
        w, h = d.width, d.height
        kol = 4 if w > h else 2
        sat = (len(UYGULAMALAR) + kol - 1) // kol
        bos = 10
        tw = (w - bos * (kol + 1)) // kol
        th = (h - BAR_H - bos * (sat + 1)) // sat
        n = self._calisan()
        for i, (ekran, baslik, ik, renk) in enumerate(UYGULAMALAR):
            x = bos + (i % kol) * (tw + bos)
            y = BAR_H + bos + (i // kol) * (th + bos)
            yuvarlak(d, x, y, tw, th, renk)
            iy = y + (th - 46) // 2
            ikon(d, ik, x + tw // 2 - 16, iy, ZEMIN, renk)
            yaz_orta(d, baslik, x + tw // 2, iy + 38, ZEMIN, renk)
            if ekran == 'gorevler' and n:      # rozet: kac gorev calisiyor
                d.circle(x + tw - 12, y + 12, 8, MERCAN, True)
                d.text(str(min(n, 9)), x + tw - 15, y + 9, BEYAZ, MERCAN)
            self._dugme(x, y, tw, th, 'git', ekran)

    # projeler -----------------------------------------------------------
    def _satir_sayisi(self):
        return (self.d.height - BAR_H - 40) // SATIR_H

    def _sayfa_nav(self, toplam):
        d = self.d
        w, h = d.width, d.height
        n = self._satir_sayisi()
        sayfa_sayisi = max(1, (toplam + n - 1) // n)
        y = h - 34
        yaz_orta(d, '%d/%d' % (self.sayfa + 1, sayfa_sayisi), w // 2, y + 11,
                 SOLUK, ZEMIN)
        if self.sayfa > 0:
            yuvarlak(d, 8, y, 84, 28, CIZGI)
            d.text('< once', 18, y + 10, YAZI, CIZGI)
            self._dugme(0, y - 4, 100, 34, 'sayfa', -1)
        if self.sayfa < sayfa_sayisi - 1:
            yuvarlak(d, w - 92, y, 84, 28, CIZGI)
            d.text('sonra >', w - 84, y + 10, YAZI, CIZGI)
            self._dugme(w - 100, y - 4, 100, 34, 'sayfa', 1)

    def _e_projeler(self):
        import store
        d = self.d
        w = d.width
        try:
            self.liste = store.py_adlari()
        except Exception:
            self.liste = []
        if not self.liste:
            yaz_orta(d, 'Henuz proje yok', w // 2, 100, YAZI, ZEMIN, 2)
            yaz_orta(d, 'Web panelinden "+ yeni" ile ekle', w // 2, 130,
                     SOLUK, ZEMIN)
            return
        n = self._satir_sayisi()
        otomatik = self.ayar.autostart_list()
        modlar = self.ayar.get('modlar', {}) or {}
        y = BAR_H + 2
        for ad in self.liste[self.sayfa * n:(self.sayfa + 1) * n]:
            j = self.mgr.jobs.get(ad)
            calisiyor = bool(j and j.running)
            d.fill_rect(0, y, w, SATIR_H - 2, SATIR)
            if calisiyor:
                d.fill_rect(0, y, 3, SATIR_H - 2, NANE)
            isim = ad[:-3] if ad.endswith('.py') else ad
            d.text(kisa(isim, (w - 124) // 8), 10, y + 12,
                   NANE if calisiyor else YAZI, SATIR)
            # mod cipi
            m = _MOD_HARF.get(modlar.get(ad, 'normal'), 'N')
            x = w - 104
            yuvarlak(d, x, y + 5, 26, 22, CIZGI, SATIR)
            d.text(m, x + 9, y + 12, LAVANTA, CIZGI)
            self._dugme(x - 2, y, 30, SATIR_H, 'mod', ad)
            # acilista calissin mi (yildiz)
            x = w - 72
            yildiz = ad in otomatik
            yuvarlak(d, x, y + 5, 26, 22, KEHRIBAR if yildiz else CIZGI, SATIR)
            d.text('*', x + 9, y + 12, ZEMIN if yildiz else SOLUK,
                   KEHRIBAR if yildiz else CIZGI)
            self._dugme(x - 2, y, 30, SATIR_H, 'yildiz', ad)
            # oynat / durdur
            x = w - 40
            if calisiyor:
                yuvarlak(d, x, y + 5, 34, 22, MERCAN, SATIR)
                d.fill_rect(x + 12, y + 11, 10, 10, ZEMIN)
                self._dugme(x - 2, y, 40, SATIR_H, 'durdur', ad)
            else:
                yuvarlak(d, x, y + 5, 34, 22, NANE, SATIR)
                ucgen(d, x + 13, y + 10, 12, ZEMIN)
                self._dugme(x - 2, y, 40, SATIR_H, 'calistir', ad)
            y += SATIR_H
        self._sayfa_nav(len(self.liste))

    # gorevler -----------------------------------------------------------
    def _e_gorevler(self):
        d = self.d
        w = d.width
        isler = self.mgr.running_jobs()
        self.imza = tuple((j.name, j.stuck) for j in isler)
        if not isler:
            yaz_orta(d, 'Calisan gorev yok', w // 2, 100, YAZI, ZEMIN, 2)
            yaz_orta(d, 'Projeler > oynat ile baslat', w // 2, 130,
                     SOLUK, ZEMIN)
            return
        n = self._satir_sayisi()
        y = BAR_H + 2
        for j in isler[:n]:
            d.fill_rect(0, y, w, SATIR_H - 2, SATIR)
            d.fill_rect(0, y, 3, SATIR_H - 2, MERCAN if j.stuck else NANE)
            isim = j.name[:-3] if j.name.endswith('.py') else j.name
            d.text(kisa(isim, (w - 150) // 8), 10, y + 6, YAZI, SATIR)
            alt = j.mod + ('  yanit yok!' if j.stuck else '')
            d.text(alt, 10, y + 18, MERCAN if j.stuck else LAVANTA, SATIR)
            x = w - 40
            yuvarlak(d, x, y + 5, 34, 22, MERCAN, SATIR)
            d.fill_rect(x + 12, y + 11, 10, 10, ZEMIN)
            self._dugme(x - 2, y, 40, SATIR_H, 'durdur', j.name)
            y += SATIR_H
        self._gorev_sureleri()
        yy = d.height - 34
        yuvarlak(d, w // 2 - 70, yy, 140, 28, MERCAN)
        yaz_orta(d, 'Hepsini durdur', w // 2, yy + 10, ZEMIN, MERCAN)
        self._dugme(w // 2 - 74, yy - 4, 148, 34, 'hepsi', None)

    def _gorev_sureleri(self):
        """Sadece sure yazilarini yeniler; satirlari bastan cizmez."""
        d = self.d
        y = BAR_H + 2
        for j in self.mgr.running_jobs()[:self._satir_sayisi()]:
            s = '%7s' % sure(j.seconds())
            d.text(s, d.width - 104, y + 12, SOLUK, SATIR)
            y += SATIR_H

    # ayarlar ------------------------------------------------------------
    def _ayar_satirlari(self):
        a = self.ayar
        uy = a.get('ekran_uyku', 120)
        return (
            ('Parlaklik', '', 'parlaklik'),
            ('Ekran uykusu', 'kapali' if not uy else
             ('%d sn' % uy if uy < 60 else '%d dk' % (uy // 60)), 'uyku'),
            ('Dokunma sesi', 'acik' if a.get('tik_sesi', True) else 'kapali',
             'ses'),
            ('Ekran yonu', _YON[self.d._rot & 3], 'yon'),
            ('Islemci', '%d MHz%s' % (a.get('cpu_freq', 240),
                                      '' if a.get('cpu_freq', 240) ==
                                      _cpu_simdi() else ' *'), 'cpu'),
            ('Depolama', _depolama_yazi(), 'depolama'),
            ('Projeleri tasi', _tasi_yazi(), 'tasi'),
            ('Web paneli', 'acik' if not _web_kapali(self.mgr) else 'kapali',
             'web'),
            ('WiFi', _wifi_yazi(), 'wifi'),
            ('BLE', 'acik' if a.get('ble', False) else 'kapali (RAM)', 'ble'),
            ("Solo'da WiFi", 'acik' if a.get('solo_wifi', True)
             else 'kapali (BLE)', 'solo_wifi'),
            ('WiFi tasarruf', 'acik' if a.get('wifi_pm') else 'kapali',
             'wifi_pm'),
            ('USB koprusu', 'acik (6K)' if a.get('usb_kopru', True)
             else 'kapali', 'usb_kopru'),
            ('Canli log', '%d satir (%dK)' % (_log_satir(), _log_satir() // 10),
             'log_satir'),
            ('Kalici log', 'acik' if a.get('kalici_log', True) else 'kapali',
             'kalici_log'),
            ('Bulut', _bulut_yazi(), 'bulut'),
            ('Ekran kabugu', 'acik (~7K)', 'kabuk'),
            ('Yeniden baslat', '', 'reset'),
        )

    def _e_ayarlar(self):
        d = self.d
        w = d.width
        y = BAR_H + 2
        satirlar = self._ayar_satirlari()
        n = self._satir_sayisi()
        self.sayfa = min(self.sayfa, (len(satirlar) - 1) // n)
        for etiket, deger, eylem in satirlar[self.sayfa * n:(self.sayfa + 1) * n]:
            d.fill_rect(0, y, w, SATIR_H - 2, SATIR)
            renk = MERCAN if eylem == 'reset' else YAZI
            d.text(etiket, 10, y + 12, renk, SATIR)
            if eylem == 'parlaklik' and \
                    self.ayar.get('parlaklik', 100) == 'oto':
                self._oto_yaz()
            elif eylem == 'parlaklik':
                p = self.ayar.get('parlaklik', 100)
                for i, esik in enumerate(_PARLAKLIK[:4]):
                    d.fill_rect(w - 66 + i * 14, y + 9, 10, 14,
                                KEHRIBAR if p >= esik else CIZGI)
            elif deger:
                d.text(deger, w - len(deger) * 8 - 10, y + 12, NANE, SATIR)
            self._dugme(0, y, w, SATIR_H, 'ayar', eylem)
            y += SATIR_H
        self._sayfa_nav(len(satirlar))

    # ag ----------------------------------------------------------------
    def _e_ag(self):
        import netmgr
        d = self.d
        w = d.width
        ag = netmgr.status()
        ip = str(ag.get('ip'))
        ap = ag.get('mode') == 'ap'
        r = self._rssi()
        self.imza = (ip, ag.get('mode'), r)
        satirlar = [
            ('Mod', 'Erisim noktasi (AP)' if ap else
             ('WiFi' if ag.get('mode') == 'sta' else str(ag.get('mode')))),
            ('Ag adi', str(ag.get('ssid') or self.ayar.get('ssid') or '-')),
            ('IP', ip),
            ('Sinyal', '-' if r is None else '%d dBm' % r),
            ('Ad', '%s.local' % self.ayar.get('hostname', 'cyd')),
        ]
        if ap:
            satirlar[1] = ('Ag adi', str(self.ayar.get('ap_ssid')))
            satirlar.append(('Sifre', str(self.ayar.get('ap_password'))))
        y = BAR_H + 10
        for etiket, deger in satirlar:
            d.text(etiket, 12, y, SOLUK, ZEMIN)
            d.text(kisa(deger, (w - 100) // 8), 92, y, YAZI, ZEMIN)
            y += 16
        y += 8
        yuvarlak(d, 10, y, w - 20, 44, CIZGI)
        yaz_orta(d, 'Tarayicida ac:', w // 2, y + 8, SOLUK, CIZGI)
        yaz_orta(d, kisa('http://%s/' % ip, (w - 30) // 8), w // 2, y + 24,
                 NANE, CIZGI)

    # sistem -------------------------------------------------------------
    def _e_sistem(self):
        import sysinfo
        import store
        d = self.d
        w = d.width
        s = sysinfo.collect(sd_mounted=store.on_sd())
        self.imza = None
        y = BAR_H + 8
        cubuklar = [('RAM', s['ram_used'], s['ram_total'])]
        if s.get('idf'):
            cubuklar.append(('DRAM', s['idf']['used'], s['idf']['total']))
        if s.get('flash'):
            cubuklar.append(('Flash', s['flash']['used'], s['flash']['total']))
        if s.get('sd'):
            cubuklar.append(('SD', s['sd']['used'], s['sd']['total']))
        cw = w - 150
        for etiket, kul, top in cubuklar:
            oran = kul / top if top else 0
            d.text(etiket, 10, y + 3, SOLUK, ZEMIN)
            d.fill_rect(60, y, cw, 14, CIZGI)
            renk = NANE if oran < 0.7 else KEHRIBAR if oran < 0.9 else MERCAN
            d.fill_rect(60, y, int(cw * oran), 14, renk)
            bos = boyut(top - kul) + ' bos'
            d.fill_rect(66 + cw, y, w - 66 - cw, 14, ZEMIN)
            d.text(bos, 66 + cw, y + 3, YAZI, ZEMIN)
            y += 22
        y += 4
        bilgi = [
            ('Acik kalma', sure(s['uptime'])),
            ('Islemci', '%d MHz' % (s['freq'] // 1000000)),
            ('Sicaklik', '-' if s.get('temp') is None else '%d C' % s['temp']),
            ('Son reset', s.get('reset_cause') or '-'),
        ]
        for etiket, deger in bilgi:
            d.fill_rect(10, y, w - 20, 10, ZEMIN)
            d.text(etiket, 10, y, SOLUK, ZEMIN)
            d.text(kisa(deger, (w - 120) // 8), 110, y, YAZI, ZEMIN)
            y += 14

    # kayit -------------------------------------------------------------
    def _e_kayit(self):
        d = self.d
        w, h = d.width, d.height
        satir = (h - BAR_H - 6) // 11
        kol = w // 8
        rows, top = self.mgr.log_since(0)
        self.imza = top
        y = BAR_H + 4
        for _seq, kaynak, metin in rows[-satir:]:
            renk = MERCAN if '!!!' in metin else \
                (SOLUK if kaynak == 'sistem' else YAZI)
            s = metin if kaynak == 'sistem' else '%s: %s' % (
                kaynak[:-3] if kaynak.endswith('.py') else kaynak, metin)
            d.text(kisa(s, kol), 0, y, renk, ZEMIN)
            y += 11

    # canli ekranlar -----------------------------------------------------
    def _canli(self):
        e = self.ekran
        if e == 'gorevler':
            imza = tuple((j.name, j.stuck) for j in self.mgr.running_jobs())
            if imza != self.imza:
                self.ciz()
            elif imza:
                self._gorev_sureleri()
        elif e == 'sistem':
            self._e_sistem()
        elif e == 'kayit':
            if self.mgr._seq != self.imza:
                self.d.fill_rect(0, BAR_H, self.d.width,
                                 self.d.height - BAR_H, ZEMIN)
                self._e_kayit()
        elif e == 'ag':
            import netmgr
            ag = netmgr.status()
            if (str(ag.get('ip')), ag.get('mode'), self._rssi()) != self.imza:
                self.ciz()
        elif e in ('ana', 'projeler'):
            n = self._calisan()
            if n != self.imza:
                if self.imza is not None:
                    self.ciz()
                self.imza = n

    # diyalog ------------------------------------------------------------
    def _diyalog_ciz(self):
        d = self.d
        w, h = d.width, d.height
        baslik, mesaj, _e, _a = self.diyalog
        bw = min(290, w - 16)
        satirlar = sar(mesaj, bw // 8 - 2, 4)
        bh = 98 + len(satirlar) * 12
        x, y = (w - bw) // 2, (h - bh) // 2
        self.dugmeler = []
        yuvarlak(d, x - 2, y - 2, bw + 4, bh + 4, CIZGI)
        yuvarlak(d, x, y, bw, bh, BAR, CIZGI)
        yaz_orta(d, baslik, w // 2, y + 12, YAZI, BAR, 2)
        for i, sat in enumerate(satirlar):
            yaz_orta(d, sat, w // 2, y + 40 + i * 12, SOLUK, BAR)
        yw = (bw - 30) // 2
        yuvarlak(d, x + 10, y + bh - 42, yw, 32, CIZGI, BAR)
        yaz_orta(d, 'Vazgec', x + 10 + yw // 2, y + bh - 30, YAZI, CIZGI)
        self._dugme(x + 10, y + bh - 42, yw, 32, 'iptal', None)
        yuvarlak(d, x + 20 + yw, y + bh - 42, yw, 32, MERCAN, BAR)
        yaz_orta(d, 'Tamam', x + 20 + yw + yw // 2, y + bh - 30, ZEMIN, MERCAN)
        self._dugme(x + 20 + yw, y + bh - 42, yw, 32, 'onay', None)

    def sor(self, baslik, mesaj, eylem, arg=None):
        self.diyalog = (baslik, mesaj, eylem, arg)
        self.ciz()

    # ----------------------------------------------------------- eylemler
    def _eylem(self, e, arg):
        if e == 'git':
            self.git(arg)
        elif e == 'sayfa':
            self.sayfa = max(0, self.sayfa + arg)
            self.ciz()
        elif e == 'iptal':
            self.diyalog = None
            self.ciz()
        elif e == 'onay':
            _b, _m, eylem, a = self.diyalog
            self.diyalog = None
            self.ciz()
            self._onaylandi(eylem, a)
        elif e == 'calistir':
            self._calistir(arg)
        elif e == 'durdur':
            ok, msg = self.mgr.stop(arg)
            self.tost('durduruluyor: ' + arg if ok else msg,
                      KEHRIBAR if ok else MERCAN)
        elif e == 'hepsi':
            self.sor('Hepsini durdur?', '%d gorev durdurulacak' %
                     self._calisan(), 'hepsi')
        elif e == 'mod':
            simdi = (self.ayar.get('modlar', {}) or {}).get(arg, 'normal')
            sira = _MOD_SIRA if _thread_var() else ('normal', 'solo')
            yeni = sira[(sira.index(simdi) + 1) % len(sira)
                        if simdi in sira else 0]
            self._mod_yap(arg, yeni)
        elif e == 'yildiz':
            oto = self.ayar.autostart_list()
            if arg in oto:
                oto.remove(arg)
                self.ayar.save(autostart=oto)
                self.ciz()
                self.tost('acilistan cikarildi', KEHRIBAR)
            else:
                self._yildizla(arg)
        elif e == 'ayar':
            self._ayar(arg)
        elif e.startswith('at_'):
            self._at_eylem(e, arg)
        elif e.startswith('bl_'):
            self._bl_eylem(e, arg)

    # ------------------------------------------- acilis (yildiz) kurallari
    def _kural_sor(self, r, sonra, ad, mod=None):
        """jobs.kural_* ihlali: onerisi varsa sor, yoksa uyar."""
        o, c = r.get('oneri'), r.get('cakisan') or []
        if o == 'solo_kapat':
            self.sor('Solo acik', '%s acilista solo modda. Solo acikken baska '
                     'proje acilista calismaz. Onun solo modunu kapatayim mi?'
                     % c[0], 'kural', (o, c, sonra, ad, mod))
        elif o == 'yildiz_kaldir':
            self.sor('Solo tek basina', '%s solo: acilista tek basina calisir. '
                     'Diger %d projenin yildizini kaldirayim mi?'
                     % (ad, len(c)), 'kural', (o, c, sonra, ad, mod))
        elif o == 'bu_normal':
            import jobs
            self.sor('Thread siniri', 'Bu kartta acilista en fazla %d thread '
                     'projesi olur. %s normal modda yildizlansin mi?'
                     % (jobs.MAX_THREAD, ad), 'kural', (o, c, sonra, ad, mod))
        else:
            self.tost(r.get('error', 'olmaz'), MERCAN)

    def _yildizla(self, ad):
        import jobs
        oto = self.ayar.autostart_list()
        r = jobs.kural_yildiz(ad, auto=oto)
        if r:
            self._kural_sor(r, 'yildiz', ad)
            return
        oto.append(ad)
        self.ayar.save(autostart=oto)
        self.ciz()
        self.tost('acilista calisacak', KEHRIBAR)

    def _mod_yap(self, ad, mod):
        import jobs
        r = jobs.kural_mod(ad, mod)
        if r:
            self._kural_sor(r, 'mod', ad, mod)
            return
        modlar = dict(self.ayar.get('modlar', {}) or {})
        modlar[ad] = mod
        self.ayar.save(modlar=modlar)
        self.ciz()
        self.tost('%s: %s modu' % (ad, mod), LAVANTA)

    def _calistir(self, ad):
        import store
        mod = self.mgr.mod_bul(ad)
        if mod == 'solo':
            self.sor('Solo calistir?', 'Kart yeniden baslar, panel kapanir',
                     'solo', ad)
            return
        try:
            ok, msg = self.mgr.start(ad, store.path(ad))
        except Exception as e:
            ok, msg = False, str(e)
        if ok:
            self.ciz()
            self.tost('basladi: ' + ad)
        else:
            self.tost(msg, MERCAN)

    def _onaylandi(self, eylem, arg):
        import machine
        if eylem == 'hepsi':
            n = self.mgr.stop_all()
            self.tost('%d gorev durduruluyor' % n, KEHRIBAR)
        elif eylem == 'reset':
            self._veda('Yeniden baslatiliyor...')
            machine.reset()
        elif eylem == 'solo':
            self.ayar.save(solo_once=True, solo_wifi=True, solo_proje=arg)
            self._veda('Solo baslatiliyor: ' + arg)
            machine.reset()
        elif eylem == 'kural':
            import jobs
            oneri, cakisan, sonra, ad, mod = arg
            jobs.oneri_uygula(oneri, cakisan)
            if sonra == 'yildiz':
                self._yildizla(ad)
            elif oneri != 'bu_normal':
                self._mod_yap(ad, mod)
            else:
                self.ciz()
        elif eylem == 'tasi':
            self._tasi(arg)
        elif eylem == 'wifi_kapat':
            self._wifi(False)
        elif eylem == 'at_ustune':
            self._at_indir(arg, sor=False)
        elif eylem == 'ble_ac':
            self.ayar.save(ble=True)
            self._veda('BLE aciliyor...')
            machine.reset()
        elif eylem == 'kabuk_kapat':
            self.ayar.save(splash=False)
            import server
            server.kabuk_kapat(self.mgr)    # yeniden baslatma yok, RAM aninda doner

    def _yeniden_sor(self, ne):
        """Yeniden baslatinca gecerli olan ayar: simdi mi, sonra mi."""
        self.sor('Yeniden baslat?', '%s: yeniden baslatinca gecerli olur. '
                 'Simdi baslatilsin mi?' % ne, 'reset')

    def _bekle_ekrani(self, mesaj):
        d = self.d
        d.fill_rect(0, BAR_H, d.width, d.height - BAR_H, ZEMIN)
        yaz_orta(d, mesaj, d.width // 2, d.height // 2 - 8, YAZI, ZEMIN, 2)

    def _tasi(self, hedef):
        import store
        self._bekle_ekrani('Tasiniyor...')
        try:
            tasinan, hatalar = store.tasi(hedef)
        except Exception as e:
            self.ciz()
            self.tost('tasinamadi: %s' % e, MERCAN)
            return
        self.mgr.system('tasindi -> %s: %d dosya%s' % (
            hedef, len(tasinan), (', %d hata' % len(hatalar)) if hatalar else ''))
        self.ciz()
        self.tost('%d proje tasindi%s' % (len(tasinan),
                  (', %d hata' % len(hatalar)) if hatalar else ''),
                  MERCAN if hatalar else NANE)

    def _wifi(self, ac):
        import netmgr
        if ac:
            self._bekle_ekrani('Baglaniyor...')
            try:
                ip, mod = netmgr.up(timeout=10)
            except Exception as e:
                ip, mod = None, str(e)
            self.ayar.save(wifi=True)
            msg = 'WiFi: %s %s' % (mod, ip or '')
        else:
            import network
            for i in (network.STA_IF, network.AP_IF):
                try:
                    network.WLAN(i).active(False)
                except Exception:
                    pass
            try:
                netmgr._state.update(mode='kapali', ip='0.0.0.0')
            except Exception:
                pass
            self.ayar.save(wifi=False)
            msg = 'WiFi kapandi'
        self.mgr.system(msg)
        self.ciz()
        self.tost(msg, KEHRIBAR)

    def _ble(self, ac):
        """BLE yigini 30+ KB dahili DRAM ister; WiFi + web acikken
        genelde yetmez. Yetmezse ne yapilacagini soyler."""
        try:
            import bluetooth
            bluetooth.BLE().active(bool(ac))
            msg = kisa_msg = 'BLE acildi' if ac else 'BLE kapandi'
            renk = KEHRIBAR
        except Exception as e:
            msg = ('BLE acilamadi (%s): BLE projesini solo modda calistir, '
                   "Ayarlar > Solo'da WiFi: kapali" % e)
            kisa_msg, renk = 'BLE: RAM yetmedi, solo modda calistir', MERCAN
        self.mgr.system(msg)
        self.ciz()
        self.tost(kisa_msg, renk)


    # bulut: esleme kodu (cyd.nuvaka.com/devices > Cihaz ekle) ------------
    def _e_bulut(self):
        d = self.d
        w, h = d.width, d.height
        y = BAR_H + 4
        yaz_orta(d, 'cyd.nuvaka.com/devices', w // 2, y, SOLUK, ZEMIN)
        yaz_orta(d, '"Cihaz ekle" kodunu gir', w // 2, y + 12, SOLUK, ZEMIN)
        self._bl_kutu()
        y += 58
        kol, sat = 3, 4
        tw = (w - 16) // kol
        th = (h - y - 6) // sat
        tuslar = ('1', '2', '3', '4', '5', '6', '7', '8', '9', 'sil', '0', 'Esle')
        for i, t in enumerate(tuslar):
            x = 6 + (i % kol) * (tw + 2)
            yy = y + (i // kol) * th
            renk = MERCAN if t == 'sil' else NANE if t == 'Esle' else SATIR
            yuvarlak(d, x, yy, tw, th - 3, renk)
            yaz_orta(d, t, x + tw // 2, yy + th // 2 - 6 if len(t) == 1 else
                     yy + th // 2 - 4, YAZI if renk == SATIR else ZEMIN, renk,
                     2 if len(t) == 1 else 1)
            self._dugme(x, yy, tw, th - 3,
                        'bl_sil' if t == 'sil' else 'bl_esle' if t == 'Esle'
                        else 'bl_tus', t)

    def _bl_kutu(self):
        d = self.d
        y = BAR_H + 28
        k = self.bl + '_' * (8 - len(self.bl))
        yuvarlak(d, 30, y, d.width - 60, 26, CIZGI)
        yaz_orta(d, k[:4] + ' ' + k[4:], d.width // 2, y + 5, YAZI, CIZGI, 2)

    def _bl_eylem(self, e, arg):
        if e == 'bl_tus':
            if len(self.bl) < 8:
                self.bl += arg
                self._bl_kutu()
        elif e == 'bl_sil':
            self.bl = self.bl[:-1]
            self._bl_kutu()
        elif e == 'bl_esle':
            if len(self.bl) != 8:
                self.tost('kod 8 haneli', MERCAN)
                return
            self._bekle_ekrani('Esleniyor...')
            try:
                import bulut
                bulut.esle(self.bl)
            except Exception as ex:
                self.mgr.system('bulut: esleme olmadi: %s' % ex)
                self.ciz()
                self.tost(kisa(str(ex), 38), MERCAN)
                return
            self.bl = ''
            self.mgr.system('bulut: kart hesaba eslendi (ekran)')
            self.ekran = 'ayarlar'
            self.sor('Eslendi', 'Kart hesabina baglandi. Yeniden baslatinca '
                     'buluta baglanir. Simdi yeniden baslatilsin mi?', 'reset')

    # atolye ------------------------------------------------------------
    # cyd.nuvaka.com Atolye'si: ara, listele, indir. Ag istegi bloke eder
    # (~2 sn, ekranda "Yukleniyor..."); cevap saklanir, yeniden cizim
    # tekrar cekmez. Modul (atolye.py) yalniz bu ekran acilinca yuklenir.
    _SIRA = (('new', 'yeni'), ('top', 'populer'), ('downloads', 'indirilen'))

    def _at_getir(self):
        import atolye
        a = self.at
        self._bekle_ekrani('Yukleniyor...')
        try:
            a['veri'] = atolye.ara(a['q'], a['kart'], a['sira'], a['sayfa'],
                                   kat=a['kat'])
            a['hata'] = None
            a['durum'] = _cihazda((a['veri'] or {}).get('items') or [])
        except Exception as e:
            a['veri'] = None
            a['hata'] = str(e) or type(e).__name__
            self.mgr.system('Atolye: liste alinamadi: %s' % a['hata'])
        gc.collect()
        self.ciz()

    def _e_atolye(self):
        m = self.at['mod']
        if m == 'klavye':
            return self._at_klavye()
        if m == 'detay':
            return self._at_detay()
        if m == 'filtre':
            return self._at_filtre()
        d = self.d
        w, h = d.width, d.height
        a = self.at
        # ust satir: arama, siralama, kart suzgeci
        y = BAR_H + 4
        ara = 'ara: ' + (ascii_yap(a['q']) if a['q'] else 'tumu')
        bw = w - 156
        yuvarlak(d, 6, y, bw, 26, CIZGI)
        d.text(kisa(ara, bw // 8 - 1), 12, y + 9, YAZI, CIZGI)
        self._dugme(6, y, bw, 26, 'at_ara', None)
        sira = dict(self._SIRA)[a['sira']]
        yuvarlak(d, w - 146, y, 82, 26, LAVANTA)
        yaz_orta(d, sira, w - 105, y + 9, ZEMIN, LAVANTA)
        self._dugme(w - 146, y, 82, 26, 'at_sira', None)
        # suz: secili kategori (yoksa kart) gorunur; filtre ekranini acar
        etk = dict(self._KATLAR).get(a['kat']) if a['kat'] else \
            dict(self._KARTLAR).get(a['kart'], 'suz')
        yuvarlak(d, w - 58, y, 52, 26, KEHRIBAR)
        yaz_orta(d, kisa(etk, 6), w - 32, y + 9, ZEMIN, KEHRIBAR)
        self._dugme(w - 58, y, 52, 26, 'at_suz', None)
        y += 32
        if a['hata']:
            yaz_orta(d, 'Atolye\'ye ulasilamadi', w // 2, y + 30, MERCAN, ZEMIN)
            for i, sat in enumerate(sar(ascii_yap(a['hata']), w // 8 - 2, 2)):
                yaz_orta(d, sat, w // 2, y + 50 + i * 12, SOLUK, ZEMIN)
            yuvarlak(d, w // 2 - 60, y + 90, 120, 30, NANE)
            yaz_orta(d, 'Tekrar dene', w // 2, y + 101, ZEMIN, NANE)
            self._dugme(w // 2 - 60, y + 90, 120, 30, 'at_tekrar', None)
            return
        v = a['veri'] or {}
        ogeler = v.get('items') or []
        if not ogeler:
            yaz_orta(d, 'Sonuc yok', w // 2, y + 40, YAZI, ZEMIN, 2)
            return
        for o in ogeler[:4]:
            d.fill_rect(0, y, w, SATIR_H - 2, SATIR)
            d.text(kisa(ascii_yap(o.get('title', '')), (w - 70) // 8), 10, y + 6,
                   YAZI, SATIR)
            yazar = (o.get('author') or {}).get('name') or ''
            alt = '%d dosya  %s' % (o.get('files', 0), ascii_yap(yazar))
            d.text(kisa(alt, (w - 70) // 8), 10, y + 19, SOLUK, SATIR)
            dr = (a.get('durum') or {}).get(o.get('slug'))
            if dr:                          # karttaki icerikle karsilastirildi
                sag, renk = ('var', NANE) if dr == 'var' else ('farkli', KEHRIBAR)
            else:
                sag, renk = '%dx' % o.get('downloads', 0), SOLUK
            d.text(sag, w - len(sag) * 8 - 10, y + 12, renk, SATIR)
            self._dugme(0, y, w, SATIR_H, 'at_ac', o.get('slug'))
            y += SATIR_H
        toplam = v.get('total', 0)
        sayfa_sayisi = max(1, (toplam + 3) // 4)
        yy = h - 34
        yaz_orta(d, '%d/%d' % (a['sayfa'], sayfa_sayisi), w // 2, yy + 11, SOLUK,
                 ZEMIN)
        if a['sayfa'] > 1:
            yuvarlak(d, 8, yy, 84, 28, CIZGI)
            d.text('< once', 18, yy + 10, YAZI, CIZGI)
            self._dugme(0, yy - 4, 100, 34, 'at_sayfa', -1)
        if a['sayfa'] < sayfa_sayisi:
            yuvarlak(d, w - 92, yy, 84, 28, CIZGI)
            d.text('sonra >', w - 84, yy + 10, YAZI, CIZGI)
            self._dugme(w - 100, yy - 4, 100, 34, 'at_sayfa', 1)

    def _at_detay(self):
        d = self.d
        w, h = d.width, d.height
        p = self.at['detay'] or {}
        y = BAR_H + 6
        for sat in sar(ascii_yap(p.get('title', '')), w // 8 - 2, 2):
            d.text(sat, 10, y, YAZI, ZEMIN)
            y += 12
        yazar = (p.get('author') or {}).get('name') or 'anonim'
        dr = (self.at.get('durum') or {}).get(p.get('slug'))
        d.text(kisa('%s  %dx indirildi' % (ascii_yap(yazar), p.get('downloads', 0)),
                    w // 8 - 2), 10, y + 2, SOLUK, ZEMIN)
        if dr:
            yazi = 'cihazda var' if dr == 'var' else 'cihazda farkli surum'
            d.text(yazi, w - len(yazi) * 8 - 10, y + 2,
                   NANE if dr == 'var' else KEHRIBAR, ZEMIN)
        y += 18
        for sat in sar(ascii_yap(p.get('description') or ''), w // 8 - 2, 4):
            d.text(sat, 10, y, SOLUK, ZEMIN)
            y += 11
        y += 4
        dosyalar = p.get('files') or []
        for f in dosyalar[:4]:
            d.text(kisa('- %s (%d B)' % (ascii_yap(f.get('name', '')),
                                          f.get('size', 0)), w // 8 - 2),
                   10, y, NANE, ZEMIN)
            y += 11
        yy = h - 36
        if len([f for f in dosyalar if f.get('name', '').endswith('.py')]) == 1:
            bw = (w - 30) // 2
            yuvarlak(d, 10, yy, bw, 30, NANE)
            yaz_orta(d, 'Indir', 10 + bw // 2, yy + 11, ZEMIN, NANE)
            self._dugme(10, yy, bw, 30, 'at_indir', False)
            yuvarlak(d, 20 + bw, yy, bw, 30, KEHRIBAR)
            yaz_orta(d, 'Indir+calistir', 20 + bw + bw // 2, yy + 11, ZEMIN,
                     KEHRIBAR)
            self._dugme(20 + bw, yy, bw, 30, 'at_indir', True)
        else:
            yuvarlak(d, w // 2 - 70, yy, 140, 30, NANE)
            yaz_orta(d, 'Indir (%d dosya)' % len(dosyalar), w // 2, yy + 11,
                     ZEMIN, NANE)
            self._dugme(w // 2 - 70, yy, 140, 30, 'at_indir', False)

    _KARTLAR = (('', 'Tumu'), ('cyd', 'CYD'), ('nodemcu', '8266'),
                ('oled', 'OLED'))
    _KATLAR = (('', 'Tumu'), ('led', 'LED'), ('sicaklik', 'Sicaklik'),
               ('isik', 'Isik'), ('hareket', 'Hareket'), ('ekran', 'Ekran'),
               ('dokunmatik', 'Dokunmatik'), ('buton', 'Buton'),
               ('ag', 'Ag/HTTP'), ('ble', 'BLE'), ('ses', 'Ses'),
               ('motor', 'Motor/role'), ('depolama', 'SD'),
               ('haberlesme', 'I2C/SPI'), ('oyun', 'Oyun'), ('arac', 'Arac'),
               ('egitim', 'Egitim'))

    def _at_cip(self, tur, deger):
        """Filtre ekraninda tek cipi ciz (secim degisince yalniz o ikisi)."""
        x, y, w, h, yazi = self.at['cipler'][(tur, deger)]
        secili = self.at['f_' + tur] == deger
        renk = KEHRIBAR if secili else SATIR
        yuvarlak(self.d, x, y, w, h, renk)
        yaz_orta(self.d, yazi, x + w // 2, y + h // 2 - 4,
                 ZEMIN if secili else YAZI, renk)

    def _at_filtre(self):
        d = self.d
        w, h = d.width, d.height
        a = self.at
        a['cipler'] = {}
        y = BAR_H + 4
        cw = (w - 8) // 4
        for i, (k, ad) in enumerate(self._KARTLAR):
            a['cipler'][('kart', k)] = (4 + i * cw, y, cw - 4, 24, ad)
        y += 30
        kol = 3 if w > h else 2
        cw = (w - 8) // kol
        satir = (len(self._KATLAR) + kol - 1) // kol
        ch = min(26, (h - y - 40) // satir)
        for i, (k, ad) in enumerate(self._KATLAR):
            a['cipler'][('kat', k)] = (4 + (i % kol) * cw, y + (i // kol) * ch,
                                       cw - 4, ch - 3, ad)
        for (tur, deger), (x, yy, cw2, ch2, _) in a['cipler'].items():
            self._at_cip(tur, deger)
            self._dugme(x, yy, cw2, ch2, 'at_sec', (tur, deger))
        yy = h - 34
        yuvarlak(d, w // 2 - 70, yy, 140, 30, NANE)
        yaz_orta(d, 'Goster', w // 2, yy + 11, ZEMIN, NANE)
        self._dugme(w // 2 - 70, yy, 140, 30, 'at_uygula', None)

    _KLAVYE = ('1234567890', 'qwertyuiop', 'asdfghjkl', 'zxcvbnm')

    def _at_klavye(self):
        d = self.d
        w, h = d.width, d.height
        self._at_kutu()
        y = BAR_H + 36
        tw = (w - 4) // 10
        th = (h - y - 40) // 4
        for i, sira in enumerate(self._KLAVYE):
            x = 2 + (10 - len(sira)) * tw // 2
            for c in sira:
                yuvarlak(d, x + 1, y + 1, tw - 2, th - 2, SATIR)
                d.text(c, x + tw // 2 - 4, y + th // 2 - 4, YAZI, SATIR)
                self._dugme(x, y, tw, th, 'at_tus', c)
                x += tw
            y += th
        y += 2
        bw = (w - 16) // 3
        for i, (yazi, eylem, renk) in enumerate((('sil', 'at_sil', MERCAN),
                                                 ('bosluk', 'at_bosluk', CIZGI),
                                                 ('Ara', 'at_tamam', NANE))):
            x = 4 + i * (bw + 4)
            yuvarlak(d, x, y, bw, 32, renk)
            yaz_orta(d, yazi, x + bw // 2, y + 12, ZEMIN if renk != CIZGI else YAZI,
                     renk)
            self._dugme(x, y, bw, 32, eylem, None)

    def _at_kutu(self):
        """Klavyedeki yazi kutusu: tusa basinca yalniz bu yenilenir."""
        d = self.d
        y = BAR_H + 4
        yuvarlak(d, 6, y, d.width - 12, 26, CIZGI)
        d.text(kisa(self.at.get('yaz', '') + '_', d.width // 8 - 3), 12, y + 9,
               YAZI, CIZGI)

    def _at_hata(self, ne, ex):
        self.mgr.system('Atolye: %s basarisiz: %s' % (ne, ex))
        self.tost('%s: %s' % (ne, ex), MERCAN)

    def _at_eylem(self, e, arg):
        a = self.at
        if e == 'at_ara':
            a['yaz'] = a['q']
            a['mod'] = 'klavye'
            self.ciz()
        elif e == 'at_tus':
            if len(a.get('yaz', '')) < 30:
                a['yaz'] = a.get('yaz', '') + arg
            self._at_kutu()
        elif e == 'at_bosluk':
            if len(a.get('yaz', '')) < 30:
                a['yaz'] = a.get('yaz', '') + ' '
            self._at_kutu()
        elif e == 'at_sil':
            a['yaz'] = a.get('yaz', '')[:-1]
            self._at_kutu()
        elif e == 'at_tamam':
            a['q'] = a.get('yaz', '').strip()
            a['sayfa'] = 1
            a['mod'] = 'liste'
            self._at_getir()
        elif e == 'at_sira':
            sira = [k for k, _ in self._SIRA]
            a['sira'] = sira[(sira.index(a['sira']) + 1) % len(sira)]
            a['sayfa'] = 1
            self._at_getir()
        elif e == 'at_suz':
            a['f_kart'] = a['kart']
            a['f_kat'] = a['kat']
            a['mod'] = 'filtre'
            self.ciz()
        elif e == 'at_sec':
            tur, deger = arg
            eski = a['f_' + tur]
            if eski != deger:
                a['f_' + tur] = deger
                self._at_cip(tur, eski)
                self._at_cip(tur, deger)
        elif e == 'at_uygula':
            a['kart'] = a['f_kart']
            a['kat'] = a['f_kat']
            a['sayfa'] = 1
            a['mod'] = 'liste'
            self._at_getir()
        elif e == 'at_sayfa':
            a['sayfa'] = max(1, a['sayfa'] + arg)
            self._at_getir()
        elif e == 'at_tekrar':
            self._at_getir()
        elif e == 'at_geri':
            a['mod'] = 'liste'
            self.ciz()
        elif e == 'at_ac':
            import atolye
            self._bekle_ekrani('Yukleniyor...')
            try:
                a['detay'] = atolye.proje(arg)
                a['detay'].setdefault('slug', arg)
                a['mod'] = 'detay'
                self.ciz()
            except Exception as ex:
                self.ciz()
                self._at_hata('acilamadi', ex)
        elif e == 'at_indir':
            self._at_indir(arg, sor=True)

    def _at_indir(self, calistir, sor=True):
        import store
        import os
        p = self.at['detay'] or {}
        dosyalar = p.get('files') or []
        var = []
        for f in dosyalar:
            try:
                os.stat(store.path(store.safe(f.get('name', ''))))
                var.append(f.get('name'))
            except Exception:
                pass
        if var and sor:
            self.sor('Ustune yazilsin mi?', '%s zaten var. Atolye\'deki surumle '
                     'degistirilsin mi?' % ', '.join(var), 'at_ustune', calistir)
            return
        import atolye
        yazilan = []
        for f in dosyalar:
            try:
                ad = store.safe(f.get('name', ''))
                self._bekle_ekrani('Indiriliyor ' + kisa(ad, 14))
                atolye.indir(p.get('slug'), f.get('id'), store.path(ad))
                yazilan.append(ad)
            except Exception as ex:
                self.ciz()
                self._at_hata('indirilemedi', ex)
                return
        gc.collect()
        try:                               # liste isareti: artik cihazda
            self.at['durum'][p.get('slug')] = 'var'
        except Exception:
            pass
        self.mgr.system('Atolye: %s indirildi (%s)' % (', '.join(yazilan),
                                                      p.get('slug')))
        py = [x for x in yazilan if x.endswith('.py')]
        if calistir and len(py) == 1:
            self.ekran = 'projeler'
            self._calistir(py[0])
            return
        self.ciz()
        self.tost('indirildi: %s' % kisa(', '.join(yazilan), 28), NANE)

    def birak(self, sessiz=False):
        """Kabuk kapaniyor: tamponlari birak, ekrana kisa bir not yaz
        (sessiz: ekran uykuda bosaltiliyor, isik kapali kalir, yazi yok)."""
        global _ibuf
        _ibuf = None
        # BOOT kesmesi kabugun bagli metodunu tutuyordu: pin -> metot -> Kabuk
        # nesnesi -> butun durumu. Kesme sokulmezse kapanan kabuk hic
        # toplanmiyordu (olculdu: kapatinca 0 KB donuyordu, acilista 8,4 KB).
        p = getattr(self, '_ev_pin', None)
        if p is not None:
            try:
                p.irq(handler=None)
            except Exception:
                pass
            self._ev_pin = None
        self.dugmeler = []
        self.liste = []
        self.at = None
        if sessiz:
            return
        d = self.d
        try:
            cyd.backlight(True)
            d.fill(ZEMIN)
            yaz_orta(d, 'Ekran kabugu kapali', d.width // 2, d.height // 2 - 12,
                     YAZI, ZEMIN)
            yaz_orta(d, 'web paneli > Ayarlar > Ac', d.width // 2,
                     d.height // 2 + 4, SOLUK, ZEMIN)
        except Exception:
            pass

    def _veda(self, mesaj):
        """Yeniden baslatma ekrani: acilis logosu (animasyonsuz, ~0.2 sn),
        altinda mesaj. Logo cizilemezse duz yazi."""
        try:
            acilis([mesaj], animasyon=False)
        except Exception:
            d = self.d
            d.fill(ZEMIN)
            yaz_orta(d, mesaj, d.width // 2, d.height // 2 - 8, YAZI, ZEMIN, 2)
        try:
            import logstore
            logstore.bosalt()
        except Exception:
            pass
        time.sleep_ms(400)

    def _ayar(self, ne):
        a = self.ayar
        if ne == 'parlaklik':
            p = _sonraki(_PARLAKLIK, a.get('parlaklik', 100))
            a.save(parlaklik=p)
            if p == 'oto':
                self.sonraki_isik = 0      # hemen olc
                self._oto_isik()
                self._oto_uygulanan = self._oto
            cyd.parlaklik(self._parlak())
        elif ne == 'uyku':
            a.save(ekran_uyku=_sonraki(_UYKU, a.get('ekran_uyku', 120)))
        elif ne == 'ses':
            a.save(tik_sesi=not a.get('tik_sesi', True))
        elif ne == 'yon':
            yeni = (self.d._rot + 1) & 3
            cyd.set_display(yeni, a.get('bgr', False))
            cyd.touch_yon(yeni)
            a.save(rotation=yeni)
        elif ne == 'cpu':
            a.save(cpu_freq=_sonraki(_CPU, a.get('cpu_freq', 240)))
            self._yeniden_sor('Islemci %d MHz' % a.get('cpu_freq'))
            return
        elif ne == 'wifi_pm':
            ac = not a.get('wifi_pm', False)
            a.save(wifi_pm=ac)
            try:                           # canli uygula
                import network
                w = network.WLAN(network.STA_IF)
                w.config(pm=w.PM_POWERSAVE if ac else w.PM_NONE)
                msg = 'WiFi tasarruf %s' % ('acik: akim duser' if ac
                                            else 'kapali')
            except Exception:
                msg = 'WiFi tasarruf: yeniden baslatinca'
            self.ciz()
            self.tost(msg, KEHRIBAR)
            return
        elif ne == 'usb_kopru':
            a.save(usb_kopru=not a.get('usb_kopru', True))
            self._yeniden_sor('USB koprusu %s' % ('acik' if a.get('usb_kopru')
                                                   else 'kapali (6 KB)'))
            return
        elif ne == 'log_satir':
            import jobs
            n = _sonraki((100, 40, 10), _log_satir())
            a.save(log_satir=n)
            jobs.MAX_LOG = n               # canli: sonraki satirda kirpilir
            self.ciz()
            self.tost('canli log %d satir (~%d KB)' % (n, n // 10), KEHRIBAR)
            return
        elif ne == 'kalici_log':
            import jobs
            ac = not a.get('kalici_log', True)
            a.save(kalici_log=ac)
            if not ac:
                try:
                    import logstore
                    logstore.bosalt()      # tampondakini kaybetme
                except Exception:
                    pass
            jobs.KALICI_LOG = ac
            self.ciz()
            self.tost('kalici log acik' if ac else
                      'kalici log kapali: solo ciktisi kaydedilmez', KEHRIBAR)
            return
        elif ne == 'kabuk':
            self.sor('Ekran kabugu kapansin mi?', 'Ekran projelere bos kalir, '
                     'RAM hemen geri doner. Geri acmak icin: web paneli > '
                     'Ayarlar > Ekran kabugu > Ac.', 'kabuk_kapat')
            return
        elif ne == 'depolama':
            import store
            if self.mgr.running_jobs():
                self.tost('once calisan projeleri durdur', MERCAN)
                return
            m = _sonraki(('otomatik', 'flash', 'sd'), store.mod())
            a.save(depolama=m)
            store.init()
            self.mgr.system('depolama: %s -> %s' % (m, store.not_()))
            self.ciz()
            self.tost(kisa(store.not_(), 38), LAVANTA)
            return
        elif ne == 'tasi':
            import store
            hedef = 'flash' if store.on_sd() else 'sd'
            if self.mgr.running_jobs():
                self.tost('once calisan projeleri durdur', MERCAN)
            elif hedef == 'sd' and not store.sd_var():
                self.tost('SD kart takili degil', MERCAN)
            else:
                self.sor('Projeleri tasi?', 'Tum projeler %s icine kopyalanip '
                         'dogrulanir, sonra eskileri silinir.'
                         % ('SD karta' if hedef == 'sd' else 'dahili flash'),
                         'tasi', hedef)
            return
        elif ne == 'web':
            srv = self.mgr.panel
            if not hasattr(srv, 'web_kapat'):
                self.tost('bu firmware desteklemiyor', MERCAN)
                return
            if srv.kapali:
                srv.web_ac()
                a.save(web=True)
                msg = 'web paneli acildi'
            else:
                srv.web_kapat()
                a.save(web=False)
                msg = 'web paneli kapandi (DRAM bosaldi)'
            self.mgr.system(msg)
            self.ciz()
            self.tost(msg, KEHRIBAR)
            return
        elif ne == 'wifi':
            if _wifi_acik():
                self.sor('WiFi kapatilsin mi?', 'Web paneline ve aga erisim '
                         'kesilir. Ekrandan yine acabilirsin.', 'wifi_kapat')
            else:
                self._wifi(True)
            return
        elif ne == 'ble':
            # Kapaliyken Bluetooth'un RAM'i acilista projelere veriliyor
            # (main.py _bt_birak); acmak/kapatmak yeniden baslatma ister.
            if a.get('ble', False):
                a.save(ble=False)
                self.sor('BLE kapatildi', 'Yeniden baslatinca ~38 KB RAM '
                         'projelere doner. Simdi yeniden baslatilsin mi?', 'reset')
                return
            import esp32
            bos = sum(r[1] for r in esp32.idf_heap_info(esp32.HEAP_DATA))
            if bos >= 44 * 1024:
                # RAM yeterli: uyari yok; yalniz yeniden baslatma zamani sorulur
                a.save(ble=True)
                self.sor('BLE acildi', 'Yeniden baslatinca etkin olur. Simdi '
                         'yeniden baslatilsin mi?', 'reset')
            else:
                self.sor('RAM yetmeyebilir', 'BLE ~30 KB dahili RAM ister, su an '
                         '%d KB bos. Yine de acilip kart yeniden baslasin mi? '
                         '(RAM acmak icin: web paneli > RAM artir)'
                         % (bos // 1024), 'ble_ac')
            return
        elif ne == 'solo_wifi':
            a.save(solo_wifi=not a.get('solo_wifi', True))
            self.ciz()
            self.tost('solo modda WiFi %s' % ('acik' if a.get('solo_wifi')
                      else 'kapali: BLE icin ~44 KB DRAM'), KEHRIBAR)
            return
        elif ne == 'reset':
            self.sor('Yeniden baslat?', 'Calisan projeler durur', 'reset')
            return
        elif ne == 'bulut':
            if not a.get('bulut_id', ''):
                self.bl = ''
                self.git('bulut')
            elif a.get('bulut', False):
                import sys
                b = sys.modules.get('bulut')
                if b and b._tek:
                    b._tek.durdur()
                a.save(bulut=False)
                self.mgr.system('bulut kapatildi (ekran)')
                self.ciz()
                self.tost('bulut kapandi', KEHRIBAR)
            else:
                a.save(bulut=True)
                self.sor('Bulut acildi', 'Yeniden baslatinca baglanir. Simdi '
                         'yeniden baslatilsin mi?', 'reset')
            return
        self.ciz()


# LDR (GPIO34, cyd.isik_mv) -> parlaklik. Buyudukce ortam KARANLIK.
# Kartta olculdu (15 Ara 2026): oda isigi ~75 mV, parmakla kapali ~130-138
# mV (parmagin ve kartin arkasindan isik sizar - 150 hic gorulmuyordu).
# 75 mV sensorun tabani: oda isigi ile fener ayirt edilemiyor.
_ISIK_AYDINLIK = 80
_ISIK_KARANLIK = 125
_OTO_MIN = 15


def _bulut_yazi():
    import settings
    if not settings.get('bulut_id', ''):
        return 'esle >'
    if not settings.get('bulut', False):
        return 'kapali'
    import sys
    b = sys.modules.get('bulut')
    t = b and b._tek
    return 'bagli' if t and t.bagli() else 'acik'


def _cihazda(ogeler):
    """Atolye listesindeki projeler bu kartta var mi: icerik ozetiyle
    (store.ozetler), ad degil. slug -> 'var' | 'farkli' (ayni ad, farkli
    icerik). Yalniz boyutu tutan dosyalar okunur."""
    import store
    boyut = set()
    for o in ogeler:
        for f in o.get('fileList') or ():
            if f.get('sha'):
                boyut.add(f.get('size'))
    if not boyut:
        return {}
    try:
        ozet = set(x[2] for x in store.ozetler(boyut))
        adlar = set(store.py_adlari())
    except Exception:
        return {}
    out = {}
    for o in ogeler:
        fl = o.get('fileList') or ()
        if not fl or not fl[0].get('sha'):
            continue
        if all(f.get('sha') in ozet for f in fl):
            out[o.get('slug')] = 'var'
        elif any(f.get('name') in adlar for f in fl):
            out[o.get('slug')] = 'farkli'
    return out


def oto_parlaklik(v):
    a, k = _ISIK_AYDINLIK, _ISIK_KARANLIK
    if v <= a:
        return 100
    if v >= k:
        return _OTO_MIN
    return 100 - (v - a) * (100 - _OTO_MIN) // (k - a)


def sar(metin, n, en_fazla=4):
    """Kelimeleri n karakterlik satirlara boler."""
    satirlar, sat = [], ''
    for k in str(metin).split():
        if sat and len(sat) + 1 + len(k) > n:
            satirlar.append(sat)
            sat = k
        else:
            sat = (sat + ' ' + k) if sat else k
    if sat:
        satirlar.append(sat)
    if len(satirlar) > en_fazla:
        satirlar = satirlar[:en_fazla]
        satirlar[-1] = kisa(satirlar[-1] + ' ...', n)
    return [kisa(x, n) for x in satirlar]


def acilis_ipucu(satir1, satir2):
    """Acilis ekraninin altina 'atlamak icin BOOT' uyarisi."""
    d = cyd.display()
    w, h = d.width, d.height
    d.fill_rect(0, h - 28, w, 28, _A_ZEMIN)
    yaz_orta(d, kisa(satir1, w // 8 - 1), w // 2, h - 26, _A_SOLUK, _A_ZEMIN)
    yaz_orta(d, satir2, w // 2, h - 13, KEHRIBAR, _A_ZEMIN)


def _thread_var():
    try:
        import runtime
        return runtime.HAS_THREADS
    except Exception:
        return True


def _web_kapali(mgr):
    return bool(getattr(mgr.panel, 'kapali', False))


def _wifi_acik():
    try:
        import netmgr
        return netmgr.status().get('mode') in ('sta', 'ap')
    except Exception:
        return False


def _log_satir():
    try:
        import jobs
        return jobs.MAX_LOG
    except Exception:
        return 100


def _ble_acik():
    """bluetooth hic yuklenmediyse BLE kapalidir - sormak icin yuklemiyoruz
    (yuklemek bile DRAM ister)."""
    import sys
    if 'bluetooth' not in sys.modules:
        return False
    try:
        return bool(sys.modules['bluetooth'].BLE().active())
    except Exception:
        return False


def _wifi_yazi():
    try:
        import netmgr
        m = netmgr.status().get('mode')
        return {'sta': 'bagli', 'ap': 'AP modu'}.get(m, 'kapali')
    except Exception:
        return '?'


def _depolama_yazi():
    try:
        import store
        return '%s (%s)' % (store.mod(), 'SD' if store.on_sd() else 'flash')
    except Exception:
        return '?'


def _tasi_yazi():
    try:
        import store
        return '-> flash' if store.on_sd() else '-> SD'
    except Exception:
        return ''


def _sonraki(liste, simdi):
    try:
        return liste[(liste.index(simdi) + 1) % len(liste)]
    except ValueError:
        return liste[0]


def _cpu_simdi():
    import machine
    return machine.freq() // 1000000

# CYD ekran kabugu: Bulut esleme ekrani.
# Kabuk acilisinda yuklenmez: bu ekran ilk acilinca Kabuk.__getattr__
# metotlari sinifa takar, ana ekrana donunce sokup modulu birakir
# (kabuk.py, _EK). Satirlar kabuk.py'den aynen tasindi.
from kabuk import (BAR_H, CIZGI, MERCAN, NANE, SATIR, SOLUK, YAZI, ZEMIN, kisa, yaz_orta, yuvarlak)



class Ek:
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

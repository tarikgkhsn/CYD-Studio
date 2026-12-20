# CYD ekran kabugu: Atolye arayuzu: liste, detay, suzgec, klavye, indirme.
# Kabuk acilisinda yuklenmez: bu ekran ilk acilinca Kabuk.__getattr__
# metotlari sinifa takar, ana ekrana donunce sokup modulu birakir
# (kabuk.py, _EK). Satirlar kabuk.py'den aynen tasindi.
import gc
from kabuk import (BAR_H, CIZGI, KEHRIBAR, LAVANTA, MERCAN, NANE, SATIR, SATIR_H, SOLUK, YAZI, ZEMIN, _TR, boyut, kisa, sar, yaz_orta, yuvarlak)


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


class Ek:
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

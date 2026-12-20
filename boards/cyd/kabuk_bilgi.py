# CYD ekran kabugu: Ag, Sistem ve Kayit ekranlari.
# Kabuk acilisinda yuklenmez: bu ekran ilk acilinca Kabuk.__getattr__
# metotlari sinifa takar, ana ekrana donunce sokup modulu birakir
# (kabuk.py, _EK). Satirlar kabuk.py'den aynen tasindi.
from kabuk import (BAR_H, CIZGI, KEHRIBAR, MERCAN, NANE, SOLUK, YAZI, ZEMIN, boyut, kisa, sure, yaz_orta, yuvarlak)



class Ek:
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

# CYD ekran kabugu: Ayarlar ekrani ve WiFi/BLE/depolama islemleri.
# Kabuk acilisinda yuklenmez: bu ekran ilk acilinca Kabuk.__getattr__
# metotlari sinifa takar, ana ekrana donunce sokup modulu birakir
# (kabuk.py, _EK). Satirlar kabuk.py'den aynen tasindi.
import cyd
from kabuk import (BAR_H, CIZGI, KEHRIBAR, LAVANTA, MERCAN, NANE, SATIR, SATIR_H, YAZI, kisa)

_PARLAKLIK = (25, 50, 75, 100, 'oto')
_UYKU = (30, 60, 120, 300, 0)       # saniye; 0 = kapali
_CPU = (80, 160, 240)
_YON = ('yatay', 'dikey', 'yatay ters', 'dikey ters')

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


class Ek:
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

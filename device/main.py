# main.py - CYD Studio: web-based project manager for the ESP32 CYD board.
#
# Everything here is defensive: if the screen, the SD card or the network
# fails we still want the REPL and, where possible, the web server.
import gc
import sys
import time
from micropython import const

BANNER = 'CYD Studio'


def _dram(tag):
    """Internal DRAM is the scarce resource here (BLE/TLS need it), so the
    boot log records where it goes."""
    try:
        import esp32
        free = sum(r[1] for r in esp32.idf_heap_info(esp32.HEAP_DATA))
        print('  [dram] %-22s %4d KB bos' % (tag, free // 1024))
        return free
    except ImportError:
        import gc
        gc.collect()
        print('  [ram]  %-22s %4d KB bos' % (tag, gc.mem_free() // 1024))
        return 0
    except Exception:
        return 0


def _kabuk_var():
    """Ekran kabugu olan kart mi (bugun sadece CYD). Kart haritasindan
    okunur; kabuk.py baska kartlara hic gitmez."""
    try:
        import cyd
        return bool(cyd.OZELLIKLER.get('kabuk'))
    except Exception:
        return False


def _splash(settings, ip, mode, where):
    """Boot screen. Each board draws it at a size that fits its panel -
    the CYD has 320x240, the OLED board only 128x64."""
    import cyd
    if _kabuk_var():
        import kabuk
        if mode == 'ap':
            alt = ['AP: %s  sifre: %s' % (settings.get('ap_ssid'),
                                          settings.get('ap_password')),
                   'http://192.168.4.1/']
        else:
            alt = ['http://%s/' % ip]
        t = _ACILIS_TAMPON[0]
        _ACILIS_TAMPON[0] = None
        return kabuk.acilis(alt + [where], tampon=t)
    if hasattr(cyd, 'bilgi'):
        cyd.logo()                     # kucuk ekran (OLED): logo, sonra bilgi
        return cyd.bilgi(_bilgi_satirlari(settings, ip, mode))
    satirlar = [BANNER]
    if mode == 'ap':
        satirlar.append('AP: ' + str(settings.get('ap_ssid')))
        satirlar.append('sifre: ' + str(settings.get('ap_password')))
        satirlar.append('192.168.4.1')
    else:
        satirlar.append('WiFi baglandi')
        satirlar.append(ip)
    satirlar.append(where)
    return cyd.splash(satirlar)


def _bilgi_satirlari(settings, ip, mode, mgr=None):
    """Kucuk ekranin durum satirlari (16 karakter). WiFi ayari yoksa kart
    kendi agini acar: o zaman agin adi, sifresi ve adresi yazilir."""
    import machine
    import runtime
    if mode == 'ap':
        s = ['AP ' + str(settings.get('ap_ssid') or 'CYD-Studio'),
             'Sifre ' + str(settings.get('ap_password') or 'cyd12345'),
             '192.168.4.1']
    elif mode == 'sta':
        s = [ip]
        try:
            import network
            w = network.WLAN(network.STA_IF)
            s.append('%s %ddBm' % (str(w.config('essid'))[:9],
                                   w.status('rssi')))
        except Exception:
            s.append('WiFi bagli')
    else:
        s = ['Ag yok']
    s.append('CPU %dMHz' % (machine.freq() // 1000000))
    s.append('RAM %dK DRAM %dK' % (gc.mem_free() // 1024,
                                     runtime.dram() // 1024))
    if mgr is not None and mode != 'ap':
        s.append('Calisan: %d proje' % len(mgr.running_jobs()))
    return s


def _bilgi_tazele(srv, mgr, settings, ip, mode):
    """Kucuk ekrandaki bilgileri ~10 sn'de bir yeniler (yalniz degistiyse
    cizer). Ekrani kullanan bir proje calisirken dokunmaz; o bitince bilgi
    ekrani geri gelir. Kabuklu kartta (CYD) ve splash kapaliyken yok."""
    if not hasattr(srv, 'bosta') or _kabuk_var() \
            or not settings.get('splash', True):
        return
    try:
        import cyd
        if not hasattr(cyd, 'bilgi'):
            return
    except Exception:
        return
    asil = srv.bosta
    son = [time.ticks_ms(), None]

    def bosta():
        now = time.ticks_ms()
        if time.ticks_diff(now, son[0]) > 10000:
            son[0] = now
            try:
                kullanan = getattr(cyd, 'EKRANI_KULLANAN', ())
                if not any(j.name in kullanan for j in mgr.running_jobs()):
                    import netmgr
                    st = getattr(netmgr, '_state', {})
                    s = _bilgi_satirlari(settings, st.get('ip', ip),
                                         st.get('mode', mode), mgr)
                    if s != son[1]:
                        son[1] = s
                        cyd.bilgi(s)
            except Exception as e:
                print('bilgi ekrani:', e)
                if 'OLED' in str(e):     # ekransiz kart: bilgi ekrani dongusunu birak
                    srv.bosta = asil
        if asil is not None:
            asil()
    srv.bosta = bosta


def _dosya_akit(srv):
    """Sade (ESP8266) sunucuda GET /api/file dosyayi RAM'e toptan okuyordu:
    4 KB'lik i2c_tara.py 'allocating 4352 bytes' verdi (23 Eyl 2026, 13 KB
    bos ama parcali), panel editore '[object Object]' yazdi. Sunucu
    firmware'e gomulu; yeniden derlemeden, dosyayi 512 B'lik parcalarla
    akitan _dosya() yoluna cevirir. WiFi ve USB koprusu ayni _route'tan
    gectigi icin ikisini de duzeltir. Tam sunucuda (_dosya yok) dokunmaz."""
    if not hasattr(srv, '_dosya'):
        return
    import os
    import store
    asil = srv._route

    def _route(conn, yontem, yol, q, govde):
        if yol == '/api/file':
            try:
                p = store.path(q.get('name', ''))
                os.stat(p)          # yoksa JSON hata (panel editore yazmasin)
            except Exception as e:
                return srv._err(conn, e)
            return srv._dosya(conn, p, 'text/plain; charset=utf-8')
        return asil(conn, yontem, yol, q, govde)
    srv._route = _route


# ------------------------------------------------------------ guvenli acilis
# Yildizli (acilista calisan) bir proje kilitlenir ya da karti resetlerse
# panel bir daha gelmez - karta yeniden kurulum gerekmesin diye uc kacis:
#   1. Acilis projeleri baslamadan BOOT'a bas -> bu acilista hicbiri calismaz
#   2. Solo modda proje calisirken BOOT'a bas -> panel moduna don
#   3. Ust uste 3 acilis 20 sn saglikli calisamadiysa -> kendiliginden guvenli
# Sayac RTC belleginde: yazilim reseti/watchdog/cokme ile artar, flash'i
# asindirmaz. Guc kesilince sifirlanir (o zaten temiz bir baslangic).
_BOOT_BASILDI = [False]
_ACILIS_TAMPON = [None]       # acilis logosu cizim alani (heap temizken)
_SAYAC_ESIK = const(3)
_SAGLAM_MS = const(20000)


def _boot_tusu(_p=None):
    _BOOT_BASILDI[0] = True


def _boot_tusu_kur():
    try:
        from machine import Pin
        p = Pin(0, Pin.IN, Pin.PULL_UP)
        p.irq(trigger=Pin.IRQ_FALLING, handler=_boot_tusu)
        return p
    except Exception:
        return None


def _sayac(yeni=None):
    """Ust uste saglıksiz acilis sayisi (RTC bellegi)."""
    try:
        import machine
        rtc = machine.RTC()
        if yeni is not None:
            rtc.memory(b'CYD' + bytes([min(255, yeni)]))
            return yeni
        m = rtc.memory()
        return m[3] if len(m) == 4 and m[:3] == b'CYD' else 0
    except Exception:
        return 0


def _ag_bekcisi(srv):
    """WiFi bekcisi: ~5 sn'de bir netmgr.bekci() (kopani yeniden baglar,
    olaylari /logs/ag.log'a yazar). Bos tur kancasina takilir; _saglam_say
    bundan SONRA takilmali ki kancayi geri verirken bunu korusun."""
    if not hasattr(srv, 'bosta'):
        return
    try:
        import netmgr
        if not hasattr(netmgr, 'bekci'):
            return
    except Exception:
        return
    asil = srv.bosta
    son = [time.ticks_ms()]

    def bosta():
        now = time.ticks_ms()
        if time.ticks_diff(now, son[0]) > 5000:
            son[0] = now
            try:
                netmgr.bekci()
            except Exception as e:
                print('ag bekcisi:', e)
        if asil is not None:
            asil()
    srv.bosta = bosta


def _bt_birak(mgr, settings):
    """Ilke: kapali ozellik RAM tutmaz. BLE ayari kapaliysa Bluetooth'un
    acilista ayirdigi dahili RAM ESP-IDF'e geri verilir ve ayni miktar
    Python yiginina eklenir. Geri alinamaz: BLE'yi acmak = ayari acip
    yeniden baslatmak (bu acilista 'bluetooth' modulu acik bir hata verir).
    Solo acilis buraya gelmez: solo projeler BLE kullanabilir."""
    if settings.get('ble', False):
        return
    try:
        import _bellek
    except ImportError:
        return                           # bu firmware'de yok
    try:
        k = _bellek.bt_birak()
        if k <= 0:
            return
        eklenen = 0
        # Kazanilani Python'a ver; tek parca olarak ne sigarsa. Thread ve TLS
        # payi (oncesindeki bos alan) yerinde kalir.
        b = min(k, _bellek.en_buyuk())
        if b >= 8192:
            eklenen = _bellek.heap_ekle(b - 1024)
        import sys

        class _BLEKapali:
            def __getattr__(self, ad):
                raise OSError('BLE kapali (RAM projelere verildi): Ayarlar > '
                              'BLE ac, sonra yeniden baslat')
        sys.modules['bluetooth'] = _BLEKapali()
        mgr.system('bluetooth kapali: %d KB geri alindi, %d KB Python RAM\'e '
                   'eklendi' % (k // 1024, eklenen // 1024))
    except Exception as e:
        mgr.system('bluetooth RAM birakilamadi: %s' % e)


def _kurulum_kodu(mgr, settings):
    """Tarayicidan kurulum (cyd.nuvaka.com/install) config.json'a 8 haneli
    esleme kodunu 'bulut_kod' olarak birakir: ilk acilista WiFi gelince kart
    hesaba kendisi baglanir. Kod tek kullanimlik (10 dk); basarili da olsa
    olmasa da silinir, bir sonraki acilis tekrar denemez."""
    kod = settings.get('bulut_kod', '')
    if not kod:
        return
    if not settings.get('bulut_id', ''):
        try:
            import netmgr
            for _ in range(5):                # TLS sertifikasi saate bakar
                if netmgr.saat_ayarla(sessiz=True):
                    break
                time.sleep(2)
            import bulut
            bulut.esle(kod)
            mgr.push('bulut', 'kart hesaba baglandi (kurulum kodu)')
        except Exception as e:
            mgr.push('bulut', '!!! kurulum kodu ile esleme olmadi: %s' % e)
    settings.save(bulut_kod='')


def _bulut_baslat(srv, mgr, mode):
    """Cihazlarim / uzaktan kontrol. Ayar kapaliysa ya da kart eslenmemisse
    bulut modulu HIC import edilmez (RAM sifir). Acikken bos tur kancasinda
    yoklanir; kendi is parcacigi yok."""
    if mode != 'sta' or not hasattr(srv, 'bosta'):
        return
    try:
        import settings
        _kurulum_kodu(mgr, settings)
        if not (settings.get('bulut', False) and settings.get('bulut_id', '')):
            return
        import bulut
        if bulut.baslat(mgr) is None:
            return
    except Exception as e:
        mgr.push('bulut', '!!! baslatilamadi: %s' % e)
        return
    asil = srv.bosta

    def bosta():
        b = bulut._tek
        if b is not None:
            b.tik()
        if asil is not None:
            asil()
    srv.bosta = bosta


def _ha_baslat(srv, mgr, mode):
    """Home Assistant (yerel MQTT, discovery). Kanca her zaman takilir ama
    ha modulunu import ETMEZ: yalniz yuklenmisse (ayar acik) tik() cagrilir.
    Panelden canli acilip kapanabilsin diye (server.py /api/ha)."""
    if mode != 'sta' or not hasattr(srv, 'bosta'):
        return
    try:
        import settings
        if settings.get('ha', False) and settings.get('ha_sunucu', ''):
            import ha
            ha.baslat(mgr)
    except Exception as e:
        mgr.push('ha', '!!! baslatilamadi: %s' % e)
    asil = srv.bosta

    def bosta():
        h = sys.modules.get('ha')
        if h is not None and h._tek is not None:
            h._tek.tik()
        if asil is not None:
            asil()
    srv.bosta = bosta


def _saglam_say(srv):
    """Sunucu 20 sn bostayken calisabildiyse acilis saglam: sayaci sifirla.
    Bos tur kancasina (kabuk varsa onunla birlikte) bir kerelik takilir."""
    if not hasattr(srv, 'bosta'):
        _sayac(0)
        return
    t0 = time.ticks_ms()
    asil = srv.bosta

    def bosta():
        if time.ticks_diff(time.ticks_ms(), t0) > _SAGLAM_MS:
            _sayac(0)
            srv.bosta = asil              # gorev bitti, kancadan cik
        if asil is not None:
            asil()
    srv.bosta = bosta


def _solo_saglam():
    """Solo: ana is parcacigi projede bloke, sayaci kucuk bir thread sifirlar
    (ESP32). Thread'siz kartta proje baslamadan sifirlanir."""
    try:
        import _thread

        def f():
            time.sleep_ms(_SAGLAM_MS)
            _sayac(0)
        _thread.stack_size(2048)
        _thread.start_new_thread(f, ())
    except Exception:
        _sayac(0)


def _panele_don(settings, neden):
    """Solo/yildizli acilistan cikis: bir kerelik guvenli acilisla reset."""
    print('panele donuluyor:', neden)
    try:
        settings.save(guvenli_once=True)
    except Exception:
        pass
    try:
        import logstore
        logstore.bosalt()
    except Exception:
        pass
    import machine
    time.sleep_ms(200)
    machine.reset()


def _yildizli_solo(settings):
    """Acilis listesinde solo modlu proje varsa adi (kurallar tek tane
    olmasina izin verir)."""
    try:
        from jobs import Manager
        for ad in settings.autostart_list():
            if Manager.mod_bul(ad) == 'solo':
                return ad
    except Exception:
        pass
    return None


def _boot():
    import settings
    import store
    from jobs import Manager

    print('\n=== %s ===' % BANNER)
    _dram('acilis')
    _boot_tusu_kur()
    try:
        import machine
        import netmgr
        neden = {1: 'guc', 2: 'harici', 3: 'yazilim', 4: 'watchdog',
                 5: 'derin uyku', 6: 'BROWNOUT'}.get(machine.reset_cause(),
                                                    machine.reset_cause())
        netmgr.gunluk('acilis (reset: %s)' % neden)
    except Exception:
        pass
    sayac = _sayac() + 1
    _sayac(sayac)
    guvenli = None
    if settings.get('guvenli_once', False):
        guvenli = 'istendi (BOOT)'
        try:
            settings.save(guvenli_once=False)
        except Exception:
            pass
    elif sayac > _SAYAC_ESIK:
        guvenli = '%d acilis ust uste saglam calisamadi' % (sayac - 1)
    if guvenli:
        _sayac(0)
        print('GUVENLI ACILIS:', guvenli, '- acilis projeleri ve solo atlaniyor')

    # Read and immediately clear the one-shot solo flag: whatever happens
    # next, the following boot brings the web panel back.
    solo = bool(settings.get('solo_once', False))
    solo_proje = settings.get('solo_proje') or ''
    if guvenli:
        solo = False
    elif not solo:
        # Yildizli solo proje: her acilista dogrudan solo baslar (ara reset
        # yok). Kilitlenirse cikis BOOT tusu / sayac.
        s = _yildizli_solo(settings)
        if s:
            solo = True
            solo_proje = s

    # Sunucuyu ag acilmadan ONCE import ediyoruz. ESP8266'da yigin 35 KB ve
    # WiFi kalkinca fena parcalaniyor; sonrasinda Server sinifi icin gereken
    # bitisik blok bulunamiyor (MemoryError). Taze yiginda sorunsuz yukleniyor.
    # Solo modda hic import etmiyoruz - orada sunucu zaten acilmayacak ve
    # ESP32'de ~59 KB dahili DRAM'i projeye birakmis oluyoruz.
    Server = None
    if not solo:
        try:
            gc.collect()
            from server import Server
            gc.collect()
            _dram('sunucu yuklendi')
        except MemoryError as e:
            print('sunucu yuklenemedi (RAM):', e)
    # Acilis logosunun cizim alani (~26 KB) simdi, heap temizken: WiFi ve
    # depolamadan sonra heap parcalaniyor, tek parca 26 KB bulunamiyordu.
    if settings.get('splash', True) and _kabuk_var():
        try:
            import kabuk
            _ACILIS_TAMPON[0] = kabuk.tampon_ayir()
        except MemoryError:
            _ACILIS_TAMPON[0] = None
    solo_wifi = bool(settings.get('solo_wifi', True))
    if settings.get('solo_once', False):
        try:
            settings.save(solo_once=False)
        except Exception as e:
            print('solo bayragi temizlenemedi:', e)
            solo = False

    # The display is NOT created here on purpose. Initialising SPI costs
    # internal DRAM, and that is the scarce resource a project needs for
    # BLE or TLS. cyd.display() builds it on first use instead. The SD
    # mount only touches VSPI, so the panel's HSPI stays free either way.

    # ---- storage ------------------------------------------------------
    try:
        base = store.init()
        where = 'SD kart' if store.on_sd() else 'dahili flash'
        print('projeler: %s (%s)' % (base, where))
    except Exception as e:
        print('depolama hatasi:', e)
        where = '?'
    _dram('depolama sonrasi')

    # ---- network ------------------------------------------------------
    # Bringing Wi-Fi up costs ~44 KB of internal DRAM. A solo project that
    # needs BLE cannot afford that, so it can ask for the radio to stay off.
    if solo and not solo_wifi:
        ip, mode = '0.0.0.0', 'kapali'
        print('ag: WiFi acilmadi (solo + BLE modu)')
    elif not solo and not settings.get('wifi', True):
        ip, mode = '0.0.0.0', 'kapali'
        print('ag: WiFi kapali (ayar: wifi=false)')
    else:
        try:
            import netmgr
            ip, mode = netmgr.up(timeout=15)
            print('ag: %s  ip: %s' % (mode, ip))
        except Exception as e:
            print('ag hatasi:', e)
            ip, mode = '0.0.0.0', 'off'
    _dram('wifi sonrasi')

    # ---- screen -------------------------------------------------------
    if settings.get('splash', True):
        try:
            _splash(settings, ip, mode, where)
        except Exception as e:
            print('splash hatasi:', e)
    _ACILIS_TAMPON[0] = None          # cizildi ya da cizilemedi: birak

    gc.collect()

    # ---- jobs + autostart ---------------------------------------------
    mgr = Manager()
    mgr.system('%s hazir - http://%s/' % (BANNER, ip))
    mgr.system('depolama: %s' % where)
    if not solo:
        _bt_birak(mgr, settings)
    # Solo modda SADECE solo icin secilen proje calisir. Acilis listesi
    # (yildizlananlar) normal modun isi; "Calistir" onu kirletmemeli.
    if guvenli:
        mgr.system('GUVENLI ACILIS (%s): acilis projeleri ve solo atlandi'
                   % guvenli)
        calisacak = []
    elif solo:
        calisacak = [solo_proje] if solo_proje else []
    else:
        calisacak = settings.autostart_list()
    # Son sans: projeler baslamadan 2 sn BOOT'a basilabilir (ekranda yazar).
    if calisacak:
        _son_sans(settings, calisacak)
        if _BOOT_BASILDI[0]:
            if solo:                   # sunucu yuklenmedi: panelli reset
                _panele_don(settings, 'BOOT')
            guvenli = 'BOOT'
            mgr.system('BOOT basildi: acilis projeleri atlandi')
            calisacak = []
    if solo:
        # Solo calisirken BOOT = panele don. Proje ana is parcacigini
        # tuttugu icin kesme planlanmis (soft) cagriyla gelir.
        try:
            from machine import Pin
            Pin(0, Pin.IN, Pin.PULL_UP).irq(
                trigger=Pin.IRQ_FALLING,
                handler=lambda _p: _panele_don(settings, 'BOOT (solo)'))
        except Exception:
            pass
        _solo_saglam()

    for name in calisacak:
        try:
            import os
            p = store.path(name)
            os.stat(p)
            print('otomatik baslat:', name)
            # Solo modda sunucu acilmayacagi icin projeyi ayri bir thread'e
            # koymanin anlami yok - hem ESP8266'da thread zaten yok. Dogrudan
            # calistirip bitmesini bekliyoruz; cikti kalici loga yaziliyor.
            if solo:
                mgr.start_blocking(name, p)
            else:
                mgr.start(name, p)
        except Exception as e:
            mgr.system('otomatik baslatma basarisiz (%s): %s' % (name, e))

    # ---- solo mode ----------------------------------------------------
    # No listening socket, so the project keeps the DRAM that lwIP would
    # otherwise take for good. Press RESET to get the panel back.
    if solo:
        print('SOLO MOD: web sunucusu acilmadi')
        mgr.system('SOLO MOD - panel kapali, bos DRAM projeye birakildi')
        try:
            import cyd
            mgr.system('bos DRAM: %d KB' % (cyd.dram() // 1024))
        except Exception:
            pass
        mgr.system('paneli geri getirmek icin BOOT tusuna bas')
        while True:
            time.sleep(5)
            if not mgr.running_jobs():
                mgr.system('calisan proje kalmadi - RESET at')
                time.sleep(25)

    # ---- web server ---------------------------------------------------
    _dram('isler sonrasi')
    if Server is None:
        print('sunucu yok - RAM yetmedi. REPL kullanilabilir.')
        while True:
            time.sleep(5)
    srv = Server(mgr, port=80)
    _dosya_akit(srv)
    if settings.get('web', True) or not hasattr(srv, 'kapali'):
        srv.listen()
    else:
        srv.kapali = True              # ekrandan/USB'den yonetim; soket yok
        print('web paneli kapali (ayar: web=false)')
    _dram('soket sonrasi')
    _kabuk_baslat(srv, mgr, guvenli)
    _bilgi_tazele(srv, mgr, settings, ip, mode)
    _ag_bekcisi(srv)
    _bulut_baslat(srv, mgr, mode)
    _ha_baslat(srv, mgr, mode)
    _saglam_say(srv)
    # Thread'siz kartta projeler sunucuyla ayni is parcaciginda kosar;
    # cyd.sleep() bu pompayla sunucuya tur verir. Thread'li kartta gereksiz.
    # Ustune zamanlayici kesicisi: cyd.sleep() cagirmayan sıkı dongu bile
    # paneli dusuremez, durdurmayi yoksayan proje bekci ile resetlenir.
    # USB koprusu: panel WiFi olmadan da kablodan (tools/usb_panel.py).
    # Dosya FS'te yoksa sessizce gecer. Thread'li kartta kendi is parcacigi;
    # thread'siz kartta tik() sunucu pompasina eklenir (her turda yoklar).
    usb_tik = None
    try:
        if not settings.get('usb_kopru', True):
            raise ImportError           # ayardan kapali: thread (6 KB DRAM) acilmaz
        import usbkopru
        if usbkopru.baslat(srv):
            print('usb kopru hazir: python tools/usb_panel.py <COM>')
        else:
            usb_tik = usbkopru.tik
    except ImportError:
        pass
    except Exception as e:
        print('usb kopru kurulamadi:', e)
    try:
        import runtime
        if not runtime.HAS_THREADS and hasattr(srv, 'tek_tur'):
            if usb_tik:
                def pompa(_t=srv.tek_tur, _u=usb_tik, _s=srv):
                    _u(_s)
                    return _t()
                print('usb kopru hazir (pompada): python tools/usb_panel.py <COM>')
            else:
                pompa = srv.tek_tur
            runtime.kesici_baslat(pompa, mgr.bekci_tik)
            print('kesici kayitli: proje calisirken panel acik kalir, '
                  'sıkı dongu de kesilir')
    except Exception as e:
        print('kesici kurulamadi:', e)
        try:
            runtime.pompa_kaydet(srv.tek_tur)
        except Exception:
            pass
    print('web arayuzu: http://%s/' % ip)
    print('=== hazir ===\n')
    while True:
        try:
            srv.serve_forever()
        except Exception as e:
            print('sunucu yeniden baslatiliyor:', e)
            try:
                if srv.sock:
                    srv.sock.close()
            except Exception:
                pass
            srv.sock = None
            time.sleep(1)


def _son_sans(settings, calisacak):
    """Acilis projeleri baslamadan 2 sn: ekrana 'atlamak icin BOOT' yazar
    (kabuklu kartta), BOOT bayragini bekler."""
    if _BOOT_BASILDI[0]:
        return
    print('acilis projeleri 2 sn icinde basliyor (atlamak icin BOOT): %s'
          % ', '.join(calisacak))
    if _kabuk_var() and settings.get('splash', True):
        try:
            import kabuk
            kabuk.acilis_ipucu('Acilis: %s' % ', '.join(calisacak),
                               'atlamak icin BOOT tusuna bas')
        except Exception:
            pass
    for _ in range(40):
        if _BOOT_BASILDI[0]:
            return
        time.sleep_ms(50)


def _kabuk_baslat(srv, mgr, guvenli=None):
    """CYD: dokunmatik ekran kabugu. Kendi is parcacigi yok - sunucunun
    bos turuna takilir (srv.bosta). 'splash' kapaliysa ekran projelere
    bos birakilir, kabuk da acilmaz."""
    import settings
    if not _kabuk_var():
        return
    if hasattr(srv, 'bosta'):
        # Kanca hep takili, kabuk mgr.kabuk'ta: panelden/ekrandan canli
        # acilip kapanir (server.kabuk_ac / kabuk_kapat), RAM aninda doner.
        mgr.kabuk = None
        mgr.kabuk_uyur = False
        mgr.kabuk_test = [False, False]
        import cyd
        from machine import Pin
        # Uykuda kabuk bellekte yok; uyandirici yalniz iki pin okur:
        # dokunmatigin PENIRQ'su (basiliyken 0) ve BOOT. ~7-8 KB geri doner.
        p_dok = Pin(cyd.TOUCH_IRQ, Pin.IN)
        p_boot = Pin(0, Pin.IN, Pin.PULL_UP)
        durum = [False, 0]             # [ekran projedeydi, sonraki deneme]

        def kabuk_tik():
            k = mgr.kabuk
            if k is not None:
                k.tik()
                if k.uyku == 2 and not k.gizli and not k.dokunuyor \
                        and mgr.kabuk is k:
                    import server
                    server.kabuk_uyut(mgr)
                return
            if not mgr.kabuk_uyur:
                return
            t = mgr.kabuk_test               # [dokun, boot]: testte pinsiz
            boot = p_boot.value() == 0 or t[1]
            dok = p_dok.value() == 0 or t[0]
            t[0] = t[1] = False
            # Ekrani tutan calisan proje: claim_display() ya da cyd.display()
            # ile cizen (kabugun _proje_ekrani ile ayni kural). Yalniz
            # display_owner() bakmak cyd.display() kullanan projeyi gormuyordu:
            # dokununca kabuk projenin ustune ciziyordu.
            ad = cyd.ekran_projesi()
            sahip = False
            if ad:
                j = mgr.jobs.get(ad)
                if j and j.running:
                    sahip = True
                else:
                    cyd.ekran_birak(ad)
            # proje ekrani birakinca da kabuk geri gelir (eskisi gibi)
            birakti = durum[0] and not sahip
            durum[0] = sahip
            if not (boot or birakti or (not sahip and dok)):
                return
            now = time.ticks_ms()
            if time.ticks_diff(now, durum[1]) < 0:
                return
            durum[1] = time.ticks_add(now, 2000)
            try:
                import server
                server.kabuk_uyandir(mgr, boot)
            except Exception as e:
                mgr.kabuk = None
                mgr.system('ekran kabugu uyanamadi: %s' % e)
        srv.bosta = kabuk_tik
        if settings.get('splash', True):
            try:
                import server
                server.kabuk_ac(mgr, guvenli)
                print('ekran kabugu hazir (BOOT tusu = ana ekran)')
            except Exception as e:
                print('kabuk acilamadi:', e)
        return
    if not settings.get('splash', True):
        return
    try:
        gc.collect()
        import kabuk
        k = kabuk.Kabuk(mgr)
    except Exception as e:
        print('kabuk acilamadi:', e)
        return
    # Eski (bosta kancasi olmayan) firmware: kucuk bir is parcacigi.
    # ~6 KB DRAM yer; firmware yenilenince yukaridaki yol kullanilir.
    try:
        import _thread

        def dongu():
            while True:
                try:
                    k.tik()
                except Exception as e:
                    mgr.system('!!! ekran kabugu kapatildi: %s' % e)
                    return
                time.sleep_ms(25)
        _thread.stack_size(6 * 1024)
        _thread.start_new_thread(dongu, ())
        print('ekran kabugu hazir (is parcacigi - firmware eski)')
    except Exception as e:
        print('kabuk is parcacigi acilamadi:', e)


def _usb_kopru_durdur():
    # USB koprusunun is parcacigi sys.stdin'i okur: main.py Ctrl-C ile durunca
    # calismaya devam ederse REPL'e giden baytlari yutar (mpremote ve
    # tarayicidan kurulum ham REPL'e giremiyordu, 19 Ara 2026).
    m = sys.modules.get('usbkopru')
    if m is not None and hasattr(m, 'durdur'):
        try:
            m.durdur()
        except Exception:
            pass


try:
    _boot()
except KeyboardInterrupt:
    _usb_kopru_durdur()
    raise
except Exception as e:
    _usb_kopru_durdur()
    sys.print_exception(e)
    print('\n!!! main.py durdu - REPL kullanilabilir')

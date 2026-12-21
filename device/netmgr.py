# netmgr.py - join the configured Wi-Fi, otherwise fall back to an access
# point so the board is always reachable from a browser.
import network
import time

import settings

_state = {'mode': 'off', 'ip': '0.0.0.0', 'ssid': ''}


def status():
    return dict(_state)


def scan():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    out = []
    seen = set()
    try:
        for net in wlan.scan():
            ssid = net[0].decode('utf-8', 'replace')
            if not ssid or ssid in seen:
                continue
            seen.add(ssid)
            out.append({'ssid': ssid, 'rssi': net[3], 'secure': net[4] != 0})
    except OSError:
        pass
    out.sort(key=lambda n: -n['rssi'])
    return out[:24]


def connect(timeout=15):
    cfg = settings.load()
    ssid = cfg.get('ssid') or ''
    if not ssid:
        return None
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)

    # Zayif beslemede WiFi vericisi anlik ~300 mA cekip gerilimi dusurur ve
    # kart brownout ile resetlenir. Verici gucunu kismak bu akimi belirgin
    # sekilde azaltir; menzil biraz duser ama kart ayakta kalir.
    tx = cfg.get('txpower')
    if tx:
        try:
            wlan.config(txpower=int(tx))
            print('wifi verici gucu: %s dBm' % tx)
        except (OSError, ValueError) as e:
            print('txpower ayarlanamadi:', e)

    # Modem power save: radyo dinlemedigi anlarda uykuya girer, ortalama
    # akimi belirgin dusurur. Gecikme birkac ms artar, panel icin onemsiz.
    if cfg.get('wifi_pm'):
        try:
            wlan.config(pm=network.WLAN.PM_POWERSAVE)
            print('wifi power save acik')
        except (OSError, ValueError, AttributeError) as e:
            print('power save ayarlanamadi:', e)

    try:
        wlan.config(dhcp_hostname=cfg.get('hostname') or 'cyd')
    except (OSError, ValueError):
        pass
    ip = cfg.get('ip') or ''
    if ip:
        gw = cfg.get('gateway') or ''
        mask = cfg.get('netmask') or '255.255.255.0'
        dns = cfg.get('dns') or gw or '8.8.8.8'
        try:
            wlan.ifconfig((ip, mask, gw, dns))
        except (OSError, ValueError) as e:
            print('statik ip ayarlanamadi:', e)
    pw = cfg.get('password') or ''
    for attempt in (1, 2):
        if wlan.isconnected():
            break
        _bagla(wlan, ssid, pw)
        deadline = time.ticks_add(time.ticks_ms(), int(timeout * 1000))
        while not wlan.isconnected():
            if time.ticks_diff(deadline, time.ticks_ms()) <= 0:
                break
            time.sleep_ms(200)
        if wlan.isconnected():
            break
        try:
            print('wifi denemesi %d basarisiz, durum=%s' % (attempt, wlan.status()))
        except Exception:
            print('wifi denemesi %d basarisiz' % attempt)
        try:
            wlan.disconnect()
        except OSError:
            pass
        time.sleep_ms(600)
    if not wlan.isconnected():
        wlan.active(False)
        return None
    ip = wlan.ifconfig()[0]
    _state.update(mode='sta', ip=ip, ssid=ssid)
    gunluk('baglandi: %s rssi=%s ap=%s' % (ip, _rssi(wlan), _state.get('ap', '?')))
    saat_ayarla(cfg)
    return ip


def saat_ayarla(cfg=None, sessiz=False):
    """Saati NTP'den al (UTC). TLS sertifika dogrulamasi tarihe bakar: saat
    2000'de kalirsa gecerli sertifika bile 'henuz gecerli degil' sayilir
    (olculdu, 15 Ara 2026). Basarisizsa acilisi durdurmaz."""
    cfg = cfg or settings.load()
    if not cfg.get('ntp', True):
        return False
    try:
        import ntptime
        ntptime.host = cfg.get('ntp_sunucu') or 'pool.ntp.org'
        ntptime.timeout = 2
        ntptime.settime()
        _ntp_tamam[0] = True
        gunluk('saat NTP ile ayarlandi')
        return True
    except Exception as e:
        if not sessiz:
            gunluk('NTP basarisiz: %s' % e)
        return False


# --------------------------------------------- en guclu erisim noktasi
# Ayni ag adini yayinlayan birden cok erisim noktasi olabilir (mesh,
# tekrarlayici). ESP32 ilk buldugu noktaya baglaniyordu; evde uzaktaki
# tekrarlayici (-67 dBm, kanal 11) kartin trafigini gecirmiyordu: bagli
# gorunup DNS/ping olmuyordu (olculdu, 15 Ara 2026). Tarayip en guclu
# BSSID'ye baglaniyoruz; trafik akmayan nokta bu oturumda "kotu" sayilir.
_kotu_ap = set()
_ap_bssid = [None]   # _state'e konmaz: /api/status JSON'unu bozar (ham bayt)


def _en_iyi_ap(wlan, ssid):
    try:
        aglar = wlan.scan()
    except Exception:
        return None
    aday = []
    for n in aglar:
        try:
            ad = n[0].decode('utf-8', 'replace')
        except Exception:
            continue
        if ad == ssid and bytes(n[1]) not in _kotu_ap:
            aday.append(n)
    if not aday:
        _kotu_ap.clear()        # hepsi kotu sayildiysa yeniden dene
        return None
    aday.sort(key=lambda n: -n[3])
    return aday[0]


def _bssid_yazi(b):
    return ':'.join('%02x' % x for x in b)


def _bagla(wlan, ssid, pw):
    n = _en_iyi_ap(wlan, ssid)
    try:
        if n is not None:
            _ap_bssid[0] = bytes(n[1])
            _state['ap'] = '%s kanal %d %d dBm' % (_bssid_yazi(n[1]), n[2], n[3])
            wlan.connect(ssid, pw, bssid=n[1])
        else:
            _ap_bssid[0] = None
            _state['ap'] = '?'
            wlan.connect(ssid, pw)
    except OSError as e:
        print('wifi connect hatasi:', e)


def start_ap():
    cfg = settings.load()
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    name = cfg.get('ap_ssid') or 'CYD-Studio'
    pw = cfg.get('ap_password') or 'cyd12345'
    try:
        if len(pw) >= 8:
            ap.config(essid=name, password=pw, authmode=network.AUTH_WPA_WPA2_PSK)
        else:
            ap.config(essid=name, authmode=network.AUTH_OPEN)
    except (OSError, ValueError):
        ap.config(essid=name)
    for _ in range(50):
        if ap.active():
            break
        time.sleep_ms(100)
    ip = ap.ifconfig()[0]
    _state.update(mode='ap', ip=ip, ssid=name)
    return ip


def _sanal():
    try:
        import cyd
        return bool(cyd.OZELLIKLER.get('sanal'))
    except Exception:
        return False


def lan_up(timeout=15):
    """Sanal kart (QEMU): WiFi yok, ag QEMU'nun sanal Ethernet'inden (OpenETH,
    firmware'de network.LAN'a eklenen dal: MDC/MDIO pinsiz DP83848). DHCP ile
    adres alir; QEMU'nun kullanici agi 10.0.2.x verir."""
    lan = network.LAN(phy_addr=1, phy_type=network.PHY_DP83848)
    lan.active(True)
    deadline = time.ticks_add(time.ticks_ms(), int(timeout * 1000))
    while not lan.isconnected() or lan.ifconfig()[0] == '0.0.0.0':
        if time.ticks_diff(deadline, time.ticks_ms()) <= 0:
            return None
        time.sleep_ms(200)
    ip = lan.ifconfig()[0]
    _state.update(mode='lan', ip=ip, ssid='sanal-eth')   # bekci yalniz 'sta'ya bakar
    gunluk('sanal Ethernet: %s' % ip)
    saat_ayarla()
    return ip


def up(timeout=15):
    """Try station mode, fall back to AP. Always returns an IP."""
    if _sanal():
        ip = lan_up(timeout)
        if ip:
            return ip, 'lan'
    ip = connect(timeout)
    if ip:
        return ip, 'sta'
    ip = start_ap()
    return ip, 'ap'


# ------------------------------------------------------ ag gunlugu + bekci
# Kart ara ara "bagli, IP'si var" gorunurken agdan dusuyordu: NTP/DNS hemen
# basarisiz, ping yok, kendiliginden toparlanmiyordu (15 Ara 2026). Seri
# portu acmak karti sifirladigi icin o anki durum okunamiyordu; bu yuzden
# olaylar zaman damgasiyla /logs/ag.log'a ANINDA yazilir (guc gitse de kalir)
# ve bekci kopan baglantiyi yeniden kurar.
_ntp_tamam = [False]
_ntp_hata = [0]
_son_ntp = [0]
_koptu_ms = [0]


def _zaman():
    t = time.localtime()
    if t[0] >= 2025:
        return '%04d-%02d-%02d %02d:%02d:%02d' % t[:6]
    return 'saat-yok+%ds' % (time.ticks_ms() // 1000)


def gunluk(msg):
    satir = '%s %s' % (_zaman(), msg)
    print('[ag]', satir)
    try:
        import logstore
        logstore.ekle('ag', satir)
        logstore.bosalt('ag')        # olay seyrek: hemen diske
    except Exception:
        pass


def _rssi(wlan):
    try:
        return wlan.status('rssi')
    except Exception:
        return None


def bekci():
    """Sunucunun bos turunda ~5 sn'de bir cagrilir (main._ag_bekcisi)."""
    if _state.get('mode') != 'sta':
        return
    cfg = settings.load()
    ssid = cfg.get('ssid') or ''
    if not ssid:
        return
    wlan = network.WLAN(network.STA_IF)
    now = time.ticks_ms()
    if not wlan.isconnected():
        if not _koptu_ms[0]:
            _koptu_ms[0] = now
            try:
                st = wlan.status()
            except Exception:
                st = '?'
            gunluk('WiFi koptu (durum=%s), yeniden baglaniliyor' % st)
        # 15 sn'de bir yeniden dene: yine en guclu (kotu sayilmayan) noktaya
        if time.ticks_diff(now, _son_ntp[0]) > 15000:
            _son_ntp[0] = now
            try:
                wlan.disconnect()
            except Exception:
                pass
            _bagla(wlan, ssid, cfg.get('password') or '')
            gunluk('baglaniliyor: %s' % _state.get('ap', '?'))
        return
    if _koptu_ms[0]:
        gunluk('yeniden baglandi: %s rssi=%s ap=%s (%d sn sonra)' % (
            wlan.ifconfig()[0], _rssi(wlan), _state.get('ap', '?'),
            time.ticks_diff(now, _koptu_ms[0]) // 1000))
        _koptu_ms[0] = 0
        _ntp_tamam[0] = False
    # Bagli gorunuyor: saat yoksa 30 sn'de bir NTP dene. Ust uste 3 hata =
    # trafik akmiyor; baglantiyi sokup yeniden kur. 'internetsiz' agda
    # (izole IoT agi, sanal kart) NTP/DNS hic calismaz: orada bu sinama
    # baglantiyi bosuna koparir, yapilmaz.
    if cfg.get('internetsiz'):
        return
    if not _ntp_tamam[0] and time.ticks_diff(now, _son_ntp[0]) > 30000:
        _son_ntp[0] = now
        if saat_ayarla(cfg, sessiz=True):
            _ntp_hata[0] = 0
        else:
            _ntp_hata[0] += 1
            if _ntp_hata[0] >= 3:
                if _ap_bssid[0]:
                    _kotu_ap.add(_ap_bssid[0])
                gunluk('bagli gorunuyor ama ag calismiyor (NTP/DNS x3), '
                       'bu nokta kotu sayildi: %s' % _state.get('ap', '?'))
                _ntp_hata[0] = 0
                try:
                    wlan.disconnect()
                except Exception:
                    pass

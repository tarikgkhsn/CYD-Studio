# ha.py - Home Assistant: evdeki MQTT broker'ina (Mosquitto vb.) baglanir,
# MQTT discovery ile kendini tanitir. Home Assistant'ta kendiliginden gorunur:
#   * her proje bir anahtar (switch): ac = baslat, kapat = durdur
#   * cyd.kaydet('sicaklik', 23.4) ile kaydedilen her olcum bir sensor
#   * bos RAM, calisma suresi, WiFi sinyali (tani sensorleri)
#
# Ayar 'ha' kapaliysa bu modul HIC yuklenmez (ilke: kapali ozellik RAM
# tutmaz). Acikken bulut gibi bos tur kancasindan yoklanir; kendi is
# parcacigi yok. Baglanti en cok 3 sn bekler: broker yoksa panel takilmaz,
# 5 sn'den 5 dk'ya uzayan aralikla yeniden dener.
import json
import time
import gc

ONEK = 'homeassistant'
_tek = None
_PROJE_EN_COK = 30


def _ayar():
    import settings
    return settings


class HA:
    def __init__(self, mgr):
        import network
        import binascii
        S = _ayar()
        self.mgr = mgr
        self.sunucu = S.get('ha_sunucu', '')
        self.port = int(S.get('ha_port', 1883) or 1883)
        self.kul = S.get('ha_kullanici', '') or None
        self.sifre = S.get('ha_sifre', '') or None
        w = network.WLAN(network.STA_IF)
        self.kimlik = 'cyd_' + binascii.hexlify(w.config('mac')).decode()
        self.ad = S.get('hostname', 'cyd') or 'cyd'
        self.kok = 'cydstudio/%s/' % self.kimlik
        try:
            ip = w.ifconfig()[0]
        except Exception:
            ip = ''
        try:
            import runtime
            o = runtime.ozellikler()
            model = 'ESP8266' if o.get('platform') == 'esp8266' else (
                'CYD' if o.get('touch') else 'ESP32')
        except Exception:
            model = 'ESP32'
        import sys
        self.cihaz = {'identifiers': [self.kimlik], 'name': self.ad,
                      'manufacturer': 'CYD Studio', 'model': model,
                      'sw_version': sys.version.split(';')[-1].strip()[:40]}
        if ip:
            self.cihaz['configuration_url'] = 'http://%s/' % ip
        self.c = None
        self.bitti = False
        self._sonraki = time.ticks_add(time.ticks_ms(), 3000)
        self._bekle = 5000
        self._son_bak = 0
        self._sistem_zaman = 0
        self._ilan = set()            # discovery'si gonderilmis olcumler
        self._proje_durum = {}        # proje -> son yayinlanan ON/OFF
        self.not_ = ''

    # ------------------------------------------------------------ yardimci
    def _yaz(self, msg):
        self.not_ = msg
        try:
            self.mgr.push('ha', msg)
        except Exception:
            pass

    def _yayin(self, konu, yuk, kalici=False):
        if not isinstance(yuk, (bytes, bytearray)):
            yuk = (yuk if isinstance(yuk, str) else json.dumps(yuk)).encode()
        self.c.publish(konu.encode(), yuk, kalici)

    def _ilan_et(self, tur, nesne, cfg):
        cfg['unique_id'] = '%s_%s' % (self.kimlik, nesne)
        cfg['object_id'] = '%s_%s' % (self.ad, nesne)
        cfg['device'] = self.cihaz
        cfg['availability_topic'] = self.kok + 'durum'
        self._yayin('%s/%s/%s/%s/config' % (ONEK, tur, self.kimlik, nesne), cfg, True)

    def _projeler(self):
        try:
            import store
            import os
            b = store.base()
            p = [e[0] for e in os.ilistdir(b) if e[1] != 0x4000 and e[0].endswith('.py')]
            p.sort()
            return p[:_PROJE_EN_COK]
        except Exception:
            return []

    @staticmethod
    def _nesne(ad):
        out = ''
        for c in ad.lower():
            out += c if ('a' <= c <= 'z' or '0' <= c <= '9') else '_'
        return out[:40]

    # ------------------------------------------------------------ baglanti
    def _baglan(self):
        from umqtt.simple import MQTTClient
        c = MQTTClient(self.kimlik, self.sunucu, port=self.port, user=self.kul,
                       password=self.sifre, keepalive=60)
        c.set_last_will(self.kok + 'durum', b'offline', retain=True)
        c.set_callback(self._geldi)
        c.connect(timeout=3)
        self.c = c
        self._yayin(self.kok + 'durum', 'online', True)
        c.subscribe((self.kok + 'proje/+/ayarla').encode())
        c.subscribe((ONEK + '/status').encode())
        self._hepsini_ilan_et()
        self._bekle = 5000
        self._yaz('bagli: %s:%d' % (self.sunucu, self.port))

    def _hepsini_ilan_et(self):
        self._ilan = set()
        self._proje_durum = {}
        k = self.kok
        for nesne, ad, deger, birim, cls in (
                ('ram', 'Bos RAM', 'ram', 'kB', None),
                ('calisma', 'Calisma suresi', 'calisma', 's', 'duration'),
                ('sinyal', 'WiFi sinyali', 'sinyal', 'dBm', 'signal_strength')):
            cfg = {'name': ad, 'state_topic': k + 'sistem',
                   'value_template': '{{ value_json.%s }}' % deger,
                   'unit_of_measurement': birim, 'entity_category': 'diagnostic',
                   'state_class': 'measurement'}
            if cls:
                cfg['device_class'] = cls
            self._ilan_et('sensor', nesne, cfg)
        for p in self._projeler():
            n = 'p_' + self._nesne(p[:-3])
            self._ilan_et('switch', n, {
                'name': p[:-3], 'icon': 'mdi:play-circle-outline',
                'command_topic': k + 'proje/%s/ayarla' % p,
                'state_topic': k + 'proje/%s' % p})
        self._sistem_zaman = 0

    def _kop(self, e):
        try:
            if self.c is not None:
                self.c.sock.close()
        except Exception:
            pass
        self.c = None
        self._yaz('baglanti yok: %s' % e)
        self._sonraki = time.ticks_add(time.ticks_ms(), self._bekle)
        self._bekle = min(self._bekle * 2, 300000)
        gc.collect()

    def _geldi(self, konu, mesaj):
        konu = konu.decode()
        if konu == ONEK + '/status':
            if mesaj == b'online':      # Home Assistant yeniden basladi
                self._hepsini_ilan_et()
            return
        if not konu.endswith('/ayarla'):
            return
        p = konu[len(self.kok) + 6:-7]   # 'proje/<p>/ayarla'
        try:
            import store
            p = store.safe(p)
            if mesaj == b'ON':
                if self.mgr.mod_bul(p) == 'solo':
                    raise ValueError('solo proje uzaktan baslamaz')
                self.mgr.start(p, store.path(p))
            elif mesaj == b'OFF':
                self.mgr.stop(p)
        except Exception as e:
            self._yaz('%s: %s' % (p, e))
        self._proje_durum.pop(p, None)   # durum bir sonraki turda yayinlanir

    # ------------------------------------------------------------ tur
    def tik(self):
        if self.bitti:
            return
        simdi = time.ticks_ms()
        if time.ticks_diff(simdi, self._son_bak) < 100:
            return
        self._son_bak = simdi
        if self.c is None:
            if not self.sunucu or time.ticks_diff(simdi, self._sonraki) < 0:
                return
            try:
                self._baglan()
            except Exception as e:
                self._kop(e)
            return
        try:
            self.c.check_msg()
            import runtime
            yeni = runtime._olcum_yeni
            while yeni:
                ad, v = yeni.popitem()
                if ad not in self._ilan:
                    self._ilan_et('sensor', 'o_' + ad, {
                        'name': ad, 'state_topic': self.kok + 'olcum/' + ad,
                        'state_class': 'measurement'})
                    self._ilan.add(ad)
                self._yayin(self.kok + 'olcum/' + ad, str(v))
            if time.ticks_diff(simdi, self._sistem_zaman) > 30000 or not self._sistem_zaman:
                self._sistem_zaman = simdi
                self._sistem_yolla()
            else:
                self._projeleri_yolla(False)
        except Exception as e:
            self._kop(e)

    def _sistem_yolla(self):
        import network
        try:
            rssi = network.WLAN(network.STA_IF).status('rssi')
        except Exception:
            rssi = None
        gc.collect()
        try:
            import sysinfo
            sure = time.ticks_diff(time.ticks_ms(), sysinfo._BOOT_MS) // 1000
        except Exception:
            sure = None
        self._yayin(self.kok + 'sistem', {'ram': gc.mem_free() // 1024,
                                          'calisma': sure, 'sinyal': rssi})
        self._projeleri_yolla(True)

    def _projeleri_yolla(self, hepsi):
        calisan = set(j.name for j in self.mgr.running_jobs())
        for p in self._projeler():
            d = 'ON' if p in calisan else 'OFF'
            if hepsi or self._proje_durum.get(p) != d:
                self._proje_durum[p] = d
                self._yayin(self.kok + 'proje/%s' % p, d, True)

    def durdur(self):
        """Kapat ve modulu bellekten at (ilke: kapali ozellik RAM tutmaz)."""
        global _tek
        self.bitti = True
        if self.c is not None:
            try:
                self._yayin(self.kok + 'durum', 'offline', True)
                self.c.disconnect()
            except Exception:
                pass
        self.c = None
        _tek = None
        import sys
        sys.modules.pop('ha', None)
        # umqtt'yi projelerden biri kullanmiyorsa o da gitsin (kullanan varsa
        # nesnesi sinifi zaten tutar; modul tablosundan cikmasi zarar vermez)
        sys.modules.pop('umqtt.simple', None)
        sys.modules.pop('umqtt', None)
        gc.collect()


def baslat(mgr):
    """main.py: ayar acik ve broker adresi varsa; HA nesnesi doner."""
    global _tek
    S = _ayar()
    if not (S.get('ha', False) and S.get('ha_sunucu', '')):
        return None
    _tek = HA(mgr)
    return _tek


def durumu():
    S = _ayar()
    return {'acik': bool(S.get('ha', False)), 'sunucu': S.get('ha_sunucu', ''),
            'port': S.get('ha_port', 1883), 'kullanici': S.get('ha_kullanici', ''),
            'sifre_var': bool(S.get('ha_sifre', '')),
            'bagli': bool(_tek and _tek.c is not None), 'not': _tek.not_ if _tek else ''}

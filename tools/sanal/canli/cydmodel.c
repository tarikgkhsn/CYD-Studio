/*
 * Canli sanal kartin sik olaylari icin C modelleri (kart.py ctypes ile yukler).
 *
 * QEMU (lcgamboa PICSimLab ESP32) her SPI baytini ve her pin degisimini bir geri cagri olarak verir.
 * Bunlari Python'da islemek tam ekran bir cizim icin ~150 bin cagri demekti: ekran saniyelerce gecikiyor,
 * emulasyon da yavasliyordu. Burada: pin tablosu, ILI9341 (SPI), XPT2046 (yazilim SPI, bit bit),
 * UART halkasi. Seyrek olanlar (I2C, RMT) Python'a iletilir. Python durumu yoklar (kilitsiz; yarim kalan
 * bir cizim bir sonraki yoklamada tamamlanir).
 *
 * Derleme: gcc -O2 -shared -fPIC -o cydmodel.so cydmodel.c
 */
#include <stdint.h>
#include <string.h>
#include <pthread.h>
#include <time.h>

#define NPIN 40

typedef struct {
    void (*write_pin)(int, int);
    void (*dir_pin)(int, int);
    int (*i2c)(uint8_t, uint8_t, uint16_t);
    uint8_t (*spi)(uint8_t, uint16_t);
    void (*uart)(uint8_t, uint8_t);
    const short *pinmap;
    void (*rmt)(uint8_t, uint32_t, uint32_t);
} geri_t;

static void (*set_pin)(int, int);
static void (*set_pin_hizli)(int, int);   /* BQL'siz (yamali lcgamboa); yoksa set_pin */
static int (*py_i2c)(uint8_t, uint8_t, uint16_t);
static void (*py_rmt)(uint8_t, uint32_t, uint32_t);
static short pinmap[NPIN + 1];
static geri_t geri;

static volatile uint8_t pin[NPIN], yon[NPIN];
static volatile uint64_t degisen;       /* bit g: pin g degisti (ya da cikisa dondu) */

/* ---- UART0 halkasi ---- */
#define HALKA 65536
static uint8_t halka[HALKA];
static volatile uint32_t h_yaz, h_oku;

/* ---- ILI9341 ---- */
static int ili_var, ili_cs = 15, ili_dc = 2;
static uint8_t fb[320 * 240 * 2];
static volatile int madctl, ili_acik;
static int cmd, nargs, yaz, yarim = -1, x0, x1 = 319, y0, y1 = 239, cx, cy;
static uint8_t args[4];
static volatile int kx0 = 1 << 30, ky0 = 1 << 30, kx1 = -1, ky1 = -1;
static volatile uint32_t ili_bayt;

static inline int gen(void) { return (madctl & 0x20) ? 240 : 320; }   /* bu panelde MV kapali = 320x240 */
static inline int yuk(void) { return (madctl & 0x20) ? 320 : 240; }

static void kirli(int a, int b, int c, int d) {
    if (a < kx0) kx0 = a;
    if (b < ky0) ky0 = b;
    if (c > kx1) kx1 = c;
    if (d > ky1) ky1 = d;
}

static void ili(int dc, uint8_t b) {
    ili_bayt++;
    if (!dc) {
        cmd = b; nargs = 0; yarim = -1; yaz = (b == 0x2C);
        if (yaz) { cx = x0; cy = y0; kirli(x0, y0, x1, y1); }
        else if (b == 0x29) ili_acik = 1;
        else if (b == 0x28) ili_acik = 0;
        return;
    }
    if (yaz) {
        if (yarim < 0) { yarim = b; return; }
        int w = gen(), h = yuk();
        if (cx < w && cy < h) { int o = (cy * w + cx) * 2; fb[o] = (uint8_t)yarim; fb[o + 1] = b; }
        yarim = -1;
        if (++cx > x1) { cx = x0; cy++; }
        return;
    }
    if (nargs < 4) args[nargs] = b;
    nargs++;
    if (nargs == 4 && cmd == 0x2A) { x0 = args[0] << 8 | args[1]; x1 = args[2] << 8 | args[3]; }
    else if (nargs == 4 && cmd == 0x2B) { y0 = args[0] << 8 | args[1]; y1 = args[2] << 8 | args[3]; }
    else if (nargs == 1 && cmd == 0x36) { if ((madctl ^ b) & 0x20) kirli(0, 0, 319, 319); madctl = b; }
}

/* ---- XPT2046 (yazilim SPI) ---- */
static int dk_var, dk_sck = 25, dk_mosi = 32, dk_miso = 39, dk_cs = 33, dk_irq = 36;
static volatile int dk_basili, dk_hx, dk_hy;
static volatile uint32_t dk_okuma;   /* basiliyken X okumasi sayisi: tiklama karta ulasti mi */
static int dk_giris, dk_bit, dk_cikis, dk_cbit, dk_son;

static void miso(int v) { if (set_pin) set_pin(dk_miso + 1, v); }

static void dokunmatik(int g, int v) {
    if (g == dk_cs) { if (v) { dk_bit = 0; dk_giris = 0; dk_cbit = 0; } return; }
    if (g != dk_sck || pin[dk_cs]) return;
    if (v && !dk_son) {                                   /* yukselen kenar */
        dk_giris = (dk_giris << 1) | (pin[dk_mosi] & 1); dk_bit++;
        if (dk_bit == 8 && (dk_giris & 0x80)) {
            int k = (dk_giris >> 4) & 7, d = 0;
            if (k == 5) { d = dk_basili ? dk_hx : 0; if (dk_basili) dk_okuma++; }
            else if (k == 1) d = dk_basili ? dk_hy : 0;
            else if (k == 3) d = dk_basili ? 400 : 0;
            else if (k == 4) d = dk_basili ? 3000 : 4095;
            /* MicroPython SoftSPI MISO'yu yukselen kenardan sonra okur: veri 9. kenarda baslar */
            dk_cikis = (d & 0xFFF) << 3; dk_cbit = 16; dk_bit = 0; dk_giris = 0; miso(0);
        } else if (dk_cbit) {
            dk_cbit--; miso((dk_cikis >> dk_cbit) & 1);
        } else miso(0);
    }
    dk_son = v;
}

/* ---- DHT22 (tek tel) ----
 * Kart hatti >= 0.8 ms dusuk tutup birakinca sensor cevap verir: 80 us 0, 80 us 1, sonra 40 bit
 * (50 us 0 + 26 us / 70 us 1). Ayri bir is parcaciginda darbe uretmek (kilit ve zamanlama sapmasi) 10
 * okumanin ~2'sinde tutuyordu. Simdi seviye OKUMA ANINDA hesaplanir: kart GPIO_IN'i her okudugunda
 * lcgamboa okumadan hemen once ayni is parcaciginda 'sync' (dir_pin(-1)) cagiriyor; o an baslangictan
 * gecen sureye gore hattin seviyesi verilir. Kartin saati (esp_timer) gercek zamanla akar. */
#define DHT_EN 4
static int dht_n, dht_g[DHT_EN], dht_veri[DHT_EN][5];
static long long dht_dusuk[DHT_EN], dht_bas[DHT_EN];   /* dusuk basladi / cevap basladi (ns), 0: yok */
static int dht_sev[DHT_EN];
static int dht_t_dusuk = 50, dht_t0 = 26, dht_t1 = 70;   /* bit: dusuk, '0' yuksek, '1' yuksek (us) */
void cm_dht_zaman(int d, int s0, int s1) { dht_t_dusuk = d; dht_t0 = s0; dht_t1 = s1; }

static long long simdi_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000LL + t.tv_nsec; }
static void bekle_us(long long *t, int us) { *t += us * 1000LL; while (simdi_ns() < *t) ; }

/* Cevap baslangicindan us mikrosaniye sonra hattin seviyesi; -1: cevap bitti */
static int dht_seviye(int i, long long us) {
    if (us < 20) return 1;                    /* kart birakti, cekme direnci */
    us -= 20;
    if (us < 80) return 0;
    us -= 80;
    if (us < 80) return 1;
    us -= 80;
    int *v = dht_veri[i];
    for (int b = 0; b < 40; b++) {
        int bit = (v[b / 8] >> (7 - b % 8)) & 1, yuksek = bit ? dht_t1 : dht_t0;
        if (us < dht_t_dusuk) return 0;
        us -= dht_t_dusuk;
        if (us < yuksek) return 1;
        us -= yuksek;
    }
    if (us < 50) return 0;
    return -1;
}

void cm_dht(int gpio, int nem10, int sic10) {
    int i;
    for (i = 0; i < dht_n; i++) if (dht_g[i] == gpio) break;
    if (i == dht_n) { if (dht_n >= DHT_EN) return; dht_n++; dht_dusuk[i] = dht_bas[i] = 0; dht_sev[i] = 1; }
    dht_g[i] = gpio;
    int s = sic10 < 0 ? (0x8000 | -sic10) : sic10;
    int *v = dht_veri[i];
    v[0] = (nem10 >> 8) & 255; v[1] = nem10 & 255; v[2] = (s >> 8) & 255; v[3] = s & 255;
    v[4] = (v[0] + v[1] + v[2] + v[3]) & 255;
}
void cm_dht_sil(int gpio) {
    for (int i = 0; i < dht_n; i++) if (dht_g[i] == gpio) {
        dht_g[i] = dht_g[dht_n - 1]; memcpy(dht_veri[i], dht_veri[dht_n - 1], sizeof dht_veri[i]);
        dht_bas[i] = dht_bas[dht_n - 1]; dht_dusuk[i] = dht_dusuk[dht_n - 1]; dht_n--; return;
    }
}
static void dht_pin(int g, int v) {           /* kartin yazdigi seviye (write_pin) */
    for (int i = 0; i < dht_n; i++) {
        if (dht_g[i] != g) continue;
        long long n = simdi_ns();
        if (!v) { dht_dusuk[i] = n; dht_bas[i] = 0; }
        else if (dht_dusuk[i] && n - dht_dusuk[i] >= 800000LL) { dht_bas[i] = n; dht_dusuk[i] = 0; }
        return;
    }
}
static void dht_sync(void) {                  /* kart GPIO_IN'i okumak uzere: seviyeleri simdi ver */
    long long n = 0;
    for (int i = 0; i < dht_n; i++) {
        if (!dht_bas[i]) continue;
        if (!n) n = simdi_ns();
        int sv = dht_seviye(i, (n - dht_bas[i]) / 1000);
        if (sv < 0) { dht_bas[i] = 0; sv = 1; }
        if (sv != dht_sev[i]) { dht_sev[i] = sv; set_pin(dht_g[i] + 1, sv); }
    }
}

/* ---- HC-SR04 (ultrasonik): TRIG'in dusen kenarindan ~200 us sonra ECHO, mesafe * 58 us yuksek ---- */
static volatile int hc_trig = -1, hc_echo = -1, hc_us = 1740;
static volatile int hc_istek;
static pthread_t hc_thr; static int hc_thr_var;
static pthread_mutex_t hc_mx = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t hc_cv = PTHREAD_COND_INITIALIZER;
static void *hc_dongu(void *a) {
    (void)a;
    for (;;) {
        pthread_mutex_lock(&hc_mx);
        while (!hc_istek) pthread_cond_wait(&hc_cv, &hc_mx);
        hc_istek = 0;
        pthread_mutex_unlock(&hc_mx);
        void (*sp)(int, int) = set_pin_hizli ? set_pin_hizli : set_pin;
        int e = hc_echo + 1; long long t = simdi_ns();
        if (e <= 0) continue;
        bekle_us(&t, 200); sp(e, 1); bekle_us(&t, hc_us); sp(e, 0);
    }
    return 0;
}
void cm_hcsr04(int trig, int echo, int cm) {
    /* +110 us: emule kart darbenin basini ~110 us gec goruyor (olculdu: 30 cm -> 27-29.8 cm) */
    hc_trig = trig; hc_echo = echo; hc_us = cm * 58 + 110;
    if (!hc_thr_var) { hc_thr_var = 1; pthread_create(&hc_thr, 0, hc_dongu, 0); }
}
void cm_hcsr04_sil(void) { hc_trig = hc_echo = -1; }
static void hc_pin(int g, int v) {
    if (g == hc_trig && !v) { pthread_mutex_lock(&hc_mx); hc_istek = 1; pthread_cond_signal(&hc_cv); pthread_mutex_unlock(&hc_mx); }
}

/* ---- QEMU geri cagrilari ---- */
static void c_write_pin(int slot, int v) {
    int g = slot - 1;
    if (g < 0 || g >= NPIN) return;
    v = v ? 1 : 0;
    if (pin[g] == v) return;
    pin[g] = (uint8_t)v;
    degisen |= (1ULL << g);
    if (dk_var && (g == dk_sck || g == dk_cs)) dokunmatik(g, v);
    if (dht_n) dht_pin(g, v);
    if (hc_trig >= 0) hc_pin(g, v);
}

static void c_dir_pin(int slot, int v) {
    if (slot == -1) { if (dht_n) dht_sync(); return; }    /* lcgamboa: GPIO_IN okunmadan hemen once */
    int g = slot - 1;
    if (g < 0 || g >= NPIN) return;
    yon[g] = (uint8_t)v;
    if (v) degisen |= (1ULL << g);       /* cikisa donen pin: seviyesi degismese de bildir */
}

static uint8_t c_spi(uint8_t bus, uint16_t ev) {
    if (ev & 0xFF) return 0;             /* CS olayi: kartlar CS'i GPIO ile suruyor */
    if (bus == 0 && ili_var && pin[ili_cs] == 0) ili(pin[ili_dc], (uint8_t)(ev >> 8));
    return 0xFF;
}

static int c_i2c(uint8_t bus, uint8_t adr, uint16_t ev) { return py_i2c ? py_i2c(bus, adr, ev) : 1; }
static int uart_hepsi;   /* C3: UART'in id ozelligi 0 degil; hepsini konsol say */
static void c_uart(uint8_t u, uint8_t b) {
    if (u && !uart_hepsi) return;
    uint32_t y = h_yaz;
    if (y - h_oku >= HALKA) return;      /* dolu: dus (okuyucu yetismiyor) */
    halka[y % HALKA] = b; h_yaz = y + 1;
}
static void c_rmt(uint8_t c, uint32_t a, uint32_t b) { if (py_rmt) py_rmt(c, a, b); }

/* ---- Python arayuzu ---- */
void *cm_baslat(void *setpin, void *i2c, void *rmt) {
    set_pin = (void (*)(int, int))setpin;
    py_i2c = (int (*)(uint8_t, uint8_t, uint16_t))i2c;
    py_rmt = (void (*)(uint8_t, uint32_t, uint32_t))rmt;
    pinmap[0] = NPIN;
    for (int i = 0; i < NPIN; i++) pinmap[i + 1] = (short)i;
    geri.write_pin = c_write_pin; geri.dir_pin = c_dir_pin; geri.i2c = c_i2c; geri.spi = c_spi;
    geri.uart = c_uart; geri.pinmap = pinmap; geri.rmt = c_rmt;
    return &geri;
}
/* ESP32-C3: 22 GPIO (pinmap daha uzun olursa makine olmayan pine baglanmaya calisir) */
void cm_hizli(void *f) { set_pin_hizli = (void (*)(int, int))f; }
void *cm_pin_sayisi(int n) { pinmap[0] = (short)n; uart_hepsi = 1; return &geri; }
void cm_ili(int cs, int dc) { ili_var = 1; ili_cs = cs; ili_dc = dc; }
void cm_dokunmatik(int sck, int mosi, int miso_, int cs, int irq) {
    dk_var = 1; dk_sck = sck; dk_mosi = mosi; dk_miso = miso_; dk_cs = cs; dk_irq = irq;
}
uint32_t cm_dokun_okuma(void) { return dk_okuma; }
void cm_dokun(int hx, int hy, int basili) { dk_hx = hx; dk_hy = hy; dk_basili = basili; }
uint64_t cm_degisen(void) { uint64_t d = degisen; degisen &= ~d; return d; }
int cm_pin(int g) { return (g >= 0 && g < NPIN) ? pin[g] : 0; }
int cm_yon(int g) { return (g >= 0 && g < NPIN) ? yon[g] : 0; }
uint32_t cm_uart(uint8_t *buf, uint32_t n) {
    uint32_t i = 0, o = h_oku, y = h_yaz;
    while (o != y && i < n) buf[i++] = halka[o++ % HALKA];
    h_oku = o; return i;
}
uint8_t *cm_fb(void) { return fb; }
/* d: [madctl, acik, w, h, x0, y0, x1, y1, bayt]; kirli yoksa x1 = -1. Kirli alan sifirlanir. */
void cm_ekran(int *d, int hepsi) {
    int w = gen(), h = yuk();
    if (hepsi) kirli(0, 0, w - 1, h - 1);
    int a = kx0, b = ky0, c = kx1, e = ky1;
    kx0 = ky0 = 1 << 30; kx1 = ky1 = -1;
    /* Kirli alan yalniz RAMWR baslarken isaretleniyor: bir dolgu bu gonderimin ortasina denk gelirse
       gonderimden sonra yazilan kisim hic gitmiyordu (ekranda yarim kalan cizimler). Suren yazimin
       penceresini bir sonraki gonderim icin yeniden isaretle. */
    if (yaz) kirli(x0, y0, x1, y1);
    if (a < 0) a = 0;
    if (b < 0) b = 0;
    if (c > w - 1) c = w - 1;
    if (e > h - 1) e = h - 1;
    d[0] = madctl; d[1] = ili_acik; d[2] = w; d[3] = h; d[4] = a; d[5] = b; d[6] = c; d[7] = e; d[8] = (int)ili_bayt;
}
/* Kirli dikdortgeni tek parca olarak kopyala (satir satir). */
void cm_kopyala(uint8_t *out, int x0_, int y0_, int x1_, int y1_) {
    int w = gen(), n = (x1_ - x0_ + 1) * 2;
    for (int y = y0_; y <= y1_; y++) { memcpy(out, fb + (y * w + x0_) * 2, n); out += n; }
}
/* Dokunma donusumu icin: kirli alana dokunmadan yon ve boyut. */
void cm_ekran_bak(int *d) { d[0] = madctl; d[1] = ili_acik; d[2] = gen(); d[3] = yuk(); }

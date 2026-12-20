# ILI9341 driver for ESP32-2432S028R (CYD) - MicroPython
import framebuf
import _thread
from time import sleep_ms

try:
    import micropython

    @micropython.viper
    def _buyut(src: ptr16, w: int, h: int, dst: ptr16, s: int):
        # w x h RGB565 kaynagi s katina buyutur (makine kodu, ~1 ms/satir)
        dw = w * s
        for y in range(h):
            for x in range(w):
                v = src[y * w + x]
                b = (y * s) * dw + x * s
                for sy in range(s):
                    o = b + sy * dw
                    for sx in range(s):
                        dst[o + sx] = v
except Exception:                     # viper yoksa (simulator): Python
    def _buyut(src, w, h, dst, s):
        dw = w * s
        for y in range(h):
            for x in range(w):
                i = (y * w + x) * 2
                a, b2 = src[i], src[i + 1]
                o = ((y * s) * dw + x * s) * 2
                for sy in range(s):
                    k = o + sy * dw * 2
                    for sx in range(s):
                        dst[k] = a
                        dst[k + 1] = b2
                        k += 2


def _ters(c):
    # framebuf RGB565'i kucuk-endian saklar, ekran buyuk-endian ister
    return ((c & 0xFF) << 8) | (c >> 8)


_TAMPON = 2560                         # yazi tamponu: 20 harf x 8x8 x 2 bayt


def color565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


BLACK = 0x0000
WHITE = 0xFFFF
RED = 0xF800
GREEN = 0x07E0
BLUE = 0x001F
CYAN = 0x07FF
MAGENTA = 0xF81F
YELLOW = 0xFFE0
ORANGE = 0xFD20
PURPLE = 0x8010
GREY = 0x8410
NAVY = 0x000F

# MADCTL without the BGR bit - panels differ on whether they need it, so
# it is applied separately and can be flipped at runtime.
_MADCTL_BGR = 0x08
# This board's panel sits landscape natively: with MV clear you address it
# as 320x240, and setting MV turns it portrait - the opposite of a stock
# ILI9341 module. Measured on the hardware, not assumed.
_ROT = {
    0: (0x40, 320, 240),   # MX            - yatay
    1: (0x20, 240, 320),   # MV            - dikey
    2: (0x80, 320, 240),   # MY            - yatay ters
    3: (0xE0, 240, 320),   # MX | MY | MV  - dikey ters
}

_INIT = (
    (0xEF, b'\x03\x80\x02', 0),
    (0xCF, b'\x00\xC1\x30', 0),
    (0xED, b'\x64\x03\x12\x81', 0),
    (0xE8, b'\x85\x00\x78', 0),
    (0xCB, b'\x39\x2C\x00\x34\x02', 0),
    (0xF7, b'\x20', 0),
    (0xEA, b'\x00\x00', 0),
    (0xC0, b'\x23', 0),
    (0xC1, b'\x10', 0),
    (0xC5, b'\x3E\x28', 0),
    (0xC7, b'\x86', 0),
    (0x3A, b'\x55', 0),
    (0xB1, b'\x00\x18', 0),
    (0xB6, b'\x08\x82\x27', 0),
    (0xF2, b'\x00', 0),
    (0x26, b'\x01', 0),
    (0xE0, b'\x0F\x31\x2B\x0C\x0E\x08\x4E\xF1\x37\x07\x10\x03\x0E\x09\x00', 0),
    (0xE1, b'\x00\x0E\x14\x03\x11\x07\x31\xC1\x48\x08\x0F\x0C\x31\x36\x0F', 0),
    (0x11, None, 120),
    (0x29, None, 20),
)


class ILI9341:
    def __init__(self, spi, cs, dc, rst=None, bl=None, rotation=0, bgr=True):
        self.spi = spi
        self.cs = cs
        self.dc = dc
        self.rst = rst
        self.bl = bl
        cs.init(cs.OUT, value=1)
        dc.init(dc.OUT, value=0)
        if rst:
            rst.init(rst.OUT, value=1)
        if bl:
            bl.init(bl.OUT, value=1)
        self.bgr = bool(bgr)
        self._chunk = None        # yalniz Python yolu (C surucusu yoksa) kullanir
        self._chunk_renk = -1     # tampon hangi renkle dolu (tekrar doldurma)
        # Projects run concurrently; a window-then-data pair must not be
        # interleaved with another thread's drawing or the bus desyncs.
        self._lock = _thread.allocate_lock()
        # Uzaktan izleme (sitede "Ekrani goruntule", ekran_izle.py): liste
        # verilirse her cizim cagrisi buraya kisa bir kayit olarak eklenir;
        # piksel gitmez, site ayni cizimi kendi tuvalinde tekrarlar.
        # Kimse izlemezken None: maliyeti tek bir karsilastirma.
        self.kayit = None
        # Pencere komutlari icin hazir tamponlar: her cizimde bytes() yok
        self._k1 = bytearray(1)
        self._k4 = bytearray(4)
        # C surucusu (_ekran, firmware'de): varsa sicak yol onda; yoksa
        # (simulator, eski imaj) asagidaki Python kodu calisir.
        try:
            import _ekran
            self._c = _ekran.Ekran(spi, cs, dc)
            self._yazi = None
            self._kaynak = None
        except ImportError:
            self._c = None
            # C surucusu kendi 2 KB tamponunu kullanir; bu 1 KB yalniz burada
            # gerekli (olculdu 20 Ara 2026: ekran surucusu 3,6 -> 2,6 KB).
            self._chunk = bytearray(1024)
            self._yazi = bytearray(_TAMPON)
            self._kaynak = bytearray(_TAMPON // 4)
        self.reset()
        for cmd, data, delay in _INIT:
            self._cmd(cmd, data)
            if delay:
                sleep_ms(delay)
        self.rotation(rotation)

    # ---------------- low level ----------------
    def _cmd(self, c, data=None):
        self.dc(0)
        self.cs(0)
        self.spi.write(bytes([c]))
        if data is not None:
            self.dc(1)
            self.spi.write(data)
        self.cs(1)

    def _data(self, data):
        self.dc(1)
        self.cs(0)
        self.spi.write(data)
        self.cs(1)

    def reset(self):
        if self.rst:
            self.rst(0)
            sleep_ms(50)
            self.rst(1)
            sleep_ms(120)
        else:
            self._cmd(0x01)
            sleep_ms(120)

    def rotation(self, rot, bgr=None):
        if bgr is not None:
            self.bgr = bool(bgr)
        madctl, w, h = _ROT[rot & 3]
        if self.bgr:
            madctl |= _MADCTL_BGR
        self._rot = rot & 3
        self.width = w
        self.height = h
        if self.kayit is not None:
            self.kayit.append(('r', w, h))
        if self._c is not None:
            self._c.boyut(w, h)
        self._cmd(0x36, bytes([madctl]))
        return madctl

    def backlight(self, on):
        if self.bl:
            self.bl(1 if on else 0)

    def _window(self, x, y, w, h):
        # Tek CS penceresinde 3 komut; bellek ayirmaz.
        x2 = x + w - 1
        y2 = y + h - 1
        k1 = self._k1
        k4 = self._k4
        dc = self.dc
        wr = self.spi.write
        self.cs(0)
        dc(0)
        k1[0] = 0x2A
        wr(k1)
        dc(1)
        k4[0] = x >> 8
        k4[1] = x & 0xFF
        k4[2] = x2 >> 8
        k4[3] = x2 & 0xFF
        wr(k4)
        dc(0)
        k1[0] = 0x2B
        wr(k1)
        dc(1)
        k4[0] = y >> 8
        k4[1] = y & 0xFF
        k4[2] = y2 >> 8
        k4[3] = y2 & 0xFF
        wr(k4)
        dc(0)
        k1[0] = 0x2C
        wr(k1)
        self.cs(1)

    # ---------------- drawing ----------------
    def fill_rect(self, x, y, w, h, color):
        if self.kayit is not None:
            self.kayit.append(('f', int(x), int(y), int(w), int(h), color))
        if self._c is not None:
            with self._lock:
                self._c.fill_rect(int(x), int(y), int(w), int(h), color)
            return
        x = int(x)
        y = int(y)
        w = int(w)
        h = int(h)
        if x < 0:
            w += x
            x = 0
        if y < 0:
            h += y
            y = 0
        w = min(w, self.width - x)
        h = min(h, self.height - y)
        if w <= 0 or h <= 0:
            return
        hi = color >> 8
        lo = color & 0xFF
        with self._lock:
            self._window(x, y, w, h)
            buf = self._chunk
            if color != self._chunk_renk:
                # 512 turluk Python dongusu yerine ikiye katlayarak kopyala;
                # ayni renk tekrar gelirse (kabuk, kosesi yuvarlak kutular
                # cizerken cok sik) hic doldurma yok.
                mv = memoryview(buf)
                buf[0] = hi
                buf[1] = lo
                n = 2
                full = len(buf)
                while n < full:
                    k = min(n, full - n)
                    mv[n:n + k] = mv[0:k]
                    n += k
                self._chunk_renk = color
            total = w * h * 2
            full = len(buf)
            self.dc(1)
            self.cs(0)
            while total >= full:
                self.spi.write(buf)
                total -= full
            if total:
                self.spi.write(memoryview(buf)[:total])
            self.cs(1)

    def fill(self, color=BLACK):
        self.fill_rect(0, 0, self.width, self.height, color)

    clear = fill

    def pixel(self, x, y, color):
        if self.kayit is not None:
            self.kayit.append(('p', int(x), int(y), color))
        if self._c is not None:
            with self._lock:
                self._c.pixel(int(x), int(y), color)
            return
        x = int(x)
        y = int(y)
        if 0 <= x < self.width and 0 <= y < self.height:
            with self._lock:
                self._window(x, y, 1, 1)
                self._data(bytes((color >> 8, color & 0xFF)))

    def hline(self, x, y, w, color):
        self.fill_rect(x, y, w, 1, color)

    def vline(self, x, y, h, color):
        self.fill_rect(x, y, 1, h, color)

    def rect(self, x, y, w, h, color, fill=False):
        if fill:
            self.fill_rect(x, y, w, h, color)
            return
        self.hline(x, y, w, color)
        self.hline(x, y + h - 1, w, color)
        self.vline(x, y, h, color)
        self.vline(x + w - 1, y, h, color)

    def line(self, x0, y0, x1, y1, color):
        if self.kayit is not None:
            self.kayit.append(('l', int(x0), int(y0), int(x1), int(y1), color))
        if self._c is not None:
            with self._lock:
                self._c.line(int(x0), int(y0), int(x1), int(y1), color)
            return
        x0 = int(x0)
        y0 = int(y0)
        x1 = int(x1)
        y1 = int(y1)
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            self.pixel(x0, y0, color)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def circle(self, cx, cy, r, color, fill=False):
        cx = int(cx)
        cy = int(cy)
        x = int(r)
        y = 0
        err = 0
        while x >= y:
            if fill:
                self.hline(cx - x, cy + y, 2 * x + 1, color)
                self.hline(cx - x, cy - y, 2 * x + 1, color)
                self.hline(cx - y, cy + x, 2 * y + 1, color)
                self.hline(cx - y, cy - x, 2 * y + 1, color)
            else:
                for px, py in ((x, y), (y, x), (-y, x), (-x, y),
                               (-x, -y), (-y, -x), (y, -x), (x, -y)):
                    self.pixel(cx + px, cy + py, color)
            y += 1
            if err <= 0:
                err += 2 * y + 1
            else:
                x -= 1
                err += 2 * (y - x) + 1

    def text(self, s, x, y, color=WHITE, bg=BLACK, scale=1):
        """Yerlesik 8x8 yazi tipi, tam sayi buyutme. Sonraki bos x'i doner.
        Satir parca parca (en cok 20 harf) framebuf'a cizilir ve tek SPI
        paketiyle gider; harf basina Python dongusu yok (olculdu: 36 harf
        165 ms -> birkac ms)."""
        s = str(s)
        scale = max(1, int(scale))
        if self.kayit is not None:
            self.kayit.append(('t', s, int(x), int(y), color, bg, scale))
        if self._c is not None:
            with self._lock:
                return self._c.text(s, int(x), int(y), color, bg, scale)
        cw = 8 * scale
        cx = int(x)
        y = int(y)
        if y < 0 or y + cw > self.height:
            return cx
        # ekranin solunda/saginda kalan harfleri at
        bas = 0
        while bas < len(s) and cx < 0:
            cx += cw
            bas += 1
        sigar = (self.width - cx) // cw
        if sigar <= 0:
            return cx
        s = s[bas:bas + sigar]
        fg = _ters(color)
        bgc = _ters(bg)
        parca = max(1, 20 // (scale * scale))
        yazi = self._yazi
        kaynak = self._kaynak
        i = 0
        while i < len(s):
            p = s[i:i + parca]
            n = len(p)
            self._lock.acquire()
            if scale == 1:
                fb = framebuf.FrameBuffer(yazi, n * 8, 8, framebuf.RGB565)
                fb.fill(bgc)
                fb.text(p, 0, 0, fg)
                veri = memoryview(yazi)[:n * 128]
            else:
                gerek = n * 128 * scale * scale
                if len(kaynak) < n * 128:
                    kaynak = self._kaynak = bytearray(n * 128)
                if len(yazi) < gerek:
                    yazi = self._yazi = bytearray(gerek)
                fb = framebuf.FrameBuffer(kaynak, n * 8, 8, framebuf.RGB565)
                fb.fill(bgc)
                fb.text(p, 0, 0, fg)
                _buyut(kaynak, n * 8, 8, yazi, scale)
                veri = memoryview(yazi)[:gerek]
            try:
                self._window(cx, y, n * cw, cw)
                self._data(veri)
            finally:
                self._lock.release()
            cx += n * cw
            i += n
        return cx

    def yuvarlak(self, x, y, w, h, renk, zemin, kose):
        """Koseleri yuvarlak dolu kutu, 3 SPI islemi: ust kose satirlari tek
        blok (kose disi zemin renginde), orta tek dolgu, alt tek blok. Satir
        satir cizim 11 islemdi; her islemin ~2 ms sabit masrafi var."""
        if self.kayit is not None:
            self.kayit.append(('y', int(x), int(y), int(w), int(h), renk, zemin,
                               bytes(kose)))
        if self._c is not None:
            with self._lock:
                self._c.yuvarlak(int(x), int(y), int(w), int(h), renk, zemin,
                                 kose)
            return
        r = len(kose)
        x = int(x)
        y = int(y)
        w = int(w)
        h = int(h)
        if (w * r * 2 > len(self._yazi) or h < 2 * r or x < 0 or y < 0
                or x + w > self.width or y + h > self.height):
            self.fill_rect(x, y + r, w, h - 2 * r, renk)
            for i in range(r):
                k = kose[i]
                self.fill_rect(x + k, y + i, w - 2 * k, 1, renk)
                self.fill_rect(x + k, y + h - 1 - i, w - 2 * k, 1, renk)
            return
        self.fill_rect(x, y + r, w, h - 2 * r, renk)
        fr = _ters(renk)
        fz = _ters(zemin)
        with self._lock:
            buf = self._yazi
            fb = framebuf.FrameBuffer(buf, w, r, framebuf.RGB565)
            mv = memoryview(buf)[:w * r * 2]
            for ust in (True, False):
                fb.fill(fr)
                for i in range(r):
                    k = kose[i]
                    if k:
                        sy = i if ust else r - 1 - i
                        fb.hline(0, sy, k, fz)
                        fb.hline(w - k, sy, k, fz)
                self._window(x, y if ust else y + h - r, w, r)
                self._data(mv)

    def blit_akis(self, veri, x, y, w, h):
        """Flash'taki (gomulu) RGB565 veriyi 1 KB parcalarla basar. SPI DMA
        flash'tan okuyamaz; dogrudan blit gecici olarak tamamini DRAM'e
        kopyalamaya calisirdi. Parcalar ekranin kendi tamponundan gecer."""
        if self.kayit is not None:          # resim: izleyici bolgeyi okur
            self.kayit.append(('b', int(x), int(y), int(w), int(h)))
        if self._c is not None:
            with self._lock:
                self._c.blit(veri, int(x), int(y), int(w), int(h))
            return
        mv = memoryview(veri)
        n = w * h * 2
        buf = self._chunk
        k = len(buf)
        with self._lock:
            self._chunk_renk = -1          # tampon artik renk dolgusu degil
            self._window(int(x), int(y), int(w), int(h))
            self.dc(1)
            self.cs(0)
            i = 0
            while i < n:
                m = min(k, n - i)
                buf[:m] = mv[i:i + m]
                self.spi.write(memoryview(buf)[:m])
                i += m
            self.cs(1)

    def ikon(self, veri, x, y, renk, zemin, s):
        """16x16 ikon (C). C surucusu yoksa False: cagiran kendisi cizer."""
        if self._c is None:
            return False
        if self.kayit is not None:
            self.kayit.append(('i', bytes(veri[:32]), int(x), int(y), renk,
                               zemin, int(s)))
        with self._lock:
            self._c.ikon(veri, int(x), int(y), renk, zemin, int(s))
        return True

    def blit(self, buf, x, y, w, h):
        if self.kayit is not None:
            self.kayit.append(('b', int(x), int(y), int(w), int(h)))
        with self._lock:
            self._window(int(x), int(y), int(w), int(h))
            self._data(buf)

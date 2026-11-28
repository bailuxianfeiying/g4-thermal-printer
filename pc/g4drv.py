# -*- coding: utf-8 -*-
"""咕咕机 G4 电脑打印驱动库 (GTx over Bluetooth SPP)

模块职责:
  1. 端口发现  find_g4_ports() -> [(com, desc)]     按蓝牙 SPP UUID 过滤
  2. 传输/协议 frame() tlv() setting() class G4
  3. 渲染      render_pdf() render_image() render_text() -> list[PIL.Image]
  4. 位图转换  to_bmp(img, ...) -> (bmp_bytes, w, h)   1bpp BMP, 0=黑 1=白
  5. 打印      print_bmp(g4, bmp, ...) -> (ok, cost, ack)

协议来源: cn.memobird.gtx SDK 反编译 + 官方 app HCI 抓包校准
传输: 经典蓝牙 SPP (UUID 00001101-0000-1000-8000-00805F9B34FB), 配对后为 COM 口
纸张: 57mm 热敏纸, 打印头 576 点 @ 300dpi (=48.8mm 可打印宽度)
"""
import io
import os
import struct
import time

PKG = 1024
DPI = 300
DOTS = 576                      # 打印头点数
MM_PER_DOT = 25.4 / DPI         # 0.08467 mm

CMD_HAND, CMD_SETTING, CMD_PRINT, CMD_IMAGE = 0x01, 0x03, 0x04, 0x08
CMD_SEQ, CMD_FEED, CMD_BOLD, CMD_DENSITY = 0x0E, 0x0D, 0x11, 0x19
CMD_LONG_PIC, CMD_START_NO, CMD_CUR_NO, CMD_TAIL = 0x16, 0x0B, 0x0C, 0x06

SPP_UUID = "00001101-0000-1000-8000-00805F9B34FB"


# ---------------------------------------------------------------- 端口发现

def find_g4_ports():
    """返回所有蓝牙 SPP 串口 [(device, description)]，G4 通常占其中一个。"""
    try:
        from serial.tools import list_ports
    except Exception:
        return []
    out = []
    for p in list_ports.comports():
        hw = (p.hwid or "").upper()
        if SPP_UUID in hw:
            out.append((p.device, p.description or ""))
    out.sort(key=lambda x: x[0])
    return out


def probe_port(port, timeout=2.0):
    """打开端口并握手，成功返回握手 TLV 字典，失败返回 None。"""
    g = None
    try:
        g = G4(port, hand_timeout=timeout, retries=1, write_timeout=2.0)
        return g.handshake()
    except Exception:
        return None
    finally:
        if g:
            g.close()


def detect_g4(candidates=None):
    """在候选端口里找出真正能握手的 G4，返回 (port, info)。各端口并发探测。"""
    import threading
    cands = [p for p, _d in (candidates or find_g4_ports())]
    found = {}

    def work(p):
        info = probe_port(p)
        if info and CMD_HAND in info:
            found[p] = info

    ths = [threading.Thread(target=work, args=(p,), daemon=True) for p in cands]
    for t in ths:
        t.start()
    for t in ths:
        t.join(8)
    for p in cands:
        if p in found:
            return p, found[p]
    return None, None


# ---------------------------------------------------------------- 协议

def frame(cmd: bytes, data: bytes = b"") -> bytes:
    body = cmd + data
    out = bytearray(b"\xAA" + struct.pack("<H", len(body)) + body)
    out.append((256 - (sum(out) & 0xFF)) & 0xFF)
    return bytes(out)


def tlv(c: int, data: bytes = b"") -> bytes:
    return bytes([c]) + struct.pack("<H", len(data)) + data


def setting(c: int, data: bytes) -> bytes:
    return frame(b"\x03", tlv(c, data))


def parse_tlv(f: bytes) -> dict:
    out = {}
    i = 4
    while i + 3 <= len(f) - 1:
        c = f[i]
        ln = f[i + 1] | (f[i + 2] << 8)
        off = i + 3
        if off + ln > len(f):
            break
        out[c] = f[off:off + ln]
        i = off + ln
    return out


class G4:
    """一个 G4 连接。首次打开常报 OSError(22)，内置 3 次重试。"""

    def __init__(self, port, baud=115200, retries=3, delay=1.5, hand_timeout=2.0,
                 write_timeout=20.0):
        import serial
        self.port = port
        self.s = None
        self.buf = bytearray()
        last = None
        for _ in range(max(1, retries)):
            try:
                self.s = serial.Serial(port, baud, timeout=1.0, write_timeout=write_timeout)
                break
            except Exception as e:
                last = e
                time.sleep(delay)
        if self.s is None:
            raise RuntimeError("打开 %s 失败: %s" % (port, last))
        self.hand_timeout = hand_timeout

    def close(self):
        try:
            if self.s:
                self.s.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def write(self, b: bytes):
        self.s.write(b)
        try:
            self.s.flush()
        except Exception:
            pass

    def read_frames(self, timeout=1.0):
        """按 0xAA + LE16 len + cmd + data + checksum 拆帧，校验和必须为 0。"""
        end = time.time() + timeout
        while time.time() < end:
            try:
                n = self.s.in_waiting
                if n:
                    self.buf += self.s.read(n)
            except Exception:
                break
            while len(self.buf) >= 4:
                if self.buf[0] != 0xAA:
                    self.buf.pop(0)
                    continue
                ln = self.buf[1] | (self.buf[2] << 8)
                total = 4 + ln
                if len(self.buf) < total:
                    break
                f = bytes(self.buf[:total])
                del self.buf[:total]
                if (sum(f) & 0xFF) != 0:
                    continue
                yield f
            time.sleep(0.02)

    def read_all(self, timeout=1.0):
        return list(self.read_frames(timeout))

    def handshake(self):
        try:
            self.write(frame(b"\x01"))
        except Exception:
            return None
        for f in self.read_frames(self.hand_timeout):
            if f[3] == CMD_HAND:
                return parse_tlv(f)
        return None

    def query_battery(self):
        info = self.handshake()
        if not info or 0x04 not in info or not info[0x04]:
            return None
        return info[0x04][0]

    def status_text(self):
        info = self.handshake()
        if not info:
            return "无响应"
        bat = info.get(0x04, b"")[:1]
        sn = info.get(0x0F, b"")
        parts = []
        if bat:
            parts.append("电量 %d%%" % bat[0])
        if sn:
            try:
                parts.append("SN " + sn.decode("ascii"))
            except Exception:
                pass
        return "  ".join(parts) or "已连接"


# ---------------------------------------------------------------- 位图

def bmp_1bpp(bits: bytes, w: int, h: int) -> bytes:
    """62 字节 BMP 头 + 像素区。0=黑, 1=白, 行按 4 字节对齐，自下而上不适用（此处自上而下）。"""
    row_bytes = ((w + 31) // 32) * 4
    data_size = row_bytes * h
    out = bytearray(b"BM")
    out += struct.pack("<I", 62 + data_size)
    out += struct.pack("<HH", 0, 0)
    out += struct.pack("<I", 62)
    out += struct.pack("<I", 40)
    out += struct.pack("<ii", w, h)
    out += struct.pack("<HH", 1, 1)
    out += struct.pack("<I", 0)
    out += struct.pack("<I", 0)
    out += struct.pack("<ii", 0, 0)
    out += struct.pack("<I", 2)
    out += struct.pack("<I", 2)
    out += bytes([0, 0, 0, 0, 0xFF, 0xFF, 0xFF, 0])
    assert len(out) == 62
    out += bits
    return bytes(out)


def binarize(img, width=DOTS, bold=1, black_cut=96, white_cut=235, dither=True):
    """灰度图 -> (bits bytearray, w, h)。双边阈值 + 可选 Floyd-Steinberg + 膨胀加粗。"""
    from PIL import Image
    if img.mode != "L":
        img = img.convert("L")
    if img.width != width:
        h = max(1, int(round(img.height * width / img.width)))
        img = img.resize((width, h), Image.LANCZOS)
    w, h = img.size
    row_bits = ((w + 31) // 32) * 4 * 8
    bits = bytearray(row_bits * h)
    g = [float(v) for v in img.getdata()]
    p = 0
    for y in range(h):
        base = y * w
        for x in range(w):
            idx = base + x
            old = g[idx]
            if old >= white_cut:
                bits[p] = 1
            elif old <= black_cut:
                bits[p] = 0
            else:
                if dither:
                    nv = 0.0 if old < 128 else 255.0
                    bits[p] = 0 if nv == 0 else 1
                    err = old - nv
                    if x + 1 < w:
                        i2 = idx + 1
                        g[i2] = min(255.0, max(0.0, g[i2] + err * 7 / 16))
                    if y + 1 < h:
                        i2 = idx + w
                        if x > 0:
                            g[i2 - 1] = min(255.0, max(0.0, g[i2 - 1] + err * 3 / 16))
                        g[i2] = min(255.0, max(0.0, g[i2] + err * 5 / 16))
                        if x + 1 < w:
                            g[i2 + 1] = min(255.0, max(0.0, g[i2 + 1] + err * 1 / 16))
                else:
                    bits[p] = 0 if old < 128 else 1
            p += 1
        while p < (y + 1) * row_bits:
            bits[p] = 1
            p += 1
    if bold > 0:
        passes = 2 if bold >= 3 else 1
        vertical = (bold == 2)
        for _ in range(passes):
            src = bits
            dst = bytearray(src)
            for y in range(h):
                rs = y * row_bits
                for x in range(w):
                    i = rs + x
                    if src[i] == 0:
                        continue
                    if x > 0 and src[i - 1] == 0:
                        dst[i] = 0
                        continue
                    if x + 1 < w and src[i + 1] == 0:
                        dst[i] = 0
                        continue
                    if vertical:
                        if y > 0 and src[i - row_bits] == 0:
                            dst[i] = 0
                            continue
                        if y + 1 < h and src[i + row_bits] == 0:
                            dst[i] = 0
                            continue
            bits = dst
    return bits, w, h


def to_bmp(img, width=DOTS, bold=1, black_cut=96, white_cut=235, dither=True):
    """PIL 图 -> (bmp 字节, w, h)"""
    bits, w, h = binarize(img, width, bold, black_cut, white_cut, dither)
    row_bits = ((w + 31) // 32) * 4 * 8
    packed = bytearray(row_bits * h // 8)
    for i, b in enumerate(bits):
        if b == 1:
            packed[i // 8] |= (1 << (7 - (i & 7)))
    return bmp_1bpp(bytes(packed), w, h), w, h


def preview_image(img, max_w=460, max_h=620, bold=1, black_cut=96, white_cut=235, dither=True):
    """生成 GUI 预览用的 1bpp 效果图（放大回灰度显示）。"""
    from PIL import Image
    bits, w, h = binarize(img, DOTS, bold, black_cut, white_cut, dither)
    raw = bytes(0 if b == 0 else 255 for b in bits)
    im = Image.frombytes("L", (w, h), raw[:w * h]) if len(raw) >= w * h else None
    if im is None:
        row_bits = ((w + 31) // 32) * 4 * 8
        buf = bytearray(w * h)
        for y in range(h):
            for x in range(w):
                buf[y * w + x] = 0 if bits[y * row_bits + x] == 0 else 255
        im = Image.frombytes("L", (w, h), bytes(buf))
    scale = min(max_w / im.width, max_h / im.height, 1.0)
    if scale < 1.0:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
    return im


# ---------------------------------------------------------------- 渲染

FONT_CANDIDATES = [
    r"C:/Windows/Fonts/msyh.ttc",
    r"C:/Windows/Fonts/msyhl.ttc",
    r"C:/Windows/Fonts/simhei.ttf",
    r"C:/Windows/Fonts/simsun.ttc",
    r"C:/Windows/Fonts/Deng.ttf",
]


def _font(size):
    from PIL import ImageFont
    for p in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


def pad_image(img, top_mm=0.0, bottom_mm=0.0, left_mm=0.0, right_mm=0.0, width=DOTS):
    """在图片上下补白（走纸/撕纸用）。左右补白通过整体缩放实现。"""
    from PIL import Image
    if img.mode != "L":
        img = img.convert("L")
    top = int(round(top_mm / MM_PER_DOT))
    bottom = int(round(bottom_mm / MM_PER_DOT))
    if top or bottom:
        canvas = Image.new("L", (img.width, img.height + top + bottom), 255)
        canvas.paste(img, (0, top))
        img = canvas
    return img


def render_image(path, width=DOTS):
    from PIL import Image
    img = Image.open(path)
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("L", img.size, 255)
        conv = img.convert("RGBA")
        bg.paste(conv, (0, 0), conv.split()[-1])
        img = bg
    else:
        img = img.convert("L")
    if img.width > width:
        h = max(1, int(round(img.height * width / img.width)))
        img = img.resize((width, h), Image.LANCZOS)
    return [img]


def render_pdf(path, width=DOTS, pages=None, dpi=300):
    """PDF -> 每页一张 L 图，宽度对齐到 width 点。pages 为 1-based 页码列表。"""
    import pypdfium2 as pdfium
    from PIL import Image
    doc = pdfium.PdfDocument(path)
    n = len(doc)
    idxs = range(n) if not pages else [p - 1 for p in pages if 1 <= p <= n]
    out = []
    for i in idxs:
        page = doc[i]
        pw = page.get_width()      # points @72dpi
        scale = width / pw if pw else 1.0
        # 若目标精度更高，允许按 dpi 放大后再降采样
        if scale * 72 < dpi:
            scale = dpi / 72.0
        pil = page.render(scale=scale).to_pil().convert("L")
        if pil.width > width:
            h = max(1, int(round(pil.height * width / pil.width)))
            pil = pil.resize((width, h), Image.LANCZOS)
        out.append(pil)
    return out


def render_text(text, width=DOTS, font_size=30, margin_px=8, line_gap=6):
    """纯文本 -> 一张自动换行的 L 图，宽度自适应到 width。"""
    from PIL import Image, ImageDraw
    font = _font(font_size)
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not raw:
            lines.append("")
            continue
        cur = ""
        for ch in raw:
            trial = cur + ch
            if font.getlength(trial) > width - margin_px * 2 and cur:
                lines.append(cur)
                cur = ch
            else:
                cur = trial
        if cur:
            lines.append(cur)
    if not lines:
        lines = [""]
    line_h = font_size + line_gap
    h = margin_px * 2 + line_h * len(lines)
    img = Image.new("L", (width, h), 255)
    d = ImageDraw.Draw(img)
    y = margin_px
    for ln in lines:
        d.text((margin_px, y), ln, font=font, fill=0)
        y += line_h
    return [img]


def render_file(path, width=DOTS, pages=None):
    """按扩展名分派。返回 list[PIL.Image]。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return render_pdf(path, width, pages)
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"):
        return render_image(path, width)
    if ext in (".txt", ".md", ".csv", ".log", ".json", ".py", ".ini"):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return render_text(f.read(), width)
    raise ValueError("不支持的文件类型: %s" % ext)


# ---------------------------------------------------------------- 打印

def print_bmp(g4, bmp, density=15, gap=0.06, timeout=None):
    """发送一张 BMP。返回 (ok, cost_sec, ack_tlv)。"""
    g4.write(b"\x00" * PKG)
    time.sleep(0.10)
    g4.write(b"\x00" * PKG)
    time.sleep(0.10)
    g4.write(setting(CMD_DENSITY, bytes([max(1, min(15, density))])))
    time.sleep(0.06)
    g4.write(setting(CMD_SEQ, bytes([1])))
    time.sleep(0.08)
    total = (len(bmp) + PKG - 1) // PKG
    flags = tlv(CMD_LONG_PIC, bytes([0]))
    for i in range(total):
        chunk = bmp[i * PKG:(i + 1) * PKG]
        body = (tlv(CMD_START_NO, struct.pack("<H", total))
                + tlv(CMD_CUR_NO, struct.pack("<H", i + 1))
                + flags + tlv(CMD_IMAGE, chunk))
        g4.write(frame(b"\x04", body))
        time.sleep(gap)
    to = timeout if timeout else min(180, max(25, total * 1.5))
    t0 = time.time()
    for f in g4.read_frames(to):
        if f[3] == CMD_PRINT:
            d = parse_tlv(f)
            if CMD_SEQ in d and CMD_TAIL in d:
                return True, time.time() - t0, d
    return False, time.time() - t0, None


def bmp_mm(bmp):
    """BMP 的打印长度 (mm)。"""
    w = struct.unpack("<i", bmp[18:22])[0]
    h = struct.unpack("<i", bmp[22:26])[0]
    return h * MM_PER_DOT, w


def print_pages(port_or_g4, images, density=15, bold=1, black_cut=96, white_cut=235,
                gap_mm=4.0, lead_mm=2.0, dither=True, on_progress=None):
    """高层入口：把一个图片列表依次打印，页间补白。返回 [(ok, cost, ack), ...]"""
    own = isinstance(port_or_g4, str)
    g = G4(port_or_g4) if own else port_or_g4
    results = []
    try:
        for i, img in enumerate(images):
            lead = lead_mm if i == 0 else gap_mm
            padded = pad_image(img, top_mm=lead, bottom_mm=gap_mm)
            bmp, w, h = to_bmp(padded, DOTS, bold, black_cut, white_cut, dither)
            if on_progress:
                on_progress(i, len(images), "发送第 %d/%d 页 (%.0fmm)" % (i + 1, len(images), h * MM_PER_DOT))
            r = print_bmp(g, bmp, density)
            results.append(r)
            if on_progress:
                on_progress(i, len(images), "第 %d/%d 页完成 %s" % (i + 1, len(images), "✓" if r[0] else "✗ 超时"))
            if not r[0]:
                break
    finally:
        if own:
            g.close()
    return results

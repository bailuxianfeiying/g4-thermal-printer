# -*- coding: utf-8 -*-
"""离线验证 G4Bitmap 的加粗算法：用与 Java 完全相同的逻辑处理一张模拟截图，
输出对照图，确认笔画变粗且行距/字距不受影响。"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work"),
    "bold_preview")
os.makedirs(OUT, exist_ok=True)

W = 576


def render_source():
    """模拟喵喵机的一页截图：白底，黑字，含小字/正文/表格线。"""
    img = Image.new("RGB", (1200, 900), (255, 255, 255))
    d = ImageDraw.Draw(img)
    try:
        f_big = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 64)
        f_mid = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 34)
        f_small = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 22)
    except Exception:
        f_big = f_mid = f_small = ImageFont.load_default()
    d.text((40, 40), "错题解析 第 3 题", font=f_big, fill=(0, 0, 0))
    d.text((40, 140), "已知函数 f(x)=2x+1，求 f(3) 的值。", font=f_mid, fill=(0, 0, 0))
    d.text((40, 200), "解：f(3)=2×3+1=7", font=f_mid, fill=(0, 0, 0))
    d.text((40, 270), "小字注释：本行用于检查小号字体的清晰度与笔画粗细，字号 22px。",
           font=f_small, fill=(0, 0, 0))
    d.text((40, 310), "第二行小字：ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789",
           font=f_small, fill=(0, 0, 0))
    # 表格线
    for y in (380, 430, 480, 530):
        d.line([(40, y), (1160, y)], fill=(0, 0, 0), width=2)
    for x in (40, 400, 800, 1160):
        d.line([(x, 380), (x, 530)], fill=(0, 0, 0), width=2)
    d.text((60, 390), "题号", font=f_small, fill=(0, 0, 0))
    d.text((420, 390), "答案", font=f_small, fill=(0, 0, 0))
    d.text((820, 390), "得分", font=f_small, fill=(0, 0, 0))
    # 灰度图，用来验证抖动
    for i in range(6):
        v = int(255 * i / 5)
        d.rectangle([40 + i * 80, 580, 110 + i * 80, 660], fill=(v, v, v))
    return img


def to_gray(img):
    w, h = img.size
    px = img.load()
    g = [0] * (w * h)
    for y in range(h):
        for x in range(w):
            r, gg, b = px[x, y][:3]
            g[y * w + x] = (r * 19595 + gg * 38470 + b * 7471) >> 16
    return g


def dither_fs(gray, w, h):
    """与 Java 版逐字一致的 Floyd–Steinberg；返回 0=黑 1=白。"""
    g = list(gray)
    bits = [1] * (w * h)
    for y in range(h):
        for x in range(w):
            idx = y * w + x
            old = g[idx]
            nv = 0 if old < 128 else 255
            bits[idx] = 0 if nv == 0 else 1
            err = old - nv
            if x + 1 < w:
                i2 = idx + 1
                g[i2] = clamp(g[i2] + err * 7 // 16)
            if y + 1 < h:
                i2 = idx + w
                if x > 0:
                    g[i2 - 1] = clamp(g[i2 - 1] + err * 3 // 16)
                g[i2] = clamp(g[i2] + err * 5 // 16)
                if x + 1 < w:
                    g[i2 + 1] = clamp(g[i2 + 1] + err * 1 // 16)
    return bits


def clamp(v):
    return 0 if v < 0 else (255 if v > 255 else v)


def dilate(bits, w, h, level):
    """与 Java G4Bitmap.dilate 一致的形态学膨胀（0=黑）。"""
    passes = 2 if level == 3 else 1
    vertical = level == 2
    src = list(bits)
    for _ in range(passes):
        dst = [1] * (w * h)
        for y in range(h):
            rs = y * w
            prev_rs = rs - w if y > 0 else -1
            next_rs = rs + w if y + 1 < h else -1
            for x in range(w):
                idx = rs + x
                black = src[idx] == 0
                if not black:
                    if x > 0 and src[idx - 1] == 0:
                        black = True
                    if not black and x + 1 < w and src[idx + 1] == 0:
                        black = True
                    if not black and vertical:
                        if prev_rs >= 0 and src[prev_rs + x] == 0:
                            black = True
                        if not black and next_rs >= 0 and src[next_rs + x] == 0:
                            black = True
                dst[idx] = 0 if black else 1
        src = dst
    return src


def bits_to_img(bits, w, h):
    img = Image.new("1", (w, h), 1)
    px = img.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = bits[y * w + x]
    return img.convert("L")


def black_ratio(bits):
    return sum(1 for b in bits if b == 0) / float(len(bits))


src = render_source()
src.save(os.path.join(OUT, "0_source.png"))
small = src.resize((W, int(src.size[1] * W / src.size[0])), Image.LANCZOS)
small.save(os.path.join(OUT, "1_scaled_576.png"))
w, h = small.size
gray = to_gray(small)
print("源图尺寸 %dx%d，缩放后 %dx%d" % (src.size[0], src.size[1], w, h))

plain = dither_fs(gray, w, h)
img_plain = bits_to_img(plain, w, h)
img_plain.save(os.path.join(OUT, "2_dither_nobold.png"))

results = {}
for lvl in (1, 2, 3):
    b = dilate(plain, w, h, lvl)
    img_b = bits_to_img(b, w, h)
    img_b.save(os.path.join(OUT, "3_dither_bold%d.png" % lvl))
    results[lvl] = (img_b, black_ratio(b))

print()
print("级别 | 黑像素占比 | 相对不加粗")
print("-----|-----------|------------")
base = black_ratio(plain)
print("  0  |  %6.2f%%  |  100.0%%" % (base * 100))
for lvl, (_, r) in results.items():
    print("  %d  |  %6.2f%%  |  %5.1f%%" % (lvl, r * 100, r / base * 100))

# 拼一张纵向对照图：不加粗 / 加粗1 / 加粗2 / 加粗3（各截取文字区前 420 行）
crop_h = min(420, h)
panels = [img_plain.crop((0, 0, w, crop_h))]
for lvl in (1, 2, 3):
    panels.append(results[lvl][0].crop((0, 0, w, crop_h)))
gap = 8
canvas = Image.new("L", (w, crop_h * 4 + gap * 3), 255)
for i, p in enumerate(panels):
    canvas.paste(p, (0, i * (crop_h + gap)))
canvas.save(os.path.join(OUT, "4_compare.png"))
print()
print("对照图:", os.path.join(OUT, "4_compare.png"))
print("（自上而下：不加粗 / 加粗1 水平1像素 / 加粗2 四邻域 / 加粗3 水平2像素）")

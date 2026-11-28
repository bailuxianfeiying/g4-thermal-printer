# -*- coding: utf-8 -*-
"""第三轮：双边 cutoff（近黑直接判黑、近白直接判白，只有中间调才抖动）+ 膨胀。
文字笔画（深黑）实心、背景（纯白）干净、只有照片中间调才抖动 —— 目标是兼顾锐利与灰阶。"""
import os

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work"),
    "sharp_preview3")
os.makedirs(OUT, exist_ok=True)
W = 576


def render_source():
    img = Image.new("RGB", (1200, 980), (255, 255, 255))
    d = ImageDraw.Draw(img)
    f_big = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 64)
    f_mid = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 34)
    f_small = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 22)
    d.text((40, 40), "错题解析 第 3 题", font=f_big, fill=(0, 0, 0))
    d.text((40, 140), "已知函数 f(x)=2x+1，求 f(3) 的值。", font=f_mid, fill=(0, 0, 0))
    d.text((40, 200), "解：f(3)=2×3+1=7", font=f_mid, fill=(0, 0, 0))
    d.text((40, 270), "小字注释：本行用于检查小号字体的清晰度与笔画粗细，字号 22px。",
           font=f_small, fill=(0, 0, 0))
    d.text((40, 310), "第二行小字：ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789",
           font=f_small, fill=(0, 0, 0))
    for y in (380, 430, 480, 530):
        d.line([(40, y), (1160, y)], fill=(0, 0, 0), width=2)
    for x in (40, 400, 800, 1160):
        d.line([(x, 380), (x, 530)], fill=(0, 0, 0), width=2)
    for i in range(240):
        v = int(255 * i / 239)
        d.rectangle([40 + i, 580, 41 + i, 680], fill=(v, v, v))
    d.ellipse([320, 580, 460, 700], fill=(150, 150, 150))
    d.ellipse([360, 610, 420, 660], fill=(60, 60, 60))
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


def clamp(v):
    return 0 if v < 0 else (255 if v > 255 else v)


def dither_fs2(gray, w, h, black_cut=0, white_cut=0):
    """双边 cutoff：<=black_cut 直接判黑，>=white_cut 直接判白，其余做 FS 抖动。"""
    g = list(gray)
    bits = [1] * (w * h)
    for y in range(h):
        for x in range(w):
            idx = y * w + x
            old = g[idx]
            if white_cut and old >= white_cut:
                bits[idx] = 1
                continue
            if black_cut and old <= black_cut:
                bits[idx] = 0
                continue
            nv = 0 if old < 128 else 255
            bits[idx] = 0 if nv == 0 else 1
            err = old - nv
            if x + 1 < w:
                g[idx + 1] = clamp(g[idx + 1] + err * 7 // 16)
            if y + 1 < h:
                i2 = idx + w
                if x > 0:
                    g[i2 - 1] = clamp(g[i2 - 1] + err * 3 // 16)
                g[i2] = clamp(g[i2] + err * 5 // 16)
                if x + 1 < w:
                    g[i2 + 1] = clamp(g[i2 + 1] + err * 1 // 16)
    return bits


def threshold(gray, w, h, th):
    return [0 if gray[i] < th else 1 for i in range(w * h)]


def dilate(bits, w, h, level):
    passes = 2 if level == 3 else 1
    vertical = level == 2
    src = list(bits)
    for _ in range(passes):
        dst = [1] * (w * h)
        for y in range(h):
            rs = y * w
            prs = rs - w if y > 0 else -1
            nrs = rs + w if y + 1 < h else -1
            for x in range(w):
                idx = rs + x
                black = src[idx] == 0
                if not black:
                    if x > 0 and src[idx - 1] == 0:
                        black = True
                    if not black and x + 1 < w and src[idx + 1] == 0:
                        black = True
                    if not black and vertical:
                        if prs >= 0 and src[prs + x] == 0:
                            black = True
                        if not black and nrs >= 0 and src[nrs + x] == 0:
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


def lonely_black(bits, w, h):
    lonely = tot = 0
    for y in range(h):
        for x in range(w):
            if bits[y * w + x] != 0:
                continue
            tot += 1
            ok = True
            for dy in (-1, 0, 1):
                yy = y + dy
                if yy < 0 or yy >= h:
                    continue
                for dx in (-1, 0, 1):
                    xx = x + dx
                    if xx < 0 or xx >= w or (dx == 0 and dy == 0):
                        continue
                    if bits[yy * w + xx] == 0:
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                lonely += 1
    return (lonely / float(tot)) if tot else 0.0


src = render_source()
small = src.resize((W, int(src.size[1] * W / src.size[0])), Image.LANCZOS)
w, h = small.size
gray = to_gray(small)
print("尺寸 %dx%d" % (w, h))

variants = []


def add(name, bits):
    variants.append((name, bits, bits_to_img(bits, w, h)))


add("A_cur(no_cut,bold1)", dilate(dither_fs2(gray, w, h), w, h, 1))
add("B_cut64_235_bold1", dilate(dither_fs2(gray, w, h, 64, 235), w, h, 1))
add("C_cut96_235_bold1", dilate(dither_fs2(gray, w, h, 96, 235), w, h, 1))
add("D_cut64_245_bold1", dilate(dither_fs2(gray, w, h, 64, 245), w, h, 1))
add("E_cut96_245_bold1", dilate(dither_fs2(gray, w, h, 96, 245), w, h, 1))
add("F_cut64_235_bold0", dither_fs2(gray, w, h, 64, 235))
add("G_th170_bold1", dilate(threshold(gray, w, h, 170), w, h, 1))

print()
print("%-24s | 黑占比 | 孤立黑点" % "策略")
print("-" * 52)
for name, bits, img in variants:
    img.save(os.path.join(OUT, name + ".png"))
    print("%-24s | %5.2f%% | %6.3f%%" % (name, black_ratio(bits) * 100, lonely_black(bits, w, h) * 100))

# 只裁小字两行 + 一行表格线，放大 3 倍
zoom = Image.new("L", (600, 170 * len(variants) + 8 * (len(variants) - 1)), 255)
for i, (name, bits, img) in enumerate(variants):
    z = img.crop((18, 124, 18 + 300, 124 + 80)).resize((600, 160), Image.NEAREST)
    zoom.paste(z, (0, i * 178))
zoom.save(os.path.join(OUT, "9_zoom_text.png"))

gzoom = Image.new("L", (600, 260 * len(variants) + 8 * (len(variants) - 1)), 255)
for i, (name, bits, img) in enumerate(variants):
    z = img.crop((20, 270, 20 + 300, 270 + 130)).resize((600, 260), Image.NEAREST)
    gzoom.paste(z, (0, i * 268))
gzoom.save(os.path.join(OUT, "9_zoom_gray.png"))

print()
print("文字放大:", os.path.join(OUT, "9_zoom_text.png"))
print("灰阶放大:", os.path.join(OUT, "9_zoom_gray.png"))
print("顺序:", " / ".join(v[0] for v in variants))

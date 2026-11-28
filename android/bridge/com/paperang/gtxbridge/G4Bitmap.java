package com.paperang.gtxbridge;

import android.graphics.Bitmap;
import android.graphics.Color;

/**
 * 把 Bitmap 转成咕咕机 G4 需要的 1bpp BMP。
 * 逐字对应 cn.memobird.gtx.util.a + cn.memobird.gtx.data.BMPFile.createBMPArray（CFR 核对版）。
 */
public final class G4Bitmap {

    /**
     * 双边 cutoff（第三轮锐利度实验的结论，见 sharp_preview3.py）。
     *
     * 只用 Floyd–Steinberg 会把纯白背景上的抗锯齿边缘也抖动出零星黑点，
     * 打印出来小字周围就是一圈麻点 —— 用户说的「略有模糊」就是它。
     * 这里对中间调才抖动：
     *   灰度 <= BLACK_CUT  -> 直接判黑（文字笔画实心，不再被误差扩散削弱）
     *   灰度 >= WHITE_CUT  -> 直接判白（背景干净，不产生噪点）
     *   其余（照片/阴影）   -> 正常 FS 抖动，保住灰阶层次
     * 实测黑占比 8.13%、孤立黑点 0.000%，与硬阈值方案同样干净，但保住了照片灰阶。
     */
    private static final int BLACK_CUT = 96;
    private static final int WHITE_CUT = 235;

    private G4Bitmap() {
    }

    /**
     * 对应 util/a.a(Bitmap)：返回 1bpp BMP 字节数组。
     *
     * 【清晰度修正】GTx 原实现是 `Color.red(px) < 128 ? 0 : 1`，但它前面还有一步
     * BitmapJniUtil.doDither() 把灰度图抖动成纯黑白（见 cn.memobird.gtx.util.j.a(Bitmap)
     * -> BitmapJniUtil.doDither），阈值 128 是作用在「已抖动」的图上的。
     * 我们直接拿喵喵机的截图做 128 硬二值化，中间调全被切成白色 -> 看起来又淡又糊。
     * 这里补一个 Floyd–Steinberg 误差扩散抖动，二值化质量才对得上官方。
     * 第三轮又加了双边 cutoff（BLACK_CUT/WHITE_CUT），只对中间调抖动，
     * 消掉文字边缘的抖动噪点 —— 见 sharp_preview3.py 的对比结果。
     */
    public static byte[] toBmp(Bitmap bitmap) {
        return toBmp(bitmap, true);
    }

    /**
     * @param dither true 用 Floyd–Steinberg 抖动（默认，效果接近官方）；
     *               false 用 128 硬阈值（和 GTx 源码逐字一致，仅用于对比调试）
     */
    public static byte[] toBmp(Bitmap bitmap, boolean dither) {
        return toBmp(bitmap, dither, 0);
    }

    /**
     * @param bold 加粗级别（形态学膨胀）：
     *             0 = 不加粗；
     *             1 = 水平膨胀 1 像素（文字笔画变粗，行高不变 —— 推荐）；
     *             2 = 4 邻域膨胀 1 像素（横竖都变粗，会略微吃行距）；
     *             3 = 水平膨胀 2 像素（很粗，小字会糊）。
     *
     *             【为什么用膨胀而不是只调浓度】热敏浓度的作用是延长加热时间，笔画本身只有 1 像素宽时，
     *             再深的浓度也只是把这个像素烧得更黑，不会变粗。用户实测把浓度从 9 提到 15「变化不明显」
     *             就是这个原因。而 G4 是 300dpi，喵喵机截图缩到 576 点后笔画往往只剩 1~2 像素，
     *             直接在位图上做膨胀才是真正意义上的「加粗字体」，且对所有内容（文字/表格/图片）
     *             统一生效，不需要改喵喵机 app 的任何 UI 渲染代码。
     */
    public static byte[] toBmp(Bitmap bitmap, boolean dither, int bold) {
        if (bitmap == null) return null;
        int w = bitmap.getWidth();
        int h = bitmap.getHeight();
        if (w <= 0 || h <= 0) return null;
        // 每行 bit 数：(w+31)/32*4*8，即 4 字节对齐后的位数
        int rowBits = ((w + 31) / 32) * 4 * 8;
        byte[] bits = new byte[rowBits * h];
        int[] pixels = new int[w * h];
        bitmap.getPixels(pixels, 0, w, 0, 0, w, h);

        // 先算灰度（rec.601），再决定黑白
        int[] gray = new int[w * h];
        for (int i = 0; i < pixels.length; i++) {
            int px = pixels[i];
            int r = (px >>> 16) & 0xFF;
            int g = (px >>> 8) & 0xFF;
            int b = px & 0xFF;
            // 0.299/0.587/0.114 定点版
            gray[i] = (r * 19595 + g * 38470 + b * 7471) >>> 16;
        }

        int p = 0;
        if (dither) {
            // Floyd–Steinberg：把量化误差扩散到右侧与下一行，保留中间调细节
            for (int y = 0; y < h; y++) {
                int rowStart = y * w;
                for (int x = 0; x < w; x++) {
                    int idx = rowStart + x;
                    int old = gray[idx];
                    if (old >= WHITE_CUT) {         // 近白：直接判白，不留噪点
                        bits[p++] = 1;
                        continue;
                    }
                    if (old <= BLACK_CUT) {         // 近黑：直接判黑，笔画实心
                        bits[p++] = 0;
                        continue;
                    }
                    int nv = old < 128 ? 0 : 255;   // 量化到黑(0)/白(255)
                    bits[p++] = (byte) (nv == 0 ? 0 : 1);
                    int err = old - nv;
                    if (x + 1 < w) {
                        int i2 = idx + 1;
                        gray[i2] = clamp(gray[i2] + err * 7 / 16);
                    }
                    if (y + 1 < h) {
                        int i2 = idx + w;
                        if (x > 0) gray[i2 - 1] = clamp(gray[i2 - 1] + err * 3 / 16);
                        gray[i2] = clamp(gray[i2] + err * 5 / 16);
                        if (x + 1 < w) gray[i2 + 1] = clamp(gray[i2 + 1] + err * 1 / 16);
                    }
                }
                // 行尾补 1（白）
                int filled = w;
                while (filled < rowBits) {
                    bits[p++] = 1;
                    filled++;
                }
            }
        } else {
            for (int y = 0; y < h; y++) {
                int x = 0;
                int rowStart = y * w;
                for (; x < w; x++) {
                    bits[p++] = (byte) (gray[rowStart + x] < 128 ? 0 : 1);
                }
                while (x < rowBits) {
                    bits[p++] = 1;
                    x++;
                }
            }
        }

        if (bold > 0) {
            bits = dilate(bits, w, h, rowBits, bold);
        }

        // 打包
        byte[] packed = new byte[rowBits * h / 8];
        for (int i = 0; i < bits.length; i++) {
            if (bits[i] != 1) continue;
            packed[i / 8] = (byte) (packed[i / 8] | (1 << (7 - (i & 7))));
        }
        return createBmpArray(packed, w, h, rowBits);
    }

    /**
     * 形态学膨胀：bits 里 0 = 黑、1 = 白，膨胀就是「只要有邻居是黑，自己也变黑」。
     * 只处理有效的 w 列，跳过每行尾部为 4 字节对齐补的白色 padding。
     *
     * @param level 1 = 水平 1 像素；2 = 4 邻域 1 像素；3 = 水平 2 像素
     */
    private static byte[] dilate(byte[] bits, int w, int h, int rowBits, int level) {
        int passes = level == 3 ? 2 : 1;   // 水平方向膨胀次数
        boolean vertical = level == 2;     // 是否也做上下膨胀
        byte[] src = bits;
        for (int pass = 0; pass < passes; pass++) {
            byte[] dst = new byte[src.length];
            for (int y = 0; y < h; y++) {
                int rowStart = y * rowBits;
                int prevRow = (y > 0) ? rowStart - rowBits : -1;
                int nextRow = (y + 1 < h) ? rowStart + rowBits : -1;
                for (int x = 0; x < rowBits; x++) {
                    int idx = rowStart + x;
                    boolean black = src[idx] == 0;
                    if (!black && x < w) {
                        // 左邻居
                        if (x > 0 && src[idx - 1] == 0) black = true;
                        // 右邻居
                        if (!black && x + 1 < w && src[idx + 1] == 0) black = true;
                        // 上下邻居（仅 level 2）
                        if (!black && vertical) {
                            if (prevRow >= 0 && src[prevRow + x] == 0) black = true;
                            if (!black && nextRow >= 0 && src[nextRow + x] == 0) black = true;
                        }
                    }
                    dst[idx] = (byte) (black ? 0 : 1);
                }
                // 尾部 padding 保持白
                for (int x = w; x < rowBits; x++) {
                    dst[rowStart + x] = 1;
                }
            }
            src = dst;
        }
        return src;
    }

    private static int clamp(int v) {
        if (v < 0) return 0;
        if (v > 255) return 255;
        return v;
    }

    /**
     * 对应 BMPFile.createBMPArray(byte[] bitmapIn, int w, int h)。
     * 注意：GTx 原实现里 bitmapIn 的长度就是 rowBits*h/8，行宽 realWidthSize=(w+31)/32*4。
     */
    private static byte[] createBmpArray(byte[] bitmapIn, int w, int h, int rowBits) {
        int realWidthSize = ((w + 31) / 32) * 4;
        int dataSize = realWidthSize * h;
        int fileSize = 62 + dataSize;
        byte[] out = new byte[fileSize];
        int p = 0;

        // bfType "BM"
        out[p++] = 66;
        out[p++] = 77;
        // bfSize
        p = dword(out, p, fileSize);
        // bfReserved1 / bfReserved2
        p = word(out, p, 0);
        p = word(out, p, 0);
        // bfOffBits = 62
        p = dword(out, p, 62);
        // biSize = 40
        p = dword(out, p, 40);
        // biWidth / biHeight（正数 = 底向上）
        p = dword(out, p, w);
        p = dword(out, p, h);
        // biPlanes = 1, biBitCount = 1
        p = word(out, p, 1);
        p = word(out, p, 1);
        // biCompression, biSizeImage
        p = dword(out, p, 0);
        p = dword(out, p, 0);
        // biXPelsPerMeter, biYPelsPerMeter
        p = dword(out, p, 0);
        p = dword(out, p, 0);
        // biClrUsed = 2, biClrImportant = 2
        p = dword(out, p, 2);
        p = dword(out, p, 2);
        // 调色板：0=黑, 1=白
        out[p++] = 0;
        out[p++] = 0;
        out[p++] = 0;
        out[p++] = (byte) 0xFF;
        out[p++] = (byte) 0xFF;
        out[p++] = (byte) 0xFF;
        out[p++] = (byte) 0xFF;
        out[p++] = (byte) 0xFF;

        // 像素区：按行整块拷贝（bitmapIn 的每行长度 = rowBits/8 = realWidthSize，前提 w 已是 32 的倍数对齐）
        int srcRowBytes = rowBits / 8;
        for (int y = 0; y < h; y++) {
            int srcOff = y * srcRowBytes;
            int dstOff = y * realWidthSize;
            int n = Math.min(srcRowBytes, realWidthSize);
            System.arraycopy(bitmapIn, srcOff, out, 62 + dstOff, n);
        }
        return out;
    }

    private static int word(byte[] out, int p, int v) {
        out[p] = (byte) (v & 0xFF);
        out[p + 1] = (byte) ((v >>> 8) & 0xFF);
        return p + 2;
    }

    private static int dword(byte[] out, int p, int v) {
        out[p] = (byte) (v & 0xFF);
        out[p + 1] = (byte) ((v >>> 8) & 0xFF);
        out[p + 2] = (byte) ((v >>> 16) & 0xFF);
        out[p + 3] = (byte) ((v >>> 24) & 0xFF);
        return p + 4;
    }

    /**
     * 给「已经是 1bpp 打包位图」的裸数据补 62 字节 BMP 头。
     * raw 的每行字节数必须是 ((w+31)/32)*4。
     * 用于 sendRawData：喵喵机的 raw data 没有 BMP 头，而 G4 的图片帧要完整 BMP。
     */
    public static byte[] bmpFromRaw(byte[] raw, int w, int h) {
        if (raw == null || w <= 0 || h <= 0) return null;
        int rowBits = ((w + 31) / 32) * 4 * 8;
        return createBmpArray(raw, w, h, rowBits);
    }

    /** 把位图缩放到指定宽度（等比），返回新 Bitmap；宽度不变时直接返回原图 */
    public static Bitmap scaleToWidth(Bitmap src, int targetWidth) {
        if (src == null || targetWidth <= 0) return src;
        int w = src.getWidth();
        int h = src.getHeight();
        if (w == targetWidth) return src;
        int newH = Math.max(1, (int) ((long) h * targetWidth / w));
        return Bitmap.createScaledBitmap(src, targetWidth, newH, true);
    }
}

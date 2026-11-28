package com.paperang.gtxbridge;

import android.graphics.Bitmap;
import android.os.SystemClock;
import android.util.Log;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;

/**
 * 咕咕机 G4 桥接核心。
 *
 * 设计原则：
 * 1) 本类不直接引用喵喵机工程里的任何类（只用 Object + 反射），这样可以用 android.jar 单独编译成 dex，
 *    再合并进 APK，不需要喵喵机的 classes.jar。
 * 2) 注入点只做一件事：把控制权交给本类。
 * 3) 所有关键步骤都打 Log（tag = GtxBridge），便于无真机时通过 logcat 定位。
 *
 * 对应关系（喵喵机 -> 咕咕机）：
 *   sendImage(Bitmap,...)          -> printImage()
 *   sendRawData(byte[],...)        -> printRaw()
 *   SendMsgThread_Bluetooth.write  -> write()
 *   DataAnalyzeUtil.compositeDataBytes 开头拦截 0xAA 帧 -> onRecv()
 *   onDeviceFound 名字过滤          -> isG4Name()
 *   Handler case 54 的 brand 分支   -> onConnected()
 */
public final class G4Bridge {

    public static final String TAG = "GtxBridge";

    /**
     * 咕咕机 G4 打印宽度。
     * 依据：GTx demo 的 Common.is576PXDevice() 对含 "G4" 的设备返回 true，
     * 连接成功后设置 DEFAULT_IMAGE_WIDTH = SIZE_576，所以 G4 是 576 点宽。
     */
    /**
     * 伪装给喵喵机的型号。
     *
     * 为什么不是 "G4"：devType 会经 CommUtil.getDevSeries -> getImageWidthByDevSeries
     * 决定截图阶段的目标宽度（ViewPageCaptureHelper.startPrepare 里 targetImgWidth）。
     * "G4" 命中不到任何分支返回 -1，截图完全不缩放（真机日志 target:【-1,2160】scale:1.0），
     * 1008 宽的图事后被压到 576，小字被插值糊掉。
     * "P2" -> getDevSeries=82 -> getImageWidthByDevSeries=576，正好等于 G4 的点宽。
     * 同时 MBDeviceManager.getDevType()/getCurrentDeviceSeries() 在无设备时也默认 "P2"/82，
     * 说明这是喵喵机自己给 576 宽设备留的默认款，最不容易触发特判。
     */
    public static final String DEV_TYPE = "P2";

    public static final int G4_PRINT_WIDTH = 576;

    /** 等待打印回执的最长时间 */
    private static final long PRINT_TIMEOUT_MS = 60000L;

    /**
     * 文字加粗级别（形态学膨胀，见 G4Bitmap.toBmp(Bitmap, boolean, int)）。
     *
     * 【为什么加这个】用户实测把浓度从 9 提到 15「变化不明显」。原因是热敏浓度只控制加热时间，
     * 笔画本身只有 1 像素宽时，加热再久也只是把这个像素烧得更黑，不会变粗。
     * G4 是 300dpi，喵喵机截图缩到 576 点后笔画往往只有 1~2 像素，所以真正有效的是在位图上膨胀。
     *
     * 级别：0 不加粗 / 1 水平膨胀 1 像素（推荐）/ 2 四邻域膨胀 / 3 水平膨胀 2 像素。
     * 1 只加横向，字变粗但行高、字距完全不受影响，是打印小字最稳的一档。
     */
    private static final int PRINT_BOLD = 1;

    /**
     * 打印浓度。
     *
     * 链路：GTX.setPrintDeepNew(listener, v, dialog) -> inputSettingTask(4, v)
     *      -> cn.memobird.gtx.util.d.a(4, v) -> frame({0x03}, tlv(0x19, {(byte) v}))。
     *
     * SDK 常量 `GTXKey$SETTING.VALUE_DEEP_DARK = 9` 只是预设的「深」档，
     * 官方 demo 的 SettingActivity 用 EditText 让用户输入任意整数再下发，
     * 所以协议层接受任意字节值。实测 9 时用户反馈「浓度有改善」但仍偏淡，
     * 这里调到 15 继续试探设备上限。
     */
    private static final int PRINT_DENSITY = 15;

    private G4Bridge() {
    }

    // ======================== 设备名判定 ========================

    /**
     * 判断蓝牙名是否是咕咕机 G4 系列。
     * 咕咕机 G4 的广播名实测有 "MEMOBIRD G4"、"G4"、"MEMOBIRD GO" 等形态。
     */
    public static boolean isG4Name(String name) {
        if (name == null) return false;
        String n = name.trim();
        if (n.length() == 0) return false;
        String u = n.toUpperCase();
        if (u.equals("G4")) return true;
        if (u.contains("MEMOBIRD")) return true;
        if (u.contains("GUGU")) return true;
        // "MEMOBIRD G4" / "G4-xxxx" / "G4HD" 都在这里命中
        if (u.startsWith("G4")) return true;
        return false;
    }

    /**
     * 反射读取 manager 当前连接的蓝牙设备名，判断是不是咕咕机 G4。
     * 供 smali 注入点直接调用（只用一个参数，注入代码最短）。
     */
    public static boolean isG4Device(Object manager) {
        try {
            Object dev = callNoArg(manager, "getCurrentBtDevice");
            if (dev == null) {
                // 退一步：看 DeviceInfo 的 devType 是不是我们写进去的伪装值
                Object info = getField(manager, "currentDeviceInfo");
                if (info != null) {
                    Object t = callNoArg(info, "getDevType");
                    return DEV_TYPE.equals(t);
                }
                return false;
            }
            Object name = callNoArg(dev, "getName");
            boolean g4 = isG4Name(name == null ? null : String.valueOf(name));
            Log.d(TAG, "isG4Device: name=" + name + " -> " + g4);
            return g4;
        } catch (Throwable t) {
            Log.w(TAG, "isG4Device 失败: " + t);
            return false;
        }
    }

    private static Object callNoArg(Object target, String name) {
        try {
            Method m = target.getClass().getMethod(name);
            return m.invoke(target);
        } catch (Throwable t) {
            return null;
        }
    }

    /**
     * 供 DataAnalyzeUtil.compositeDataBytes 最前面调用。
     *
     * 注意：Socket 的一次 read 可能只是半个帧、也可能一次带回好几帧，
     * 所以这里维护一个累计缓冲，按 0xAA + len 切片逐个解析，绝不假设一次到齐。
     */
    public static boolean onRecvIfG4(byte[] data) {
        if (data == null || data.length == 0) return false;
        // 判断依据：缓冲区已有待拼数据时继续；否则看首字节
        boolean headIsGtx = (data[0] & 0xFF) == 0xAA;
        synchronized (RECV_LOCK) {
            if (!headIsGtx && recvBufLen == 0) {
                return false;   // 真·喵喵机帧，交回原解析器
            }
            // 追加到累计缓冲
            if (recvBufLen + data.length > recvBuf.length) {
                int cap = Math.max(recvBuf.length * 2, recvBufLen + data.length + 4096);
                byte[] nb = new byte[cap];
                System.arraycopy(recvBuf, 0, nb, 0, recvBufLen);
                recvBuf = nb;
            }
            System.arraycopy(data, 0, recvBuf, recvBufLen, data.length);
            recvBufLen += data.length;

            try {
                parseBuffered();
            } catch (Throwable t) {
                Log.e(TAG, "onRecvIfG4 解析异常", t);
            }
            return true;
        }
    }

    private static final Object RECV_LOCK = new Object();
    private static byte[] recvBuf = new byte[8192];
    private static int recvBufLen = 0;

    /** 从 recvBuf 里按 0xAA + len 逐个切帧解析，未满一帧的留在缓冲里 */
    private static void parseBuffered() {
        int off = 0;
        while (true) {
            // 找帧头
            while (off < recvBufLen && (recvBuf[off] & 0xFF) != 0xAA) off++;
            if (recvBufLen - off < 5) break;
            int len = (recvBuf[off + 1] & 0xFF) | ((recvBuf[off + 2] & 0xFF) << 8);
            int total = 4 + len;
            if (total < 5 || total > 65535) { off++; continue; }
            if (recvBufLen - off < total) {
                // 不够一帧，等下一次 read
                Log.d(TAG, "parseBuffered: 等下一段数据 need=" + total
                        + " have=" + (recvBufLen - off));
                break;
            }
            byte[] f = new byte[total];
            System.arraycopy(recvBuf, off, f, 0, total);
            int sum = 0;
            for (int i = 0; i < total; i++) sum = (sum + (f[i] & 0xFF)) & 0xFF;
            if (sum != 0) {
                Log.w(TAG, "parseBuffered: 校验失败，跳过该帧头 sum=" + sum
                        + " hex=" + G4Proto.hex(f));
                off++;
                continue;
            }
            dispatchFrame(f);
            off += total;
        }
        // 把已消费的部分清掉
        if (off > 0) {
            int remain = recvBufLen - off;
            if (remain > 0) System.arraycopy(recvBuf, off, recvBuf, 0, remain);
            recvBufLen = remain;
        }
    }

    private static void dispatchFrame(byte[] f) {
        int cmd = f[3] & 0xFF;
        if (cmd == G4Proto.CMD_PRINT) {
            handlePrintReply(f);
        } else if (cmd == G4Proto.CMD_HAND) {
            handleDeviceInfo(f);
        } else if (cmd == G4Proto.CMD_SETTING) {
            Log.i(TAG, "dispatchFrame: 设置回复 hex=" + G4Proto.hex(f));
        } else {
            Log.i(TAG, "dispatchFrame: cmd=0x" + Integer.toHexString(cmd)
                    + " len=" + f.length + " hex=" + G4Proto.hex(f));
        }
    }

    /**
     * 供 BluetoothManager.sendData(byte[]) / sendData(byte[],int) 调用。
     *
     * 咕咕机 G4 不认识喵喵机的 0207 / A5 / 17 协议帧。连上 G4 后，
     * 喵喵机仍会自动发版本查询、CRC key、电量查询、设置命令等一堆自有帧，
     * 这些字节会直接写进 G4 的串口，干扰打印数据流。
     *
     * 所以这里做一次过滤：
     *   - 不是 G4          -> 原样返回，喵喵机行为完全不变
     *   - 是 G4 且 0xAA 帧 -> 原样返回（桥接帧理论上不走 sendData，留个口子）
     *   - 是 G4 且非 0xAA  -> 返回 null，调用方据此丢弃该帧
     */
    public static byte[] filterSend(Object manager, byte[] data) {
        if (data == null || data.length == 0) return null;
        if (!isG4Device(manager)) return data;
        if ((data[0] & 0xFF) == 0xAA) return data;
        Log.d(TAG, "filterSend: 丢弃喵喵机自有协议帧 len=" + data.length
                + " head=0x" + Integer.toHexString(data[0] & 0xFF));
        return null;
    }

    /**
     * 供 BluetoothDeviceConnectHelper.checkIfValid(DevHistory) 最前面调用。
     *
     * 喵喵机在有网络时一定会拿设备 SN 去自己服务器做设备登录，
     * G4 的 SN 不在喵喵机的库里，服务端会返回 430001/430002/430003 之类的错误码，
     * 客户端随后弹「首次激活请联系客服」（dialog_dev_confirm 的默认文案）并断开连接。
     *
     * 这里对 G4 直接返回 true，让 checkIfValid 立刻走 devLoginSuccess，
     * 完全不发这次网络请求。
     */
    public static boolean shouldSkipServerAuth(Object devHistory) {
        if (devHistory == null) return false;
        try {
            Object typeObj = callNoArg(devHistory, "getDevType");
            String type = typeObj == null ? null : String.valueOf(typeObj);
            if ("G4".equalsIgnoreCase(type)) {
                Log.i(TAG, "shouldSkipServerAuth: devType=G4, 跳过喵喵机服务端设备登录");
                return true;
            }
            Object nameObj = callNoArg(devHistory, "getDevName");
            String name = nameObj == null ? null : String.valueOf(nameObj);
            if (isG4Name(name)) {
                Log.i(TAG, "shouldSkipServerAuth: devName=" + name + " 命中 G4, 跳过服务端设备登录");
                return true;
            }
            // devType 被我们改写成 DEV_TYPE("P2") 之后，历史记录里存的就是 P2，
            // 单靠上面两条会漏掉，这里按 MAC/名称再兜一层：只要历史里的名字是 G4 就算。
            Object macObj = callNoArg(devHistory, "getDevMacAddress");
            if (DEV_TYPE.equalsIgnoreCase(type) && isG4Name(name)) {
                Log.i(TAG, "shouldSkipServerAuth: devType=" + type + " devName=" + name
                        + " mac=" + macObj + " 按 G4 处理, 跳过服务端设备登录");
                return true;
            }
            Log.d(TAG, "shouldSkipServerAuth: devType=" + type + " devName=" + name + " 不是 G4, 走原流程");
        } catch (Throwable t) {
            Log.w(TAG, "shouldSkipServerAuth 失败: " + t);
        }
        return false;
    }

    /**
     * 供 BluetoothManager$1.handleMessage case 54 调用。
     * 当前连接的是咕咕机 G4 时完成初始化并触发连接成功回调，返回 true 表示已接管。
     */
    public static boolean onConnectedIfG4(Object manager) {
        if (!isG4Device(manager)) return false;
        Log.i(TAG, "onConnectedIfG4: 检测到咕咕机 G4，接管连接初始化");
        onConnected(manager);
        return true;
    }

    // ======================== 连接建立后的初始化 ========================

    /**
     * 在 BluetoothManager$1.handleMessage case 54 里、拿到 brand 之后调用。
     * 负责把喵喵机的 DeviceInfo 填成 G4 能用的参数，并触发 doConnSuccess。
     */
    public static void onConnected(Object manager) {
        Log.i(TAG, "onConnected: 开始初始化咕咕机 G4 设备参数");
        try {
            Object info = getField(manager, "currentDeviceInfo");
            if (info != null) {
                setInt(info, "setDevPrintWidth", G4_PRINT_WIDTH);
                setInt(info, "setDevPrintHotSpot", G4_PRINT_WIDTH);
                setInt(info, "setDevPaperWidth", 58);
                setInt(info, "setDevMaxLen", G4Proto.PKG_SIZE);
                setInt(info, "setDevMaxCache", 2048);
                setInt(info, "setOffsetStart", 0);
                setInt(info, "setDevCategory", 1);      // CATEGORY_THERMAL
                setInt(info, "setDevDensity", 0);
                setBool(info, "setSupportGrayScale", false);
                setInt(info, "setProtocol", 0);
                setStr(info, "setDevType", DEV_TYPE);
                setStr(info, "setDevVersion", "1.0");
                Log.i(TAG, "onConnected: DeviceInfo 设置完成 devType=" + DEV_TYPE + " width=" + G4_PRINT_WIDTH);
            } else {
                Log.w(TAG, "onConnected: currentDeviceInfo 为 null，跳过 DeviceInfo 设置");
            }

            // 咕咕机不用喵喵机那套 0207/A5/17 协议，这里把协议号复位成 0，避免走到 A5 分支
            invokeStatic("com.paperang.libprinter.printer.device.protocol.ProtocolParser",
                    "setProtocol", new Class[]{int.class}, new Object[]{0});

            // 用 access$1200 合成方法调 private doConnSuccess（1 = 成功）
            invokeStatic2("com.paperang.libprinter.printer.connect.bluetooth.manage.BluetoothManager",
                    "access$1200",
                    new Class[]{managerClass(), int.class, String.class, String.class},
                    new Object[]{manager, 1, "G4", "G4"});
            Log.i(TAG, "onConnected: doConnSuccess 已调用");

            // 连接初始化完成后主动握手一次，让 G4 把设备信息帧（cmd=0x01）发上来，
            // 其中含电量原始值与自动关机时间，供设备信息页使用。
            requestDeviceInfo(manager);
        } catch (Throwable t) {
            Log.e(TAG, "onConnected 失败", t);
        }
    }

    private static Class<?> managerClass() {
        try {
            return Class.forName("com.paperang.libprinter.printer.connect.bluetooth.manage.BluetoothManager");
        } catch (Throwable t) {
            return Object.class;
        }
    }

    // ======================== 打印入口 ========================

    /**
     * 打印一张图片（对应喵喵机 sendImage 的 G4 分支）。
     *
     * @param manager  喵喵机 BluetoothManager 实例
     * @param bitmap   待打印位图
     * @param listener OnDevPrintStatusListener 实例，可为 null
     * @param copies   份数
     */
    public static void printImage(final Object manager, final Bitmap bitmap,
                                  final Object listener, final int copies) {
        if (bitmap == null) {
            Log.e(TAG, "printImage: bitmap 为 null");
            fail(listener, -10, "No data to printer");
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    int n = Math.max(1, copies);
                    for (int i = 0; i < n; i++) {
                        Log.i(TAG, "printImage: 第 " + (i + 1) + "/" + n + " 份，位图 "
                                + bitmap.getWidth() + "x" + bitmap.getHeight());
                        Bitmap scaled = G4Bitmap.scaleToWidth(bitmap, G4_PRINT_WIDTH);
                        byte[] bmp = G4Bitmap.toBmp(scaled, true, PRINT_BOLD);
                        if (bmp == null || bmp.length == 0) {
                            fail(listener, -13, "bmp 编码失败");
                            return;
                        }
                        Log.i(TAG, "printImage: BMP 长度 " + bmp.length);
                        doPrint(manager, bmp);
                    }
                    Log.i(TAG, "printImage: 全部数据发送完成");
                    finish(listener);
                } catch (Throwable t) {
                    Log.e(TAG, "printImage 异常", t);
                    fail(listener, -1004, String.valueOf(t.getMessage()));
                }
            }
        }, "G4PrintImage").start();
    }

    /**
     * 直接打印原始字节（对应喵喵机 sendRawData）。
     *
     * 喵喵机的 raw data 是纯 1bpp 位图数据（HprtUtil.createPrintBitmapData 的输出），
     * 没有 BMP 头；而咕咕机 G4 的图片帧要的是完整 BMP 文件（GTx util/a.java 会先
     * 用 BMPFile.createBMPArray 加上 62 字节头）。所以这里两种都支持：
     *   - 已经以 "BM" 开头的，直接发；
     *   - 否则按 DeviceInfo 的打印宽度补 BMP 头再发。
     */
    public static void printRaw(final Object manager, final byte[] raw,
                                final Object listener, final int copies) {
        if (raw == null || raw.length == 0) {
            Log.e(TAG, "printRaw: 数据为空");
            fail(listener, -10, "No data to printer");
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    byte[] payload = wrapRawToBmp(manager, raw);
                    int n = Math.max(1, copies);
                    for (int i = 0; i < n; i++) {
                        Log.i(TAG, "printRaw: 第 " + (i + 1) + "/" + n + " 份，数据长度 " + payload.length);
                        doPrint(manager, payload);
                    }
                    finish(listener);
                } catch (Throwable t) {
                    Log.e(TAG, "printRaw 异常", t);
                    fail(listener, -1004, String.valueOf(t.getMessage()));
                }
            }
        }, "G4PrintRaw").start();
    }

    /** 把喵喵机的纯位图数据补成 G4 需要的 BMP；已经是 BMP 就原样返回 */
    private static byte[] wrapRawToBmp(Object manager, byte[] raw) {
        if (raw.length > 2 && (raw[0] & 0xFF) == 'B' && (raw[1] & 0xFF) == 'M') {
            Log.i(TAG, "wrapRawToBmp: 输入已是 BMP，直接使用");
            return raw;
        }
        int width = G4_PRINT_WIDTH;
        Object info = getField(manager, "currentDeviceInfo");
        if (info != null) {
            try {
                Method g = info.getClass().getMethod("getDevPrintWidth");
                Object v = g.invoke(info);
                if (v instanceof Integer && ((Integer) v) > 0) width = (Integer) v;
            } catch (Throwable t) {
                Log.w(TAG, "wrapRawToBmp: 读 devPrintWidth 失败，用默认 " + width);
            }
        }
        int srcRowBytes = ((width + 31) / 32) * 4;
        if (srcRowBytes <= 0 || raw.length % srcRowBytes != 0) {
            Log.w(TAG, "wrapRawToBmp: 数据长度 " + raw.length + " 不是行宽 " + srcRowBytes + " 的整数倍，按原样发送");
            return raw;
        }
        int height = raw.length / srcRowBytes;
        Log.i(TAG, "wrapRawToBmp: 按 " + width + "x" + height + " 补 BMP 头");
        return G4Bitmap.bmpFromRaw(raw, width, height);
    }

    /**
     * 真正的发送实现。根据 2026-11-04 咕咕机官方 app 的 HCI 抓包逐字节校准：
     *
     *   静默 2x1024 零字节
     *   -> cmd=0x03 + tlv(0x0E,{0x01})          打印前导（9 字节）
     *   -> cmd=0x04 数据帧 x N                  tlv(0x0B)=N, tlv(0x0C)=1..N, tlv(0x16)={0}, tlv(0x08)=chunk
     *   -> 等 G4 回 cmd=0x04 短回执（23 字节，含 tlv(0x0E) 与 tlv(0x06)）
     *
     * 抓包实测的 23 字节回执：aa 13 00 04 0b 02 00 30 00 0c 02 00 30 00 0e 01 00 01 06 01 00 00 ad
     */
    private static void doPrint(Object manager, byte[] data) throws Exception {
        // 1) 静默两包 1024 零字节（GTx i.a() 的原逻辑；抓包 HOST 流开头也有 ~2047 字节零填充）
        byte[] silence = new byte[G4Proto.PKG_SIZE];
        for (int i = 0; i < 2; i++) {
            write(manager, silence);
            Thread.sleep(100L);
        }

        // 2) 打印浓度：发一次「新浓度」设置（cmd=0x19，对应 GTx setPrintDeepNew / d.a(4, val)）
        //    抓包里没出现这条，是因为官方 app 在设置页提前设过、设备端已持久化。
        //    我们每次都补发一次，保证「默认最大浓度」，且不等回执（发了不阻塞打印）。
        try {
            byte[] density = G4Proto.settingValue(4, PRINT_DENSITY);
            Log.i(TAG, "doPrint: 发打印浓度 val=" + PRINT_DENSITY + " " + G4Proto.hex(density));
            write(manager, density);
            Thread.sleep(60L);
        } catch (Throwable t) {
            Log.w(TAG, "doPrint: 浓度设置失败（继续打印）", t);
        }

        // 3) 打印前导：cmd=0x03, tlv(0x0E, {1})
        //    抓包帧：aa 05 00 03 0e 01 00 01 3e
        byte[] preamble = G4Proto.setting(G4Proto.CMD_SEQ, new byte[]{0x01});
        Log.i(TAG, "doPrint: 发打印前导 " + G4Proto.hex(preamble));
        write(manager, preamble);
        Thread.sleep(80L);

        // 4) 分包发送
        int total = data.length / G4Proto.PKG_SIZE
                + (data.length % G4Proto.PKG_SIZE != 0 ? 1 : 0);
        Log.i(TAG, "doPrint: BMP " + data.length + " 字节，共 " + total + " 包");
        byte[] flags = G4Proto.concat(
                G4Proto.flagLongPicture(false),
                G4Proto.flagNoHeader(false),
                G4Proto.flagNoFooter(false));
        int curNo = 1;
        long t0 = SystemClock.elapsedRealtime();
        for (int i = 0; i < total; i++) {
            int off = i * G4Proto.PKG_SIZE;
            int len = Math.min(data.length - off, G4Proto.PKG_SIZE);
            byte[] chunk = new byte[len];
            System.arraycopy(data, off, chunk, 0, len);
            // 【抓包校准】startNo = 本组总包数，不是 0
            byte[] frame = G4Proto.imageFrame(total, curNo, flags, chunk);
            write(manager, frame);
            if (i == 0 || i == total - 1) {
                Log.i(TAG, "doPrint: 包 " + (i + 1) + "/" + total + " curNo=" + curNo
                        + " chunkLen=" + len + " frameLen=" + frame.length
                        + " hex=" + G4Proto.hex(frame).substring(0, Math.min(80, frame.length * 2)));
            } else {
                Log.d(TAG, "doPrint: 包 " + (i + 1) + "/" + total + " curNo=" + curNo
                        + " chunkLen=" + len + " frameLen=" + frame.length);
            }
            curNo++;
            // 抓包实测帧间隔 p10=60ms / p50=308ms，G4 有流控。
            // 这里给 60ms 让 RFCOMM 缓冲跟得上，写操作本身若被流控会阻塞在 write() 里。
            Thread.sleep(60L);
        }
        Log.i(TAG, "doPrint: " + total + " 包写入完成，耗时 " + (SystemClock.elapsedRealtime() - t0) + "ms");

        // 5) 等回执
        //    抓包实测：48 包约 15 秒打完 → 回执到来。小图给 15 秒下限，大图按包数放宽，上限 60 秒。
        //    超时不当失败（打印可能已经成功，只是回执丢了），继续下一段。
        long timeout = Math.min(PRINT_TIMEOUT_MS, Math.max(15000L, (long) total * 1500L));
        waitAck(total, timeout);
    }

    // ======================== 回执处理 ========================

    private static volatile boolean ackReceived = false;
    private static volatile int ackCount = 0;
    /** 设备回执里带回的包总数（tlv 0x0C），用于和本次发送的 total 对齐 */
    private static volatile int ackTotalNo = 0;

    private static void waitAck(int expectTotal) {
        waitAck(expectTotal, PRINT_TIMEOUT_MS);
    }

    private static void waitAck(int expectTotal, long timeoutMs) {
        ackReceived = false;
        ackTotalNo = 0;
        long t0 = SystemClock.elapsedRealtime();
        long deadline = t0 + timeoutMs;
        while (!ackReceived && SystemClock.elapsedRealtime() < deadline) {
            try {
                Thread.sleep(100L);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                return;
            }
        }
        long cost = SystemClock.elapsedRealtime() - t0;
        if (ackReceived) {
            Log.i(TAG, "waitAck: 收到打印回执，耗时 " + cost + "ms，回执包号=" + ackTotalNo
                    + "，本组包数=" + expectTotal
                    + (ackTotalNo == expectTotal ? " 匹配" : " 不匹配"));
        } else {
            Log.w(TAG, "waitAck: 等待打印回执超时（" + (timeoutMs / 1000) + "s，"
                    + cost + "ms）");
        }
    }

    /**
     * 由 DataAnalyzeUtil.compositeDataBytes 最前面拦截 0xAA 帧后调用。
     *
     * 【抓包校准】帧总长 = 4 + len，不是 5 + len。
     * len 字段 = cmd(1) + data 的长度；整帧 = 0xAA + len(2) + cmd(1) + data + 校验(1)。
     */
    public static void onRecv(byte[] data) {
        if (data == null || data.length < 5) return;
        int len = G4Proto.u16(data, 1);
        int total = 4 + len;
        if (data.length < total) {
            Log.w(TAG, "onRecv: 帧长度不足 need=" + total + " got=" + data.length
                    + " hex=" + G4Proto.hex(data));
            return;
        }
        // 校验：所有字节累加 == 0
        int sum = 0;
        for (int i = 0; i < total; i++) sum = (sum + (data[i] & 0xFF)) & 0xFF;
        byte[] f = new byte[total];
        System.arraycopy(data, 0, f, 0, total);
        if (sum != 0) {
            Log.w(TAG, "onRecv: 校验失败 sum=" + sum + " hex=" + G4Proto.hex(f));
            return;
        }
        int cmd = f[3] & 0xFF;
        if (cmd == G4Proto.CMD_PRINT) {
            handlePrintReply(f);
        } else if (cmd == G4Proto.CMD_HAND) {
            handleDeviceInfo(f);
        } else {
            Log.i(TAG, "onRecv: cmd=0x" + Integer.toHexString(cmd) + " len=" + total
                    + " hex=" + G4Proto.hex(f));
        }
    }

    /**
     * 打印回执：cmd=0x04，抓包实测 23 字节
     *   aa 13 00 04 0b 02 00 30 00 0c 02 00 30 00 0e 01 00 01 06 01 00 00 ad
     * 即 tlv(0x0B)=startNo, tlv(0x0C)=curNo(=总包数), tlv(0x0E)={1}, tlv(0x06)={0}
     */
    private static void handlePrintReply(byte[] f) {
        int startNo = -1, curNo = -1;
        boolean hasSeq = false, hasTail = false;
        int i = 4;
        while (i + 3 <= f.length - 1) {
            int c = f[i] & 0xFF;
            int ln = (f[i + 1] & 0xFF) | ((f[i + 2] & 0xFF) << 8);
            int vOff = i + 3;
            if (vOff + ln > f.length) break;
            if (c == G4Proto.CMD_START_NO && ln >= 2) {
                startNo = (f[vOff] & 0xFF) | ((f[vOff + 1] & 0xFF) << 8);
            } else if (c == G4Proto.CMD_CUR_NO && ln >= 2) {
                curNo = (f[vOff] & 0xFF) | ((f[vOff + 1] & 0xFF) << 8);
            } else if (c == G4Proto.CMD_SEQ) {
                hasSeq = true;
            } else if (c == G4Proto.CMD_TAIL) {
                hasTail = true;
            } else if (c == G4Proto.CMD_IMAGE) {
                // 有些固件在回执里带回图片段，忽略
            }
            i = vOff + ln;
        }
        if (hasSeq && hasTail && curNo >= 0) {
            ackReceived = true;
            ackTotalNo = curNo;
            ackCount++;
            Log.i(TAG, "handlePrintReply: 打印完成回执 startNo=" + startNo + " curNo=" + curNo);
        } else {
            Log.i(TAG, "handlePrintReply: 非完成回执（可能是分块中间回执）startNo=" + startNo
                    + " curNo=" + curNo + " hasSeq=" + hasSeq + " hasTail=" + hasTail
                    + " hex=" + G4Proto.hex(f));
        }
    }

    /**
     * 设备信息帧：cmd=0x01，抓包实测 83 字节，TLV 已解出
     *   0xFF={02} 0x01={25} 0x02={14} 0x03={01} 0x04={4a} 0x05={01}
     *   0x06={00} 0x13={1e} 0x14=8字节 0x0F=ASCII 序列号
     * 对应电量原始值 0x04（74 -> 查表 30%）、自动关机 0x13（30 分钟）、SN 0x0F。
     * 这里解析出来打日志并缓存，供设备信息页适配使用。
     */
    private static void handleDeviceInfo(byte[] f) {
        int i = 4;
        int voltage = -1, status = -1, rawBattery = -1, autoOff = -1;
        String sn = null;
        while (i + 3 <= f.length - 1) {
            int c = f[i] & 0xFF;
            int ln = (f[i + 1] & 0xFF) | ((f[i + 2] & 0xFF) << 8);
            int vOff = i + 3;
            if (vOff + ln > f.length) break;
            if (c == 0x01 && ln >= 1) voltage = f[vOff] & 0xFF;
            else if (c == 0x02 && ln >= 1) status = f[vOff] & 0xFF;
            else if (c == 0x04 && ln >= 1) rawBattery = f[vOff] & 0xFF;
            else if (c == 0x13 && ln >= 1) autoOff = f[vOff] & 0xFF;
            else if (c == 0x0F && ln >= 1) {
                int end = vOff;
                while (end < vOff + ln && f[end] != 0) end++;
                sn = new String(f, vOff, end - vOff);
            }
            i = vOff + ln;
        }
        deviceVoltage = voltage;
        deviceRawBattery = rawBattery;
        deviceAutoOffMin = autoOff;
        deviceSn = sn;
        deviceInfoReady = true;
        Log.i(TAG, "handleDeviceInfo: 电压x10=" + voltage + " 状态=" + status
                + " 电量原始值=" + rawBattery + " -> " + batteryPercent(rawBattery) + "%"
                + " 自动关机=" + autoOff + "分钟 SN=" + sn);
    }

    /** GTx HandTask.initElectricValue() 的电量查表，逐字抄自 SDK */
    public static int batteryPercent(int raw) {
        if (raw < 0) return -1;
        switch (raw) {
            case 81: return 100;
            case 80: return 90;
            case 79: return 80;
            case 78: return 70;
            case 77: return 60;
            case 76: return 50;
            case 75: return 40;
            case 74: return 30;
            case 73: return 20;
            case 72: return 15;
            case 71: return 10;
            default: break;
        }
        if (raw <= 71) return 10;
        if (raw <= 78) return 10 + (raw - 68) * 7;
        if (raw == 79) return 90;
        if (raw == 80) return 95;
        return 100;
    }

    // 设备信息缓存（供后续设备信息页适配注入点读取）
    public static volatile int deviceVoltage = -1;
    public static volatile int deviceRawBattery = -1;
    public static volatile int deviceAutoOffMin = -1;
    public static volatile String deviceSn = null;
    public static volatile boolean deviceInfoReady = false;

    /** 主动向 G4 要一次设备信息（手机发握手帧，G4 回 cmd=0x01 信息帧） */
    public static void requestDeviceInfo(final Object manager) {
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    byte[] h = G4Proto.hand();
                    Log.i(TAG, "requestDeviceInfo: 发握手 " + G4Proto.hex(h));
                    write(manager, h);
                } catch (Throwable t) {
                    Log.w(TAG, "requestDeviceInfo 失败: " + t);
                }
            }
        }, "G4Hand").start();
    }

    /**
     * 供 DeviceManageActivity.getBatteryLevel() 最前面调用。
     *
     * 喵喵机这个页面靠 BluetoothApi.getBatteryLevel() 发自己的 0207 电量查询帧，
     * 该帧已被 filterSend 丢弃，回调永远不会来，所以电量/自动关机一直是空。
     * 这里改为：向 G4 发握手帧取设备信息，拿到后用页面自己的 setBatteryText /
     * setAutoOffTimeText 填进去（这两个方法都是 public final，可直接反射调用）。
     *
     * @return true 表示已接管，调用方应直接 return
     */
    public static boolean onBatteryRequest(final Object activity) {
        if (!isG4Connected2(activity)) {
            Log.d(TAG, "onBatteryRequest: 不是 G4，走喵喵机原流程");
            return false;
        }
        Log.i(TAG, "onBatteryRequest: G4 接管电量查询");
        postTarget = activity;
        new Thread(BATTERY_TASK, "G4Battery").start();
        return true;
    }

    /**
     * 类级 Runnable（不写成方法内匿名类）：
     * d8 8.2.2 处理「方法内匿名类里再 new 匿名 Runnable」时会内部崩溃
     * （NullPointerException in r8.graph.u2），所以这里把任务提到类级，单层结构。
     */
    private static final Runnable BATTERY_TASK = new Runnable() {
        @Override
        public void run() {
            try {
                requestDeviceInfoSync();
                long start = SystemClock.elapsedRealtime();
                // 最少等 800ms：getBatteryLevel() 是在 DeviceManageActivity.initData() 里调的，
                // 那时 cdivBatteryDisplay / cdivPowerOffTime 可能还没绑定，太快回填会 NPE 或丢值。
                long minDelay = 800L;
                long deadline = start + 3500L;
                while (SystemClock.elapsedRealtime() < deadline) {
                    if (deviceInfoReady && SystemClock.elapsedRealtime() - start >= minDelay) break;
                    Thread.sleep(100L);
                }
                if (!deviceInfoReady) {
                    Log.w(TAG, "onBatteryRequest: 等待设备信息超时");
                    return;
                }
                Log.i(TAG, "onBatteryRequest: 拿到电量原始值 " + deviceRawBattery
                        + " -> " + batteryPercent(deviceRawBattery) + "% 自动关机 "
                        + deviceAutoOffMin + "分钟");
                postToMain(FILL_TASK);
            } catch (Throwable t) {
                Log.w(TAG, "onBatteryRequest 失败: " + t);
            }
        }
    };

    /** 类级 Runnable：把缓存里的电量/自动关机回填到设备信息页 */
    private static final Runnable FILL_TASK = new Runnable() {
        @Override
        public void run() {
            Object a = postTarget;
            if (a == null) return;
            int pct = batteryPercent(deviceRawBattery);
            if (pct >= 0) {
                invokeOn(a, "setBatteryText", new Class[]{int.class}, pct);
            }
            if (deviceAutoOffMin >= 0) {
                // 【单位换算】G4 回包 tlv(0x13) 是「分钟」（GTx GTXDeviceInfo.shutDown 直接用，
                // demo 里 VALUE_SHUTDOWN_TIME_30=30 也是分钟）。
                // 但喵喵机 setAutoOffTimeText(int) 内部走 SelectorConstants.getOffTimeMsg()，
                // 那个 switch 认的是「秒」：0/60/180/300/600/1200/1800/3600/10800/18000/36000，
                // 不在表里就返回 "" 然后直接 return，界面什么都不显示。所以这里必须乘以 60。
                int seconds = deviceAutoOffMin * 60;
                Log.i(TAG, "FILL_TASK: 自动关机 " + deviceAutoOffMin + " 分钟 -> 传秒 " + seconds);
                invokeOn(a, "setAutoOffTimeText", new Class[]{int.class}, seconds);
            }
        }
    };

    private static volatile Object postTarget = null;

    /** 用 BluetoothManager 单例同步发一次握手 */
    private static void requestDeviceInfoSync() {
        try {
            Class<?> c = Class.forName("com.paperang.libprinter.printer.connect.bluetooth.manage.BluetoothManager");
            Method g = c.getMethod("getInstance");
            Object mgr = g.invoke(null);
            if (mgr == null) return;
            byte[] h = G4Proto.hand();
            Log.i(TAG, "requestDeviceInfoSync: 发握手 " + G4Proto.hex(h));
            write(mgr, h);
        } catch (Throwable t) {
            Log.w(TAG, "requestDeviceInfoSync 失败: " + t);
        }
    }

    private static void postToMain(final Runnable r) {
        try {
            Class<?> looperCls = Class.forName("android.os.Looper");
            Object main = looperCls.getMethod("getMainLooper").invoke(null);
            Class<?> handlerCls = Class.forName("android.os.Handler");
            Object handler = handlerCls.getConstructor(looperCls).newInstance(main);
            handlerCls.getMethod("post", Runnable.class).invoke(handler, new MainPost(r));
        } catch (Throwable t) {
            Log.w(TAG, "postToMain 失败，直接执行: " + t);
            try { r.run(); } catch (Throwable t2) { Log.w(TAG, "直接执行也失败: " + t2); }
        }
    }

    /** 单层包装类（避开 d8 的匿名类嵌套崩溃） */
    private static final class MainPost implements Runnable {
        private final Runnable inner;

        MainPost(Runnable inner) {
            this.inner = inner;
        }

        @Override
        public void run() {
            try {
                inner.run();
            } catch (Throwable t) {
                Log.w(TAG, "主线程回填失败: " + t);
            }
        }
    }

    /** 从 currentDeviceInfo.devType 反推是否 G4（用于没有 manager 参数的注入点） */
    private static boolean isG4Connected2(Object any) {
        try {
            Class<?> c = Class.forName("com.paperang.libprinter.printer.connect.bluetooth.manage.BluetoothManager");
            Object mgr = c.getMethod("getInstance").invoke(null);
            if (mgr == null) return false;
            if (isG4Device(mgr)) return true;
            Object info = getField(mgr, "currentDeviceInfo");
            if (info != null) {
                Object t = callNoArg(info, "getDevType");
                return DEV_TYPE.equals(t);
            }
        } catch (Throwable t) {
            Log.w(TAG, "isG4Connected2 失败: " + t);
        }
        return false;
    }

    /**
     * 供 ViewPageCaptureHelper.startPrepare() 调用。
     *
     * 背景：startPrepare 里算完 scale = targetImgWidth / viewContentWidth 之后有一句
     *   if (scale < 1.0f) scale = 1.0f;
     * 把缩小钳制掉了（喵喵机只允许放大不允许缩小）。于是 1008 宽的界面永远按 1008 截图，
     * 事后才被压到 576，文字是位图重采样出来的，边缘发虚。
     *
     * 对 G4 放开这个钳制后，View 会直接以 576/1008 的比例矢量重绘到 576 宽位图里，
     * 文字在 576 宽度下重新光栅化 —— 物理尺寸不变（1.75 屏幕像素 = 1 打印点），
     * 但边缘是原生的，不再有重采样糊边。
     *
     * 非 G4 设备一律返回 false，行为与原来完全一致。
     */
    public static boolean allowDownscale() {
        try {
            Class<?> c = Class.forName("com.paperang.libprinter.printer.connect.bluetooth.manage.BluetoothManager");
            Object mgr = c.getMethod("getInstance").invoke(null);
            if (mgr == null) return false;
            if (!isG4Device(mgr)) return false;
            Object info = getField(mgr, "currentDeviceInfo");
            if (info != null) {
                Object t = callNoArg(info, "getDevType");
                boolean ok = DEV_TYPE.equals(t);
                Log.i(TAG, "allowDownscale: 当前是 G4(devType=" + t + ")，允许按 576 原生渲染 -> " + ok);
                return ok;
            }
            Log.w(TAG, "allowDownscale: currentDeviceInfo 为 null");
        } catch (Throwable t) {
            Log.w(TAG, "allowDownscale 失败: " + t);
        }
        return false;
    }

    /**
     * 供 MainTabLayerPresenter.checkUpgrade() 最前面调用，返回 true 表示屏蔽本次升级检查。
     * 用户要求去掉自动更新：把 checkUpgrade 整个短路掉，不发那次网络请求。
     */
    public static boolean shouldSkipUpgradeCheck() {
        Log.i(TAG, "shouldSkipUpgradeCheck: 已屏蔽 app 自动更新检查");
        return true;
    }

    // ======================== 发送 ========================

    /** 通过喵喵机的 SendMsgThread_Bluetooth.write 写 socket */
    private static void write(Object manager, byte[] data) throws Exception {
        Object thread = getField(manager, "sendMsgThread");
        if (thread == null) {
            throw new IllegalStateException("sendMsgThread 为 null（socket 未就绪）");
        }
        Method m = thread.getClass().getMethod("write", byte[].class);
        m.invoke(thread, (Object) data);
    }

    // ======================== 回调 ========================

    private static void finish(Object listener) {
        if (listener == null) {
            Log.i(TAG, "finish: listener 为 null");
            return;
        }
        invokeOn(listener, "onDevDataSendFinish", new Class[]{});
        invokeOn(listener, "onDevPrintFinish", new Class[]{});
    }

    private static void fail(Object listener, int code, String msg) {
        Log.e(TAG, "fail: code=" + code + " msg=" + msg);
        if (listener == null) return;
        invokeOn(listener, "onDevDataSendFailed",
                new Class[]{int.class, String.class}, new Object[]{code, msg});
    }

    private static void invokeOn(Object target, String name, Class<?>[] sig, Object... args) {
        try {
            Method m = target.getClass().getMethod(name, sig);
            m.invoke(target, args);
        } catch (Throwable t) {
            Log.w(TAG, "回调 " + name + " 调用失败: " + t);
        }
    }

    // ======================== 反射工具 ========================

    private static Object getField(Object target, String name) {
        if (target == null) return null;
        try {
            Field f = target.getClass().getField(name);
            return f.get(target);
        } catch (Throwable t) {
            Log.w(TAG, "读字段 " + name + " 失败: " + t);
            return null;
        }
    }

    private static void setInt(Object target, String setter, int v) {
        try {
            Method m = target.getClass().getMethod(setter, int.class);
            m.invoke(target, v);
        } catch (Throwable t) {
            Log.w(TAG, "调用 " + setter + " 失败: " + t);
        }
    }

    private static void setStr(Object target, String setter, String v) {
        try {
            Method m = target.getClass().getMethod(setter, String.class);
            m.invoke(target, v);
        } catch (Throwable t) {
            Log.w(TAG, "调用 " + setter + " 失败: " + t);
        }
    }

    private static void setBool(Object target, String setter, boolean v) {
        try {
            Method m = target.getClass().getMethod(setter, boolean.class);
            m.invoke(target, v);
        } catch (Throwable t) {
            Log.w(TAG, "调用 " + setter + " 失败: " + t);
        }
    }

    private static void invokeStatic(String cls, String name, Class<?>[] sig, Object[] args) {
        try {
            Class<?> c = Class.forName(cls);
            Method m = c.getMethod(name, sig);
            m.invoke(null, args);
        } catch (Throwable t) {
            Log.w(TAG, "静态调用 " + cls + "." + name + " 失败: " + t);
        }
    }

    private static void invokeStatic2(String cls, String name, Class<?>[] sig, Object[] args) {
        try {
            Class<?> c = Class.forName(cls);
            Method m = c.getMethod(name, sig);
            m.invoke(null, args);
        } catch (Throwable t) {
            Log.w(TAG, "合成方法调用 " + cls + "." + name + " 失败: " + t);
        }
    }

    /** 供日志用：当前是否已连上 G4 */
    public static boolean isG4Connected(Object manager) {
        try {
            Object info = getField(manager, "currentDeviceInfo");
            if (info == null) return false;
            Method m = info.getClass().getMethod("getDevType");
            Object t = m.invoke(info);
            return DEV_TYPE.equals(t);
        } catch (Throwable t) {
            return false;
        }
    }

    // ======================== 分页打印（截屏打印的实际路径） ========================

    /**
     * 分页打印接管。
     *
     * 背景（2026-11-05 真机日志定位）：
     *   喵喵机实际打印走的是 BasePartitionCapturePrintTask -> printPartitiveDitherBitmap
     *   -> BluetoothManager.sendPartitiveImage（截屏逐页）-> sendPartitiveFileList。
     *   而 sendPartitiveFileList 里：
     *       brand == 0 -> sendByteFileListPartition_Paperang
     *       brand == 1 -> sendByteFileListPartition_iBang
     *       否则       -> return          // G4 的 brand 是 -1，一个字节都不发
     *   所以之前注入在 sendImage / sendRawData 上的分支永远不会被走到。
     *
     * 这里直接接管 sendPartitiveImage：
     *   1) 在主线程逐页调用 listener.onSendPartitiveBmp(i) 截图（和原实现一样在主线程截）
     *   2) 工作线程里逐页 scaleToWidth(576) -> toBmp -> doPrint
     *
     * @return true 表示已接管（调用方必须 return，不要再走原逻辑）；false 表示不是 G4，走原逻辑
     */
    public static boolean printPartitive(final Object manager, final Object listener,
                                         final int pages, final int copies) {
        if (!isG4Device(manager)) return false;
        if (listener == null) {
            Log.e(TAG, "printPartitive: listener 为 null，无法截图");
            return true;
        }
        Log.i(TAG, "printPartitive: G4 接管分页打印，页数=" + pages + " 份数=" + copies);
        if (pages <= 0) {
            Log.e(TAG, "printPartitive: 页数为 " + pages + "，直接按失败回调");
            fail(listener, -10, "No data to printer");
            return true;
        }
        postToMain(new PartitionCollect(manager, listener, pages, copies));
        return true;
    }

    /** 主线程阶段：逐页截图，收集完再起工作线程发送 */
    private static final class PartitionCollect implements Runnable {
        private final Object manager;
        private final Object listener;
        private final int pages;
        private final int copies;

        PartitionCollect(Object manager, Object listener, int pages, int copies) {
            this.manager = manager;
            this.listener = listener;
            this.pages = pages;
            this.copies = copies;
        }

        @Override
        public void run() {
            List<Bitmap> list = new ArrayList<Bitmap>();
            Method grab = null;
            try {
                grab = listener.getClass().getMethod("onSendPartitiveBmp", int.class);
            } catch (Throwable t) {
                Log.e(TAG, "printPartitive: 找不到 onSendPartitiveBmp: " + t);
                fail(listener, -1004, "onSendPartitiveBmp not found");
                return;
            }
            for (int i = 0; i < pages; i++) {
                try {
                    Object bmp = grab.invoke(listener, i);
                    if (bmp instanceof Bitmap) {
                        // 关键：ViewPageCaptureHelper.onCaptureBmp() 每一页都复用同一个
                        // tempBitmap 对象（内部 setHeight + captureTargetBitmap 重画），
                        // 直接存引用会让所有页指向同一张位图，拼长图时内容全变成最后一页。
                        // 因此必须在这里立刻深拷贝一份。
                        Bitmap src = (Bitmap) bmp;
                        Bitmap snapshot = src.copy(Bitmap.Config.ARGB_8888, false);
                        if (snapshot == null) {
                            snapshot = Bitmap.createBitmap(src.getWidth(), src.getHeight(),
                                    Bitmap.Config.ARGB_8888);
                            android.graphics.Canvas c = new android.graphics.Canvas(snapshot);
                            c.drawColor(android.graphics.Color.WHITE);
                            c.drawBitmap(src, 0.0f, 0.0f, null);
                        }
                        list.add(snapshot);
                        Log.i(TAG, "printPartitive: 第 " + (i + 1) + "/" + pages + " 页截图 "
                                + snapshot.getWidth() + "x" + snapshot.getHeight()
                                + "（已拷贝）");
                    } else {
                        Log.w(TAG, "printPartitive: 第 " + (i + 1) + "/" + pages + " 页返回空");
                    }
                } catch (Throwable t) {
                    Log.e(TAG, "printPartitive: 第 " + (i + 1) + "/" + pages + " 页截图异常", t);
                }
            }
            Log.i(TAG, "printPartitive: 共截到 " + list.size() + "/" + pages + " 页，开始发送");
            if (list.isEmpty()) {
                fail(listener, -13, "capture empty");
                return;
            }
            try {
                new Thread(new PartitionSend(manager, listener, list, copies), "G4PrintPartSend").start();
            } catch (Throwable t) {
                Log.e(TAG, "printPartitive: 起发送线程失败", t);
                fail(listener, -1004, String.valueOf(t.getMessage()));
            }
        }
    }

    /** 工作线程阶段：所有页纵向拼成一张长图，只走一次 doPrint */
    private static final class PartitionSend implements Runnable {
        private final Object manager;
        private final Object listener;
        private final List<Bitmap> pages;
        private final int copies;

        PartitionSend(Object manager, Object listener, List<Bitmap> pages, int copies) {
            this.manager = manager;
            this.listener = listener;
            this.pages = pages;
            this.copies = copies;
        }

        @Override
        public void run() {
            try {
                int n = Math.max(1, copies);
                // 【抓包校准】官方 app 把整张长图作为「一个」BMP 一次发完
                // （224335 抓包：startNo=48 那一组 payload 48734 字节 = 单张 BMP，w=576 h=676）。
                // 之前每页各发一次 doPrint，每页都重走「静默→前导→分包→等回执」，导致
                // 长纸条打印不完整、且内容重复。这里改成先纵向拼接，一次发完。
                Bitmap merged = mergeVertically(pages);
                if (merged == null) {
                    Log.e(TAG, "printPartitive: 纵向拼接失败");
                    fail(listener, -13, "merge failed");
                    return;
                }
                Log.i(TAG, "printPartitive: 拼成一张长图 " + merged.getWidth() + "x" + merged.getHeight()
                        + "（" + pages.size() + " 页）");

                List<byte[]> bmps = buildBmps(merged);
                Log.i(TAG, "printPartitive: 切成 " + bmps.size() + " 段发送");
                int ok = 0;
                for (int c = 0; c < n; c++) {
                    for (int i = 0; i < bmps.size(); i++) {
                        byte[] bmp = bmps.get(i);
                        if (bmp == null || bmp.length == 0) {
                            Log.e(TAG, "printPartitive: 第 " + (i + 1) + " 段 BMP 编码失败");
                            continue;
                        }
                        Log.i(TAG, "printPartitive: 发送 第 " + (c + 1) + "/" + n + " 份 第 "
                                + (i + 1) + "/" + bmps.size() + " 段 BMP " + bmp.length + " 字节");
                        doPrint(manager, bmp);
                        ok++;
                    }
                }
                Log.i(TAG, "printPartitive: 全部发送完成，成功 " + ok + " 段次");
                finish(listener);
            } catch (Throwable t) {
                Log.e(TAG, "printPartitive 发送异常", t);
                fail(listener, -1004, String.valueOf(t.getMessage()));
            }
        }
    }

    /**
     * 单张 BMP 的高度上限：超过才切成多段。
     *
     * 【抓包校准】官方 app 每次都把整张长图作为「一个」BMP 发完
     * （224335 抓包：48 包 = 单张 BMP，576×676；8 包 = 单张 BMP，576×100）。
     * 所以常规文档必须一次发完，不能按页切 —— 按页切正是之前「打印不完整 + 内容重复」的根因。
     *
     * 20000 行 ≈ 1.44MB BMP ≈ 1400 包，远超实际长文档（3 页截图拼起来约 3840 行 = 271 包）。
     * 只有极端长图才会走到分段。
     */
    private static final int MAX_SEGMENT_HEIGHT = 20000;

    /** 拼接后的总高度上限，防止长文档拼接时 OOM */
    private static final int MAX_MERGE_HEIGHT = 24000;

    /**
     * 把多页纵向拼成一张长图。
     * 每页先等比缩放到 576 宽，再按原始高度依次堆叠。
     */
    private static Bitmap mergeVertically(List<Bitmap> pages) {
        if (pages == null || pages.isEmpty()) return null;
        List<Bitmap> scaled = new ArrayList<Bitmap>();
        int totalH = 0;
        for (int i = 0; i < pages.size(); i++) {
            Bitmap src = pages.get(i);
            if (src == null || src.getWidth() <= 0 || src.getHeight() <= 0) continue;
            Bitmap s = G4Bitmap.scaleToWidth(src, G4_PRINT_WIDTH);
            scaled.add(s);
            totalH += s.getHeight();
        }
        if (scaled.isEmpty() || totalH <= 0) return null;
        if (scaled.size() == 1 && totalH <= MAX_MERGE_HEIGHT) return scaled.get(0);
        if (totalH > MAX_MERGE_HEIGHT) {
            Log.w(TAG, "mergeVertically: 总高 " + totalH + " 超过上限 " + MAX_MERGE_HEIGHT
                    + "，截断到上限（超出部分不打印）");
            totalH = MAX_MERGE_HEIGHT;
        }
        try {
            Bitmap out = Bitmap.createBitmap(G4_PRINT_WIDTH, totalH, Bitmap.Config.ARGB_8888);
            android.graphics.Canvas canvas = new android.graphics.Canvas(out);
            // 白底，避免 ARGB 透明区被当成黑色
            canvas.drawColor(android.graphics.Color.WHITE);
            int y = 0;
            for (int i = 0; i < scaled.size(); i++) {
                Bitmap s = scaled.get(i);
                if (y + s.getHeight() > totalH) {
                    // 只画放得下的部分
                    android.graphics.Rect srcR = new android.graphics.Rect(0, 0, s.getWidth(),
                            totalH - y);
                    android.graphics.Rect dstR = new android.graphics.Rect(0, y, s.getWidth(), totalH);
                    canvas.drawBitmap(s, srcR, dstR, null);
                    break;
                }
                canvas.drawBitmap(s, 0, y, null);
                y += s.getHeight();
            }
            return out;
        } catch (Throwable t) {
            Log.e(TAG, "mergeVertically: 拼接 " + G4_PRINT_WIDTH + "x" + totalH + " 失败", t);
            return scaled.get(0);
        }
    }

    /**
     * 把一张长图切成若干段（每段高度 <= MAX_SEGMENT_HEIGHT），逐段转 BMP。
     * 高度不超限时就是一张 BMP，与官方抓包行为一致。
     */
    private static List<byte[]> buildBmps(Bitmap merged) {
        List<byte[]> out = new ArrayList<byte[]>();
        int w = merged.getWidth();
        int h = merged.getHeight();
        int y = 0;
        while (y < h) {
            int segH = Math.min(MAX_SEGMENT_HEIGHT, h - y);
            Bitmap seg;
            if (y == 0 && segH == h) {
                seg = merged;
            } else {
                seg = Bitmap.createBitmap(merged, 0, y, w, segH);
            }
            byte[] bmp = G4Bitmap.toBmp(seg, true, PRINT_BOLD);
            if (bmp != null && bmp.length > 0) out.add(bmp);
            y += segH;
        }
        return out;
    }

    /** 未使用，保留给调试 */
    static List<String> debugInfo() {
        return new ArrayList<String>();
    }
}

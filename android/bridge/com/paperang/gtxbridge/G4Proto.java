package com.paperang.gtxbridge;

/**
 * 咕咕机 GTx 协议帧构造器。
 * 逐字对应 cn.memobird.gtx.util.d / e（CFR 反编译核对版）。
 * 不依赖任何第三方库，也不依赖喵喵机工程里的类。
 */
public final class G4Proto {

    /** GTx 分包大小 */
    public static final int PKG_SIZE = 1024;

    // GTx 命令字
    public static final int CMD_HAND = 0x01;      // 握手
    public static final int CMD_SETTING = 0x03;   // 设置
    public static final int CMD_PRINT = 0x04;     // 打印数据帧
    public static final int CMD_TEXT = 0x07;      // 文本
    public static final int CMD_IMAGE = 0x08;     // 图片数据
    public static final int CMD_EMOJI = 0x0A;     // 表情
    public static final int CMD_START_NO = 0x0B;  // 起始包序号
    public static final int CMD_CUR_NO = 0x0C;    // 当前包序号
    public static final int CMD_FEED = 0x0D;      // 走纸
    public static final int CMD_BOLD = 0x11;      // 加粗
    public static final int CMD_UNDERLINE = 0x10; // 下划线
    public static final int CMD_LONG_PIC = 0x16;  // 长图标志
    public static final int CMD_NO_HEADER = 0x17; // 无页眉
    public static final int CMD_NO_FOOTER = 0x18; // 无页脚
    public static final int CMD_DENSITY = 0x19;   // 新浓度
    public static final int CMD_BATTERY = 0x1A;   // 电量
    public static final int CMD_SEQ = 0x0E;       // 序号（打印前后短帧用）
    public static final int CMD_TAIL = 0x06;      // 打印短帧尾部标志

    private G4Proto() {
    }

    /** 2 字节小端 */
    public static byte[] le16(int v) {
        return new byte[]{(byte) (v & 0xFF), (byte) ((v >>> 8) & 0xFF)};
    }

    /** 2 字节小端转无符号 int */
    public static int u16(byte[] b, int off) {
        if (b == null || off + 1 >= b.length) return 0;
        return (b[off] & 0xFF) | ((b[off + 1] & 0xFF) << 8);
    }

    /** 对应 e.a(byte[]...)：拼接时跳过 null */
    public static byte[] concat(byte[]... parts) {
        int n = 0;
        for (int i = 0; i < parts.length; i++) {
            if (parts[i] != null) n += parts[i].length;
        }
        byte[] out = new byte[n];
        int o = 0;
        for (int i = 0; i < parts.length; i++) {
            if (parts[i] == null) continue;
            System.arraycopy(parts[i], 0, out, o, parts[i].length);
            o += parts[i].length;
        }
        return out;
    }

    /**
     * 对应 d.a(cmd, data)：
     * 0xAA + LE16(len(cmd)+len(data)) + cmd + data + checksum
     * checksum = (256 - (所有前面字节累加 & 0xFF)) & 0xFF
     */
    public static byte[] frame(byte[] cmd, byte[] data) {
        if (cmd == null) cmd = EMPTY;
        if (data == null) data = EMPTY;
        int len = cmd.length + data.length;
        byte[] out = new byte[len + 4];
        out[0] = (byte) 0xAA;
        out[1] = (byte) (len & 0xFF);
        out[2] = (byte) ((len >>> 8) & 0xFF);
        System.arraycopy(cmd, 0, out, 3, cmd.length);
        System.arraycopy(data, 0, out, 3 + cmd.length, data.length);
        int sum = 0;
        for (int i = 0; i < len + 3; i++) sum = (sum + (out[i] & 0xFF)) & 0xFF;
        out[len + 3] = (byte) ((256 - sum) & 0xFF);
        return out;
    }

    /** 对应 d.b(cmd, data)：cmd + LE16(len(data)) + data */
    public static byte[] tlv(int cmd, byte[] data) {
        if (data == null) data = EMPTY;
        byte[] out = new byte[3 + data.length];
        out[0] = (byte) cmd;
        out[1] = (byte) (data.length & 0xFF);
        out[2] = (byte) ((data.length >>> 8) & 0xFF);
        System.arraycopy(data, 0, out, 3, data.length);
        return out;
    }

    /** 对应 d.d(cmd, data) = frame({3}, tlv(cmd, data))，用于设置类指令 */
    public static byte[] setting(int cmd, byte[] data) {
        return frame(new byte[]{(byte) CMD_SETTING}, tlv(cmd, data));
    }

    /** 对应 d.a()：握手帧 */
    public static byte[] hand() {
        return frame(new byte[]{(byte) CMD_HAND}, EMPTY);
    }

    /** 对应 d.a(int type, int val)：浓度/电量等设置 */
    public static byte[] settingValue(int type, int val) {
        int cmd;
        switch (type) {
            case 0: cmd = 0x02; break;
            case 1: cmd = 0x03; break;
            case 2: cmd = 0x13; break;
            case 4: cmd = CMD_DENSITY; break;
            case 5: cmd = CMD_BATTERY; break;
            default: cmd = 0x02; break;
        }
        return setting(cmd, new byte[]{(byte) val});
    }

    /** 走纸：0x0D + 行数 */
    public static byte[] feed(int lines) {
        return frame(new byte[]{(byte) CMD_PRINT},
                tlv(CMD_FEED, new byte[]{(byte) lines}));
    }

    /**
     * 图片数据帧（对应 d.c(startNo, curNo, flags, d.c(chunk))）：
     * frame({4}, tlv(0x0B, LE16(startNo)) + tlv(0x0C, LE16(curNo)) + flags + tlv(0x08, chunk))
     *
     * 【抓包校准】startNo 传的必须是「本组总包数」，不是 0。
     * 实测：48 包 → startNo=0x30=48；8 包 → startNo=0x08=8。
     * flags 必须包含 tlv(0x16,{0})，实测每一包都带 `16 01 00 00`。
     */
    public static byte[] imageFrame(int startNo, int curNo, byte[] flags, byte[] chunk) {
        byte[] body = concat(
                tlv(CMD_START_NO, le16(startNo)),
                tlv(CMD_CUR_NO, le16(curNo)),
                flags,
                tlv(CMD_IMAGE, chunk));
        return frame(new byte[]{(byte) CMD_PRINT}, body);
    }

    /**
     * 文本数据帧（对应 d.b(startNo, curNo, flags, d.a(text, bold, underline))）：
     * 文本段 = tlv(0x0D,{0}) + tlv(0x11,{bold}) + tlv(0x10,{underline}) + tlv(0x07, text)
     */
    public static byte[] textFrame(int startNo, int curNo, byte[] flags,
                                   byte[] text, int bold, int underline) {
        byte[] textPart = concat(
                tlv(CMD_FEED, new byte[]{0}),
                tlv(CMD_BOLD, new byte[]{(byte) (bold != 0 ? 1 : 0)}),
                tlv(CMD_UNDERLINE, new byte[]{(byte) (underline != 0 ? -126 : 0)}),
                tlv(CMD_TEXT, text));
        byte[] body = concat(
                tlv(CMD_START_NO, le16(startNo)),
                tlv(CMD_CUR_NO, le16(curNo)),
                flags,
                textPart);
        return frame(new byte[]{(byte) CMD_PRINT}, body);
    }

    /**
     * 长图标志。
     *
     * 【抓包校准】GTx SDK 的 d.a(boolean) 在 false 时返回 null（不发这个字段），
     * 但实测 G4 的每一包图片帧都带 `16 01 00 00`，即 tlv(0x16,{0})。
     * 所以这里改成「总是发送」，v 决定字节值（普通图片 0）。
     */
    public static byte[] flagLongPicture(boolean v) {
        return tlv(CMD_LONG_PIC, new byte[]{(byte) (v ? 1 : 0)});
    }

    /** 可选标志：无页眉 */
    public static byte[] flagNoHeader(boolean v) {
        return v ? tlv(CMD_NO_HEADER, new byte[]{0}) : null;
    }

    /** 可选标志：无页脚 */
    public static byte[] flagNoFooter(boolean v) {
        return v ? tlv(CMD_NO_FOOTER, new byte[]{0}) : null;
    }

    private static final byte[] EMPTY = new byte[0];

    /** hex 显示（对应 e.a(byte[])） */
    public static String hex(byte[] b) {
        if (b == null || b.length == 0) return "";
        StringBuilder sb = new StringBuilder(b.length * 2);
        for (int i = 0; i < b.length; i++) {
            int v = b[i] & 0xFF;
            if (v < 16) sb.append('0');
            sb.append(Integer.toHexString(v));
        }
        return sb.toString();
    }
}

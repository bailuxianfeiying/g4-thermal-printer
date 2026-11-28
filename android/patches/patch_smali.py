# -*- coding: utf-8 -*-
"""
把 G4Bridge 注入喵喵机 smali。

注入点（共 6 处）：
1. DataAnalyzeUtil.compositeDataBytes          开头：G4 的 0xAA 帧交给 G4Bridge.onRecvIfG4
2. BluetoothManager.onDeviceFound              名字过滤：放行 G4/MEMOBIRD 名字
3. BluetoothManager.sendImage(4 参)            开头：G4 走 printImage
4. BluetoothManager.sendImage(3 参)            开头：G4 走 printImage（覆盖所有 sendXxx 入口）
5. BluetoothManager.sendRawData                开头：G4 走 printRaw
6. BluetoothManager$1.handleMessage case 54    brand 分支前：G4 接管连接初始化

所有替换都用「唯一长锚点 + 断言未重复」的方式，任何一处不匹配就直接报错退出，
绝不静默跳过。
"""
import io
import os
import sys

# 路径约定：中间产物目录，默认 <android>/work，可用环境变量 G4_WORK 覆盖。
# 本文件位于 android/patches/ 下，故向上一级再进 work。
WORK = os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")
SMALI = os.path.join(WORK, "smali7")

BM = os.path.join(SMALI, "com/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager.smali")
BM1 = os.path.join(SMALI, "com/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager$1.smali")
DAU = os.path.join(SMALI, "com/paperang/libprinter/printer/utils/DataAnalyzeUtil.smali")

BRIDGE = "Lcom/paperang/gtxbridge/G4Bridge;"


def read(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def patch(path, old, new, label):
    """old 必须恰好出现 1 次，且 new 不能已经存在（防重复注入）"""
    text = read(path)
    n = text.count(old)
    if n != 1:
        raise SystemExit("[FAIL] %s: 锚点出现 %d 次（应为 1）\n文件: %s" % (label, n, path))
    if new.strip() and new.strip() in text:
        print("  [SKIP] %s: 已经注入过" % label)
        return
    text = text.replace(old, new, 1)
    write(path, text)
    print("  [OK] %s" % label)


print("== 1) DataAnalyzeUtil.compositeDataBytes 拦截 G4 回包 ==")
patch(DAU,
      """.method public static declared-synchronized compositeDataBytes([B)V
    .registers 7

    const-class v0, Lcom/paperang/libprinter/printer/utils/DataAnalyzeUtil;
""",
      """.method public static declared-synchronized compositeDataBytes([B)V
    .registers 7

    # >>> G4Bridge: 咕咕机 GTx 帧（0xAA 开头）由桥接类处理，不进喵喵机协议栈
    invoke-static {p0}, Lcom/paperang/gtxbridge/G4Bridge;->onRecvIfG4([B)Z

    move-result v0

    if-nez v0, :cond_g4_recv

    return-void

    :cond_g4_recv
    # <<< G4Bridge

    const-class v0, Lcom/paperang/libprinter/printer/utils/DataAnalyzeUtil;
""",
      "DataAnalyzeUtil.compositeDataBytes")

print("== 2) BluetoothManager.onDeviceFound 放行 G4 名字 ==")
patch(BM,
      """    .line 3157
    const-string v7, "Paperang"
""",
      """    # >>> G4Bridge: 名字命中咕咕机就跳过喵喵机三条名字白名单
    invoke-static {v5}, Lcom/paperang/gtxbridge/G4Bridge;->isG4Name(Ljava/lang/String;)Z

    move-result v7

    if-eqz v7, :cond_g4_not_found

    goto :cond_c3

    :cond_g4_not_found
    # <<< G4Bridge

    .line 3157
    const-string v7, "Paperang"
""",
      "BluetoothManager.onDeviceFound")

print("== 3) BluetoothManager.sendImage(4 参) 走 G4 打印 ==")
patch(BM,
      """.method public final sendImage(Landroid/graphics/Bitmap;ILcom/paperang/sdk/client/callback/printer/OnDevPrintStatusListener;I)V
    .registers 15

    if-eqz p3, :cond_4
""",
      """.method public final sendImage(Landroid/graphics/Bitmap;ILcom/paperang/sdk/client/callback/printer/OnDevPrintStatusListener;I)V
    .registers 15

    # >>> G4Bridge: 连的是咕咕机就直接打印，不再走喵喵机的 brand 分支
    invoke-static {p0}, Lcom/paperang/gtxbridge/G4Bridge;->isG4Device(Ljava/lang/Object;)Z

    move-result v0

    if-nez v0, :cond_g4_send4

    invoke-static {p0, p1, p3, p4}, Lcom/paperang/gtxbridge/G4Bridge;->printImage(Ljava/lang/Object;Landroid/graphics/Bitmap;Ljava/lang/Object;I)V

    return-void

    :cond_g4_send4
    # <<< G4Bridge

    if-eqz p3, :cond_4
""".replace("不再走", "不走"),
      "BluetoothManager.sendImage(4 参)")

print("== 4) BluetoothManager.sendImage(3 参) 走 G4 打印 ==")
patch(BM,
      """.method public final sendImage(Landroid/graphics/Bitmap;Lcom/paperang/sdk/client/callback/printer/OnDevPrintStatusListener;I)V
    .registers 9

    if-eqz p1, :cond_62

    .line 1626
""",
      """.method public final sendImage(Landroid/graphics/Bitmap;Lcom/paperang/sdk/client/callback/printer/OnDevPrintStatusListener;I)V
    .registers 9

    if-eqz p1, :cond_62

    # >>> G4Bridge: 所有 sendXxx 最终都到这里，G4 直接走桥接打印
    invoke-static {p0}, Lcom/paperang/gtxbridge/G4Bridge;->isG4Device(Ljava/lang/Object;)Z

    move-result v0

    if-nez v0, :cond_g4_send3

    invoke-static {p0, p1, p2, p3}, Lcom/paperang/gtxbridge/G4Bridge;->printImage(Ljava/lang/Object;Landroid/graphics/Bitmap;Ljava/lang/Object;I)V

    return-void

    :cond_g4_send3
    # <<< G4Bridge

    .line 1626
""",
      "BluetoothManager.sendImage(3 参)")

print("== 5) BluetoothManager.sendRawData 走 G4 打印 ==")
patch(BM,
      """.method public sendRawData([BLcom/paperang/sdk/client/callback/printer/OnDevPrintStatusListener;I)V
    .registers 6

    .line 1658
""",
      """.method public sendRawData([BLcom/paperang/sdk/client/callback/printer/OnDevPrintStatusListener;I)V
    .registers 6

    # >>> G4Bridge: 原始位图数据补 BMP 头后按 G4 图片帧发送
    invoke-static {p0}, Lcom/paperang/gtxbridge/G4Bridge;->isG4Device(Ljava/lang/Object;)Z

    move-result v0

    if-nez v0, :cond_g4_raw

    invoke-static {p0, p1, p2, p3}, Lcom/paperang/gtxbridge/G4Bridge;->printRaw(Ljava/lang/Object;[BLjava/lang/Object;I)V

    return-void

    :cond_g4_raw
    # <<< G4Bridge

    .line 1658
""",
      "BluetoothManager.sendRawData")

print("== 6) BluetoothManager$1 case 54 接管 G4 连接初始化 ==")
patch(BM1,
      """    .line 470
    iget-object p1, p0, Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager$1;->this$0:Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;

    # invokes: Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;->getCurrentDeviceBrand()I
    invoke-static {p1}, Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;->access$900(Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;)I
""",
      """    .line 470
    iget-object p1, p0, Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager$1;->this$0:Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;

    # >>> G4Bridge: 咕咕机 G4 没有 brand 值，这里直接接管
    invoke-static {p1}, Lcom/paperang/gtxbridge/G4Bridge;->onConnectedIfG4(Ljava/lang/Object;)Z

    move-result v0

    if-nez v0, :cond_g4_conn

    goto/16 :goto_29d

    :cond_g4_conn
    # <<< G4Bridge

    # invokes: Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;->getCurrentDeviceBrand()I
    invoke-static {p1}, Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;->access$900(Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;)I
""",
      "BluetoothManager$1 case 54")

print("== 7) BluetoothManager.sendData 丢弃喵喵机自有协议帧 ==")
patch(BM,
      """.method public sendData([B)Z
    .registers 5

    .line 2962
    iget-object v0, p0,""",
      """.method public sendData([B)Z
    .registers 5

    # >>> G4Bridge: 连的是 G4 就丢掉喵喵机自有协议帧（0xAA 桥接帧除外）
    invoke-static {p0, p1}, Lcom/paperang/gtxbridge/G4Bridge;->filterSend(Ljava/lang/Object;[B)[B

    move-result-object p1

    if-nez p1, :cond_g4_filter1

    const/4 v0, 0x0

    return v0

    :cond_g4_filter1
    # <<< G4Bridge

    .line 2962
    iget-object v0, p0,""",
      "BluetoothManager.sendData(byte[])")

patch(BM,
      """.method public sendData([BI)Z
    .registers 5

    .line 2985
    iget-object p2, p0,""",
      """.method public sendData([BI)Z
    .registers 5

    # >>> G4Bridge: 连的是 G4 就丢掉喵喵机自有协议帧（0xAA 桥接帧除外）
    invoke-static {p0, p1}, Lcom/paperang/gtxbridge/G4Bridge;->filterSend(Ljava/lang/Object;[B)[B

    move-result-object p1

    if-nez p1, :cond_g4_filter2

    const/4 v0, 0x0

    return v0

    :cond_g4_filter2
    # <<< G4Bridge

    .line 2985
    iget-object p2, p0,""",
      "BluetoothManager.sendData(byte[],int)")

print("== 8) BluetoothManager.sendPartitiveImage 接管 G4 分页打印（截屏打印的真实路径）==")
patch(BM,
      """.method public sendPartitiveImage(Landroid/content/Context;IILcom/paperang/sdk/client/callback/partition/OnPartitionBitmapListener;I)V
    .registers 12
    .param p4    # Lcom/paperang/sdk/client/callback/partition/OnPartitionBitmapListener;
        .annotation build Landroidx/annotation/Nullable;
        .end annotation
    .end param

    if-nez p4, :cond_3

    return-void

    .line 1246
    :cond_3
""",
      """.method public sendPartitiveImage(Landroid/content/Context;IILcom/paperang/sdk/client/callback/partition/OnPartitionBitmapListener;I)V
    .registers 12
    .param p4    # Lcom/paperang/sdk/client/callback/partition/OnPartitionBitmapListener;
        .annotation build Landroidx/annotation/Nullable;
        .end annotation
    .end param

    if-nez p4, :cond_3

    return-void

    .line 1246
    :cond_3
    # >>> G4Bridge: 分页打印（截屏打印）在 sendPartitiveFileList 里对 brand=-1 直接 return，
    #               这里提前接管，直接调桥接逐页截图 -> 转 BMP -> 按 GTx 协议发。
    invoke-static {p0, p4, p2, p5}, Lcom/paperang/gtxbridge/G4Bridge;->printPartitive(Ljava/lang/Object;Ljava/lang/Object;II)Z

    move-result v0

    if-eqz v0, :cond_g4_part

    return-void

    :cond_g4_part
    # <<< G4Bridge
""",
      "BluetoothManager.sendPartitiveImage")

print("\n全部注入点完成。")

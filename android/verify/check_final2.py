# -*- coding: utf-8 -*-
"""校验最终 APK 与三个 dex 的全部注入点（用 dump_all.py 产出的 ASCII 路径 txt）。"""
import os
import re
import sys
import zipfile

WORK = os.environ.get("G4_WORK") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")
APK = os.environ.get("G4_OUT_APK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "cn.paperang.mm_g4.apk")

fail = 0


def check(cond, msg):
    global fail
    if cond:
        print("[OK]   " + msg)
    else:
        print("[FAIL] " + msg)
        fail += 1


z = zipfile.ZipFile(APK)
names = z.namelist()
check(len(names) == 14499, "APK entries = %d" % len(names))
check(z.getinfo("resources.arsc").compress_type == 0, "resources.arsc STORED")
check(z.testzip() is None, "zip CRC 正常")
check("META-INF/CERT.SF" not in names, "旧签名 CERT.SF 已删除")


def load(n):
    p = os.path.join(WORK, "dump_%s.txt" % n.replace(".", "_"))
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def cls_body(text, cls):
    ci = text.find("Class descriptor  : '%s'" % cls)
    if ci < 0:
        return None
    ni = text.find("Class descriptor  : '", ci + 10)
    return text[ci:ni if ni > 0 else len(text)]


def method_body(text, cls, meth):
    b = cls_body(text, cls)
    if b is None:
        return None
    mi = b.find("name          : '%s'" % meth)
    if mi < 0:
        return None
    # 下一个方法名之前
    ni = b.find("name          : '", mi + 10)
    return b[mi:ni if ni > 0 else len(b)]


c7 = load("classes7.dex")
c3 = load("classes3.dex")
c1 = load("classes.dex")

# ---- classes7: 桥接类是否全在 ----
gtx = re.findall(r"Class descriptor  : 'Lcom/paperang/gtxbridge/([^']+)'", c7)
print("       classes7 内 gtxbridge 类: %s" % sorted(gtx))
check(len(gtx) == 11, "classes7 gtxbridge 类数 = %d (期望 11)" % len(gtx))
for need in ("G4Bitmap;", "G4Bridge;", "G4Proto;"):
    check(need in gtx, "classes7 含 %s" % need)

# ---- classes7: 七个注入点 ----
BM = "Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager;"
BM1 = "Lcom/paperang/libprinter/printer/connect/bluetooth/manage/BluetoothManager$1;"
DAU = "Lcom/paperang/libprinter/printer/utils/DataAnalyzeUtil;"

b = method_body(c7, DAU, "compositeDataBytes")
check(b is not None and "onRecvIfG4" in b, "classes7 DataAnalyzeUtil.compositeDataBytes -> onRecvIfG4")

b = method_body(c7, BM, "onDeviceFound")
check(b is not None and "isG4Name" in b, "classes7 onDeviceFound -> isG4Name")

b = method_body(c7, BM, "sendImage")
# 有两个同名 sendImage，cls_body 里第一个可能是 4 参
check(cls_body(c7, BM) is not None and cls_body(c7, BM).count("printImage") >= 2,
      "classes7 sendImage(4参/3参) -> printImage (出现 %d 次)" % (cls_body(c7, BM).count("printImage") if cls_body(c7, BM) else -1))

b = method_body(c7, BM, "sendRawData")
check(b is not None and "printRaw" in b, "classes7 sendRawData -> printRaw")

b = method_body(c7, BM1, "handleMessage")
check(b is not None and "onConnectedIfG4" in b, "classes7 BluetoothManager$1.handleMessage -> onConnectedIfG4")

b = method_body(c7, BM, "sendData")
check(b is not None and "filterSend" in b, "classes7 sendData(byte[]) -> filterSend")

b = method_body(c7, BM, "sendPartitiveImage")
check(b is not None and "printPartitive" in b, "classes7 sendPartitiveImage -> printPartitive")

b = method_body(c7, "Lcom/paperang/gtxbridge/G4Bridge$PartitionCollect;", "run")
check(b is not None and "onSendPartitiveBmp" in b, "classes7 PartitionCollect.run 调 onSendPartitiveBmp")

# ---- classes3: 三处 ----
for cls, meth, needle, label in [
    ("Lcn/paperang/mm/modules/device/helper/BluetoothDeviceConnectHelper;",
     "checkIfValid", "shouldSkipServerAuth", "classes3 checkIfValid -> shouldSkipServerAuth"),
    ("Lcn/paperang/mm/modules/device/v/DeviceManageActivity;",
     "getBatteryLevel", "onBatteryRequest", "classes3 getBatteryLevel -> onBatteryRequest"),
    ("Lcn/paperang/mm/modules/main/p/impl/MainTabLayerPresenter;",
     "checkUpgrade", "shouldSkipUpgradeCheck", "classes3 checkUpgrade -> shouldSkipUpgradeCheck"),
]:
    b = method_body(c3, cls, meth)
    check(b is not None and needle in b, label)

# ---- classes: 两处签名校验 ----
ASV = "Lcn/paperang/mm/app/AppSignatureVerifier;"
b = method_body(c1, ASV, "shouldVerify")
check(b is not None, "classes AppSignatureVerifier.shouldVerify 存在")
if b:
    lines = [l for l in b.splitlines() if l.strip()][:12]
    print("       shouldVerify 前 12 行:")
    for l in lines:
        print("       " + l)
    check("xor-int/lit8" not in b, "shouldVerify 已去掉 xor-int/lit8（原逻辑取反）")

b = method_body(c1, ASV, "matchesTrustedDigest")
check(b is not None, "classes matchesTrustedDigest 存在")
if b:
    lines = [l for l in b.splitlines() if l.strip()][:12]
    print("       matchesTrustedDigest 前 12 行:")
    for l in lines:
        print("       " + l)
    check("TRUSTED_SHA256" not in b, "matchesTrustedDigest 已不再比较 TRUSTED_SHA256")

print()
if fail:
    print("有 %d 项未通过" % fail)
    sys.exit(1)
print("全部校验通过")

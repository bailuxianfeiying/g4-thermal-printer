# -*- coding: utf-8 -*-
"""
给 classes3.dex 的 BluetoothDeviceConnectHelper.checkIfValid(DevHistory) 注入 G4 短路。

问题现象（用户 m01432）：
    「显示设备首次激活需要联系客服，无法连接设备」

根因链：
    BluetoothDeviceConnectHelper.checkIfValid(DevHistory)
      -> 有网络时必定 DeviceApiClient.devLogin(DeviceLoginRequest{SN,MAC,Version})
      -> G4 的 SN 不在喵喵机服务端设备库里，返回 430001/430002/430003 之类
      -> BluetoothDeviceConnectHelper.deviceConnectFailed -> handler what=2/3
      -> DeviceConnectPresenter.showDevAreaLimit(...)
      -> DeviceSearchFragment.showDevAreaLimit -> DialogUtils.showDevConnectFailedDialog(ctx, sn, str2, ...)
      -> dialog_dev_confirm.xml 里 tv_dialog_content 默认文案就是
         @string/cannot_conn_device = 「首次激活请联系客服」，只有 str2 非空才覆盖
      -> 用户看到「首次激活请联系客服」

注入：方法最前面插入
    if (G4Bridge.shouldSkipServerAuth(devHistory)) { devLoginSuccess(devHistory); return; }
这样 G4 完全不发这次设备登录请求，直接进入连接成功流程。

仅改 classes3.dex，其它 dex 不动。
"""
import io
import os
import sys

# 路径约定：中间产物目录，默认 <android>/work，可用环境变量 G4_WORK 覆盖。
# 本文件位于 android/patches/ 下，故向上一级再进 work。
WORK = os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")
SMALI = os.path.join(WORK, "smali3")

F = os.path.join(
    SMALI,
    "cn/paperang/mm/modules/device/helper/BluetoothDeviceConnectHelper.smali",
)

ANCHOR = """.method public final checkIfValid(Lcn/paperang/mm/modules/main/m/DevHistory;)V
    .registers 5

    .line 371
"""

INJECT = """.method public final checkIfValid(Lcn/paperang/mm/modules/main/m/DevHistory;)V
    .registers 5

    # [G4 patch] 咕咕机 G4 的 SN 不在喵喵机服务端设备库，devLogin 必然失败并弹出
    # 「首次激活请联系客服」。这里对 G4 直接走 devLoginSuccess，跳过服务端设备登录。
    invoke-static {p1}, Lcom/paperang/gtxbridge/G4Bridge;->shouldSkipServerAuth(Ljava/lang/Object;)Z

    move-result v0

    if-eqz v0, :cond_g4_auth

    invoke-virtual {p0, p1}, Lcn/paperang/mm/modules/device/helper/BluetoothDeviceConnectHelper;->devLoginSuccess(Lcn/paperang/mm/modules/main/m/DevHistory;)V

    return-void

    :cond_g4_auth
    .line 371
"""


def read(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main():
    if not os.path.isfile(F):
        sys.exit("[FAIL] not found: %s" % F)

    text = read(F)

    if "shouldSkipServerAuth" in text:
        print("[SKIP] checkIfValid already patched")
        return 0

    n = text.count(ANCHOR)
    if n != 1:
        sys.exit("[FAIL] anchor count=%d (expect 1) in checkIfValid" % n)

    text = text.replace(ANCHOR, INJECT, 1)
    write(F, text)

    # 复查
    check = read(F)
    assert "shouldSkipServerAuth" in check
    assert check.count(":cond_g4_auth") == 2, check.count(":cond_g4_auth")
    print("[OK] BluetoothDeviceConnectHelper.checkIfValid patched")
    return 0


if __name__ == "__main__":
    sys.exit(main())

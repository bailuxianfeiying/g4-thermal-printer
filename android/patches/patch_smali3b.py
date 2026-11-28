# -*- coding: utf-8 -*-
"""
classes3.dex 第二批注入（对应 2026-11-04 用户 m01683 的另两个需求）：

A) 设备信息页适配（电量 / 自动关机时间）
   目标：cn/paperang/mm/modules/device/v/DeviceManageActivity.getBatteryLevel()V
   现状：靠 BluetoothApi.getBatteryLevel() 发喵喵机 0207 电量查询帧，
         该帧已被人 filterSend 丢弃 -> 回调永不触发 -> 页面一直显示 "--"。
   注入：方法最前面调 G4Bridge.onBatteryRequest(this)，返回 true 就 return-void。
         桥接内部改为向 G4 发握手帧，解析回包 cmd=0x01 的 TLV（0x04 电量原始值、
         0x13 自动关机分钟），再用页面自己的 setBatteryText / setAutoOffTimeText 回填。

B) 去除 app 自动更新
   目标：cn/paperang/mm/modules/main/p/impl/MainTabLayerPresenter.checkUpgrade()V
   注入：方法最前面 if (G4Bridge.shouldSkipUpgradeCheck()) return-void;
         直接短路，不发那次 UserApiClient.checkUpgrade 网络请求。

注意：classes3.dex 里不放 gtxbridge 的类（classes7.dex 已有），
      否则会 duplicate class 冲突。
"""
import io
import os
import sys

# 路径约定：中间产物目录，默认 <android>/work，可用环境变量 G4_WORK 覆盖。
# 本文件位于 android/patches/ 下，故向上一级再进 work。
WORK = os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")
SMALI = os.path.join(WORK, "smali3")

F_ACT = os.path.join(
    SMALI, "cn/paperang/mm/modules/device/v/DeviceManageActivity.smali")
F_PRE = os.path.join(
    SMALI, "cn/paperang/mm/modules/main/p/impl/MainTabLayerPresenter.smali")


def read(p):
    with io.open(p, "r", encoding="utf-8") as f:
        return f.read()


def write(p, t):
    with io.open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(t)


def patch_battery():
    if not os.path.isfile(F_ACT):
        sys.exit("[FAIL] not found: %s" % F_ACT)
    t = read(F_ACT)
    if "onBatteryRequest" in t:
        print("[SKIP] getBatteryLevel already patched")
        return
    anchor = """.method public getBatteryLevel()V
    .registers 3

    .line 756
"""
    inject = """.method public getBatteryLevel()V
    .registers 3

    # [G4 patch] 咕咕机 G4 不认喵喵机 0207 电量查询帧，改走 GTx 握手取设备信息
    invoke-static {p0}, Lcom/paperang/gtxbridge/G4Bridge;->onBatteryRequest(Ljava/lang/Object;)Z

    move-result v0

    if-eqz v0, :cond_g4_batt

    return-void

    :cond_g4_batt
    .line 756
"""
    n = t.count(anchor)
    if n != 1:
        sys.exit("[FAIL] getBatteryLevel anchor count=%d (expect 1)" % n)
    write(F_ACT, t.replace(anchor, inject, 1))
    c = read(F_ACT)
    assert "onBatteryRequest" in c
    assert c.count(":cond_g4_batt") == 2, c.count(":cond_g4_batt")
    print("[OK] DeviceManageActivity.getBatteryLevel")


def patch_upgrade():
    if not os.path.isfile(F_PRE):
        sys.exit("[FAIL] not found: %s" % F_PRE)
    t = read(F_PRE)
    if "shouldSkipUpgradeCheck" in t:
        print("[SKIP] checkUpgrade already patched")
        return
    anchor = """.method public checkUpgrade()V
    .registers 2

    .line 147
"""
    inject = """.method public checkUpgrade()V
    .registers 2

    # [G4 patch] 用户要求去掉 app 自动更新：直接短路，不发 checkUpgrade 请求
    invoke-static {}, Lcom/paperang/gtxbridge/G4Bridge;->shouldSkipUpgradeCheck()Z

    move-result v0

    if-nez v0, :cond_g4_upd

    return-void

    :cond_g4_upd
    .line 147
"""
    n = t.count(anchor)
    if n != 1:
        sys.exit("[FAIL] checkUpgrade anchor count=%d (expect 1)" % n)
    write(F_PRE, t.replace(anchor, inject, 1))
    c = read(F_PRE)
    assert "shouldSkipUpgradeCheck" in c
    assert c.count(":cond_g4_upd") == 2, c.count(":cond_g4_upd")
    print("[OK] MainTabLayerPresenter.checkUpgrade")


def main():
    patch_battery()
    patch_upgrade()
    print("classes3.dex 第二批注入完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

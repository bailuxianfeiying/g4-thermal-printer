# -*- coding: utf-8 -*-
"""
第 3c 处注入：放开 ViewPageCaptureHelper.startPrepare() 的 scale<1 钳制。

原逻辑：
    :cond_19
    iget v4, p0, ->scale:F
    cmpg-float v4, v4, v3          # v3 = 1.0f
    if-gez v4, :cond_21            # scale < 1.0 就跳去 cond_21
    .line 69
    iput v3, p0, ->scale:F         # 钳制成 1.0
    :cond_21
    ...

对 G4 注入成：
    :cond_19
    iget v4, p0, ->scale:F
    cmpg-float v4, v4, v3
    invoke-static {}, Lcom/paperang/gtxbridge/G4Bridge;->allowDownscale()Z
    move-result v0
    if-nez v0, :cond_g4_scale
    goto :cond_21                  # 是 G4：跳过钳制，保留 scale=0.571
    :cond_g4_scale
    if-gez v4, :cond_21
    .line 69
    iput v3, p0, ->scale:F
    :cond_21

非 G4 时 allowDownscale 返回 false，走 :cond_g4_scale 落到原来的 if-gez，行为完全不变。

注意：baksmali 产出的 smali 是 CRLF 换行，锚点与注入块必须都用 \r\n。
"""
import io, os, sys

# 路径约定：中间产物目录，默认 <android>/work，可用环境变量 G4_WORK 覆盖。
# 本文件位于 android/patches/ 下，故向上一级再进 work。
WORK = os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")
SMALI3 = os.path.join(WORK, "smali3")
TARGET = os.path.join(SMALI3, "cn", "paperang", "mm", "modules", "print", "helper",
                      "ViewPageCaptureHelper.smali")

ANCHOR_LINES = [
    "    cmpg-float v4, v4, v3",
    "",
    "    if-gez v4, :cond_21",
]

INJECT_LINES = [
    "    cmpg-float v4, v4, v3",
    "",
    "    invoke-static {}, Lcom/paperang/gtxbridge/G4Bridge;->allowDownscale()Z",
    "",
    "    move-result v0",
    "",
    "    if-nez v0, :cond_g4_scale",
    "",
    "    goto :cond_21",
    "",
    "    :cond_g4_scale",
    "    if-gez v4, :cond_21",
]


def main():
    if not os.path.isfile(TARGET):
        sys.exit("[FAIL] 找不到 %s" % TARGET)

    src = io.open(TARGET, encoding="utf-8", newline="").read()

    if "allowDownscale" in src:
        print("[SKIP] startPrepare 已注入过 allowDownscale")
        return

    # 探测换行风格并据此构造锚点
    nl = "\r\n" if "\r\n" in src else "\n"
    anchor = nl.join(ANCHOR_LINES) + nl
    inject = nl.join(INJECT_LINES) + nl

    n = src.count(anchor)
    if n != 1:
        sys.exit("[FAIL] 锚点匹配 %d 次（期望 1），换行符判定为 %r" % (n, nl))

    src = src.replace(anchor, inject)
    io.open(TARGET, "w", encoding="utf-8", newline="").write(src)
    print("[OK] ViewPageCaptureHelper.startPrepare 已放开 scale<1 钳制（换行 %r）" % nl)


if __name__ == "__main__":
    main()

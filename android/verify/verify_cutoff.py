# -*- coding: utf-8 -*-
"""断言 G4Bitmap.toBmp(II...) 的字节码里含 BLACK_CUT=96 / WHITE_CUT=235 的比较。"""
import os
import io
import sys

TXT = os.path.join(os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work"),
    "dump_classes7_dex.txt")
CLS = "Lcom/paperang/gtxbridge/G4Bitmap;"


def main():
    try:
        txt = io.open(TXT, encoding="utf-8", errors="replace").read()
    except IOError as e:
        print("[FAIL] 读不到 %s: %s" % (TXT, e))
        return 1

    i = txt.find("Class descriptor  : '%s'" % CLS)
    if i < 0:
        print("[FAIL] 找不到类 %s" % CLS)
        return 1
    j = txt.find("Class #", i + 10)
    seg = txt[i:j if j > i else i + 400000]
    print("类段落长度 = %d" % len(seg))

    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("[OK]   " if cond else "[FAIL] ") + msg)
        if not cond:
            ok = False

    check("toBmp" in seg, "含 toBmp 方法")
    check("#int 235" in seg, "含常量 235（WHITE_CUT）")
    check("#int 96" in seg, "含常量 96（BLACK_CUT）")
    check("if-ge" in seg or "if-le" in seg, "含大于等于/小于等于比较指令")
    # 抖动仍保留：误差扩散用的是 shrink 或 div-int，验证存在
    check("Bitmap;.getPixels" in seg, "仍从 getPixels 取像素")
    check("dilate" in seg, "仍调用 dilate（加粗）")

    print()
    print("全部校验通过" if ok else "校验失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

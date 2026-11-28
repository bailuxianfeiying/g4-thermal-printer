# -*- coding: utf-8 -*-
"""校验 classes7.dex 里 PartitionCollect.run 是否包含 Bitmap.copy 深拷贝调用。"""
import os
import io
import sys

DUMP7 = os.path.join(os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work"),
    "dump_classes7_dex.txt")


def main():
    with io.open(DUMP7, encoding="utf-8", errors="ignore") as f:
        s = f.read()

    # dexdump 的类声明行形如：  Class descriptor  : 'Lcom/paperang/gtxbridge/G4Bridge$PartitionCollect;'
    key = "Lcom/paperang/gtxbridge/G4Bridge$PartitionCollect;"
    k = s.find(key)
    if k < 0:
        print("[FAIL] 找不到 %s" % key)
        return 1
    # 取类段落（到下一个 Class descriptor 为止）
    end = s.find("Class descriptor", k + 1)
    seg = s[k:end if end > 0 else k + 200000]
    print("类段落长度 = %d" % len(seg))

    checks = [
        ("Bitmap;.copy:", "Bitmap.copy（深拷贝）"),
        ("onSendPartitiveBmp", "onSendPartitiveBmp 反射调用"),
        ("PartitionSend", "启动 PartitionSend 线程"),
    ]
    ok = True
    for pat, desc in checks:
        hit = pat in seg
        print("[%s] %s  (%s)" % ("OK" if hit else "FAIL", desc, pat))
        if not hit:
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从 APK 里抽出指定的 dex 文件（供 baksmali 反汇编）。

喵喵机 App 的 dex 分布在 classes.dex、classes2.dex ... classes10.dex，
本改造只涉及 classes.dex、classes3.dex、classes7.dex 三个。

用法：
    python extract_dex.py <apk> <输出目录>
"""
import os
import sys
import zipfile

# 本改造涉及的 dex。其余 7 个原样保留，不碰。
NEEDED = ["classes.dex", "classes3.dex", "classes7.dex"]


def main(argv):
    if len(argv) < 3:
        sys.exit("用法: python extract_dex.py <apk> <输出目录>")
    apk, outdir = argv[1], argv[2]
    if not os.path.isfile(apk):
        sys.exit("[FAIL] 找不到 APK: %s" % apk)
    os.makedirs(outdir, exist_ok=True)

    with zipfile.ZipFile(apk) as z:
        names = set(z.namelist())
        missing = [n for n in NEEDED if n not in names]
        if missing:
            sys.exit("[FAIL] APK 里缺 dex: %s" % ", ".join(missing))
        for n in NEEDED:
            data = z.read(n)
            dst = os.path.join(outdir, n)
            with open(dst, "wb") as f:
                f.write(data)
            print("[OK] %s -> %s (%d 字节)" % (n, dst, len(data)))


if __name__ == "__main__":
    main(sys.argv)

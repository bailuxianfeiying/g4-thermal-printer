# -*- coding: utf-8 -*-
"""在 dex 二进制里直接搜字符串常量，验证注入是否落到 dex。"""
import os
import sys

DEX = os.path.join(os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work"),
    "outdex", "classes7.dex")
data = open(DEX, "rb").read()
print("dex size:", len(data))

needles = [
    "printPartitive",
    "onSendPartitiveBmp",
    "PartitionCollect",
    "PartitionSend",
    "filterSend",
    "onRecvIfG4",
    "onConnectedIfG4",
    "shouldSkipServerAuth",
    "isG4Device",
    "isG4Name",
    "printImage",
    "printRaw",
    "onBatteryRequest",
    "shouldSkipUpgradeCheck",
    "sendPartitiveImage",
    "mergeVertically",
    "buildBmps",
    "MAX_SEGMENT_HEIGHT",
    "MAX_MERGE_HEIGHT",
    "PRINT_DENSITY",
    "toBmp",
    "floyd",
]
for n in needles:
    b = n.encode()
    c = data.count(b)
    print("%-26s %d" % (n, c))

# 类型描述符
for n in ["Lcom/paperang/gtxbridge/G4Bridge;", "Lcom/paperang/gtxbridge/G4Proto;", "Lcom/paperang/gtxbridge/G4Bitmap;"]:
    print("%-40s %d" % (n, data.count(n.encode())))

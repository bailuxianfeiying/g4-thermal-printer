# -*- coding: utf-8 -*-
"""把所有待校验 dex 复制到 ASCII 路径，再跑 dexdump，避免中文路径导致 dexdump ReadFileToString failed。"""
import os
import shutil
import subprocess

WORK = os.environ.get("G4_WORK") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")
TMP = os.path.join(os.environ.get("TEMP", r"C:\Windows\Temp"), "g4dump")
os.makedirs(TMP, exist_ok=True)
DEXDUMP = os.path.join(WORK, "sdkdl", "bt", "android-14", "dexdump.exe")

for name in ("classes.dex", "classes3.dex", "classes7.dex"):
    src = os.path.join(WORK, "outdex", name)
    dst = os.path.join(TMP, name)
    shutil.copy2(src, dst)
    outtxt = os.path.join(WORK, "dump_" + name.replace(".", "_") + ".txt")
    with open(outtxt, "wb") as f:
        r = subprocess.run([DEXDUMP, "-d", dst], stdout=f, stderr=subprocess.PIPE)
    print(name, "rc=", r.returncode, "stderr=", r.stderr.decode("utf-8", "replace")[:200],
          "txt=", os.path.getsize(outtxt))
print("TMP =", TMP)

# -*- coding: utf-8 -*-
import os
import zipfile
WORK = os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work"), hashlib, sys

APK = os.environ.get("G4_OUT_APK") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "cn.paperang.mm_g4.apk")
z = zipfile.ZipFile(APK)
names = z.namelist()
print("entries:", len(names))
for t in ("classes.dex", "classes3.dex", "classes7.dex", "resources.arsc", "AndroidManifest.xml"):
    if t not in names:
        print(t, "MISSING"); continue
    i = z.getinfo(t)
    data = z.read(t)
    print("%-22s size=%-10d comp=%d  sha256=%s" % (t, i.file_size, i.compress_type, hashlib.sha256(data).hexdigest()[:16]))
print("testzip:", z.testzip())
print("META-INF entries:", [n for n in names if n.startswith("META-INF/") and not n.endswith(".version")][:10])

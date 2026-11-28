# -*- coding: utf-8 -*-
"""Replace patched dex files in the original APK and strip old signatures.

Patched dex files:
  classes.dex  -> trust-bypass for AppSignatureVerifier (integrity check)
  classes3.dex -> skip server-side device login, battery page, no auto-update,
                  allow downscale in ViewPageCaptureHelper
  classes7.dex -> com.paperang.gtxbridge injected (Memobird G4 support)

CRITICAL: every entry keeps its ORIGINAL compress_type. resources.arsc and the
5829 STORED entries must stay STORED, otherwise Android 11+ refuses to install
with a "not compatible with this system" style error.
"""
import os
import sys
import zipfile

# 路径约定（都可用环境变量覆盖）：
#   G4_WORK      中间产物目录，默认 <android>/work
#   G4_SRC_APK   原始喵喵机 APK，默认 <仓库根>/cn.paperang.mm.apk
HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("G4_WORK") or os.path.join(os.path.dirname(HERE), "work")
SRC = os.environ.get("G4_SRC_APK") or os.path.join(
    os.path.dirname(os.path.dirname(HERE)), "cn.paperang.mm.apk")
OUTDEX = os.path.join(WORK, "outdex")
DST = os.path.join(WORK, "mm_g4_unsigned.apk")

# dex name inside the apk -> patched file on disk
DEX_MAP = {
    "classes.dex": os.path.join(OUTDEX, "classes.dex"),
    "classes7.dex": os.path.join(OUTDEX, "classes7.dex"),
    "classes3.dex": os.path.join(OUTDEX, "classes3.dex"),
}

STRIP_EXACT = {"META-INF/MANIFEST.MF", "META-INF/CERT.SF", "META-INF/CERT.RSA",
               "META-INF/G4.SF", "META-INF/G4.RSA"}

if not os.path.exists(SRC):
    sys.exit("[FAIL] missing source apk: " + SRC)
for name, path in DEX_MAP.items():
    if not os.path.exists(path):
        sys.exit("[FAIL] missing patched dex for %s: %s" % (name, path))

if os.path.exists(DST):
    os.remove(DST)

new_dex = {}
for name, path in DEX_MAP.items():
    with open(path, "rb") as f:
        new_dex[name] = f.read()
    print("[..] %s  <- %s (%d bytes)" % (name, path, os.path.getsize(path)))

replaced = set()
stripped = []
count = 0
stored_kept = 0

with zipfile.ZipFile(SRC, "r") as zin:
    infos = zin.infolist()
    names = set(i.filename for i in infos)
    for name in DEX_MAP:
        if name not in names:
            sys.exit("[FAIL] %s not found in apk" % name)
    with zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in infos:
            name = info.filename
            if name in STRIP_EXACT:
                stripped.append(name)
                continue
            data = zin.read(name)
            if name in new_dex:
                data = new_dex[name]
                replaced.add(name)
            # Reuse the ORIGINAL ZipInfo so compress_type / date_time are kept.
            zi = zipfile.ZipInfo(name, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zi.internal_attr = info.internal_attr
            zi.create_system = info.create_system
            zout.writestr(zi, data)
            count += 1
            if info.compress_type == 0:
                stored_kept += 1

missing = set(DEX_MAP) - replaced
if missing:
    sys.exit("[FAIL] these dex were not replaced: %s" % ", ".join(sorted(missing)))

# hard checks
with zipfile.ZipFile(DST, "r") as zc:
    arsc = zc.getinfo("resources.arsc")
    if arsc.compress_type != 0:
        sys.exit("[FAIL] resources.arsc got compressed (type=%d), install would fail" % arsc.compress_type)
    for name, path in DEX_MAP.items():
        got = zc.getinfo(name).file_size
        want = os.path.getsize(path)
        if got != want:
            sys.exit("[FAIL] %s size mismatch in output: %d != %d" % (name, got, want))

print("[OK] entries written: %d (STORED kept: %d)" % (count, stored_kept))
print("[OK] dex replaced: %s" % ", ".join(sorted(replaced)))
print("[OK] resources.arsc compress_type = 0 (STORED)  <-- verified")
print("[OK] stripped: %s" % ", ".join(stripped))
print("[OK] output: %s (%d bytes)" % (DST, os.path.getsize(DST)))

# -*- coding: utf-8 -*-
"""Patch classes.dex smali to bypass the app's own integrity (signature) check.

Anchor strategy: exact long anchor + assert count == 1; re-running is a no-op (SKIP);
any mismatch raises SystemExit instead of silently skipping.
"""
import io
import os
import sys

# 路径约定：中间产物目录，默认 <android>/work，可用环境变量 G4_WORK 覆盖。
# 本文件位于 android/patches/ 下，故向上一级再进 work。
WORK = os.environ.get("G4_WORK") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")
SMALI = os.path.join(WORK, "smali1_orig")
VERIFIER = os.path.join(SMALI, "cn", "paperang", "mm", "app", "AppSignatureVerifier.smali")
ANTIDBG = os.path.join(SMALI, "cn", "paperang", "mm", "utils", "AntiDebug.smali")

TAG_BANNED = "gtxbridge/patch"


def read(path):
    if not os.path.exists(path):
        sys.exit("[FAIL] missing file: " + path)
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def patch(path, old, new, label):
    text = read(path)
    if new in text:
        print("[SKIP] %s (already patched)" % label)
        return
    n = text.count(old)
    if n != 1:
        sys.exit("[FAIL] %s anchor matched %d times (expected 1) in %s" % (label, n, path))
    write(path, text.replace(old, new, 1))
    print("[OK]   %s" % label)


# 1) shouldVerify(z) -> always false  => verifyInstalledPackage() returns true
OLD1 = (
    ".method public static shouldVerify(Z)Z\n"
    "    .registers 1\n"
    "\n"
    "    .line 0\n"
    "    xor-int/lit8 p0, p0, 0x1\n"
    "\n"
    "    return p0\n"
    ".end method"
)
NEW1 = (
    ".method public static shouldVerify(Z)Z\n"
    "    .registers 1\n"
    "\n"
    "    .line 0\n"
    "    # patched by gtxbridge: never run the trusted-signature digest check\n"
    "    const/4 p0, 0x0\n"
    "\n"
    "    return p0\n"
    ".end method"
)
patch(VERIFIER, OLD1, NEW1, "AppSignatureVerifier.shouldVerify -> false")

# 2) matchesTrustedDigest(...) -> always true (belt and braces if any code path
#    calls it directly, bypassing shouldVerify)
text = read(VERIFIER)
if ".method public static matchesTrustedDigest" not in text:
    sys.exit("[FAIL] matchesTrustedDigest not found in " + VERIFIER)
start = text.index(".method public static matchesTrustedDigest")
end = text.index(".end method", start) + len(".end method")
body = text[start:end]
if "patched by gtxbridge: digest always trusted" in body:
    print("[SKIP] AppSignatureVerifier.matchesTrustedDigest (already patched)")
else:
    sig_line = body.split("\n", 1)[0]
    regs = 1
    for line in body.split("\n"):
        s = line.strip()
        if s.startswith(".registers"):
            regs = int(s.split()[1])
            break
    new_body = (
        sig_line + "\n"
        "    .registers %d\n"
        "\n"
        "    # patched by gtxbridge: digest always trusted\n"
        "    const/4 v0, 0x1\n"
        "\n"
        "    return v0\n"
        ".end method" % regs
    )
    write(VERIFIER, text[:start] + new_body + text[end:])
    print("[OK]   AppSignatureVerifier.matchesTrustedDigest -> true")

# 3) AntiDebug lives in classes4.dex, not classes.dex: nothing to do here.
#    It only exits when isDebuggable or a debugger/TracerPid is present, neither
#    of which happens for a normally installed release build, so it is left alone
#    to keep the patch surface minimal.
if not os.path.exists(ANTIDBG):
    print("[SKIP] AntiDebug (lives in classes4.dex, not patched by design)")
    print("[DONE] classes.dex smali patched")
    raise SystemExit(0)
text = read(ANTIDBG)
if ".method public static antiDebugExit" not in text:
    sys.exit("[FAIL] antiDebugExit not found in " + ANTIDBG)
start = text.index(".method public static antiDebugExit")
end = text.index(".end method", start) + len(".end method")
body = text[start:end]
if "patched by gtxbridge: anti-debug disabled" in body:
    print("[SKIP] AntiDebug.antiDebugExit (already patched)")
else:
    sig_line = body.split("\n", 1)[0]
    regs = 0
    for line in body.split("\n"):
        s = line.strip()
        if s.startswith(".registers") or s.startswith(".locals"):
            regs = int(s.split()[1])
            break
    new_body = (
        sig_line + "\n"
        "    .registers %d\n"
        "\n"
        "    # patched by gtxbridge: anti-debug disabled\n"
        "    return-void\n"
        ".end method" % regs
    )
    write(ANTIDBG, text[:start] + new_body + text[end:])
    print("[OK]   AntiDebug.antiDebugExit -> return-void")

print("[DONE] classes.dex smali patched")

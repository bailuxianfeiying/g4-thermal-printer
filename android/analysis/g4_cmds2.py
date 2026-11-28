import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("G4_WORK") or os.path.join(os.path.dirname(HERE), "work")
sys.path.insert(0, HERE)
import parse_frames3 as pf  # noqa: E402

# 抓包文件不进仓库（含设备 MAC/SN）。异常：python g4_cmds2.py <a.cfa> [b.cfa ...]
CAPTURE_DIR = os.path.join(WORK, "capture")
if len(sys.argv) > 1:
    caps = sys.argv[1:]
else:
    # work/ 下所有 capture* 目录一起扫（多次抓包往往分开放）
    caps = []
    if os.path.isdir(WORK):
        for d in sorted(os.listdir(WORK)):
            full = os.path.join(WORK, d)
            if d.startswith("capture") and os.path.isdir(full):
                caps += sorted(os.path.join(full, f) for f in os.listdir(full)
                               if f.lower().endswith(".cfa"))
if not caps:
    sys.exit("没有找到抓包文件：请放到 %s 下，或作为参数传入。" % CAPTURE_DIR)

for cap in caps:
    print("====", cap.split("\\")[-1])
    recs = pf.parse_snoop(cap)
    pdus = pf.acl_pdus(recs)
    streams, _ = pf.rfcomm_streams(pdus)
    for key, st in streams.items():
        if len(st) < 5:
            continue
        for fr in pf.scan_frames(st):
            off, cmd, data, raw = fr[0], fr[1], fr[2], fr[3]
            if cmd == 4:
                continue
            print("   %s cmd=0x%02x raw=%s" % (key[0], cmd, raw.hex()))
print("done")

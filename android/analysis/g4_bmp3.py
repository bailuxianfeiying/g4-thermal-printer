import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("G4_WORK") or os.path.join(os.path.dirname(HERE), "work")
sys.path.insert(0, HERE)
import parse_frames3 as pf  # noqa: E402

# 抓包文件不进仓库（含设备 MAC/SN）。把 .cfa 放到 work/capture/ 下，或用参数指定。
CAPTURE_DIR = os.path.join(WORK, "capture")
if len(sys.argv) > 1:
    caps = sys.argv[1:]
elif os.path.isdir(CAPTURE_DIR):
    caps = sorted(os.path.join(CAPTURE_DIR, f) for f in os.listdir(CAPTURE_DIR)
                  if f.lower().endswith(".cfa"))
else:
    caps = []
if not caps:
    sys.exit("没有找到抓包文件：请放到 %s 下，或作为参数传入。" % CAPTURE_DIR)

for cap in caps:
    print("====", cap)
    recs = pf.parse_snoop(cap)
    pdus = pf.acl_pdus(recs)
    streams, _ = pf.rfcomm_streams(pdus)
    for key, st in streams.items():
        if len(st) < 100:
            continue
        groups = {}
        for fr in pf.scan_frames(st):
            off, cmd, payload, raw = fr[0], fr[1], fr[2], fr[3]
            if cmd != 4:
                continue
            data = payload
            i = 0
            startNo = curNo = None
            img = b''
            while i + 2 < len(data):
                t = data[i]
                ln = data[i + 1] | (data[i + 2] << 8)
                d = data[i + 3:i + 3 + ln]
                if t == 0x0B and len(d) >= 2:
                    startNo = d[0] | (d[1] << 8)
                elif t == 0x0C and len(d) >= 2:
                    curNo = d[0] | (d[1] << 8)
                elif t == 8:
                    img = d
                i += 3 + ln
            if img:
                groups.setdefault(startNo, []).append((curNo, img))
        for s in sorted(groups):
            lst = sorted(groups[s])
            buf = bytearray()
            for c, img in lst:
                buf.extend(img)
            print("  dir=%s startNo=%d packets=%d payload=%d" % (key[0], s, len(lst), len(buf)))
            p = 0
            n = 0
            while True:
                q = buf.find(b'BM', p)
                if q < 0 or q + 62 > len(buf):
                    break
                bfSize, = struct.unpack('<I', buf[q + 2:q + 6])
                offbits, = struct.unpack('<I', buf[q + 10:q + 14])
                w, = struct.unpack('<i', buf[q + 18:q + 22])
                h, = struct.unpack('<i', buf[q + 22:q + 26])
                bits, = struct.unpack('<H', buf[q + 28:q + 30])
                if 0 < w < 2000 and -5000 < h < 5000 and bits == 1 and offbits == 62:
                    rowBytes = ((w + 31) // 32) * 4
                    calc = 62 + rowBytes * abs(h)
                    print("    BMP#%d off=%d bfSize=%d w=%d h=%d calc=%d %s" % (
                        n, q, bfSize, w, h, calc, "OK" if bfSize == calc else "MISMATCH"))
                    n += 1
                p = q + 2
            print("    BMP count = %d" % n)
print("done")

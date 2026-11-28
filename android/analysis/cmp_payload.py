# -*- coding: utf-8 -*-
"""按 startNo/curNo 切分打印组，逐字节比对两次打印的 payload。"""
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("G4_WORK") or os.path.join(os.path.dirname(HERE), "work")
sys.path.insert(0, HERE)
import parse_frames3 as pf  # noqa: E402

# 抓包文件不进仓库（含设备 MAC/SN）。用法：python cmp_payload.py <抓包.cfa>
CAP = sys.argv[1] if len(sys.argv) > 1 else os.path.join(WORK, "capture", "print_session.cfa")


def tlv_dump(data):
    out = []
    i = 0
    n = len(data)
    while i + 3 <= n:
        tag = data[i]
        ln = data[i + 1] | (data[i + 2] << 8)
        if i + 3 + ln > n:
            out.append((tag, data[i + 3:]))
            break
        out.append((tag, data[i + 3:i + 3 + ln]))
        i += 3 + ln
    return out


recs = pf.parse_snoop(CAP)
pdus = pf.acl_pdus(recs)
streams, _ = pf.rfcomm_streams(pdus)

host = None
for key, st in streams.items():
    if len(st) > 1000:
        host = (key, st)
if host is None:
    print("no host stream")
    sys.exit(1)

key, st = host
frames = pf.scan_frames(st)
print("stream", key, "frames", len(frames))

# 切组：curNo == 1 开始新组
groups = []
cur = None
for fr in frames:
    off, cmd, data, raw = fr[0], fr[1], fr[2], fr[3]
    if cmd != 4:
        continue
    tl = {}
    for tag, val in tlv_dump(data):
        tl[tag] = val
    if 0x08 not in tl:
        continue
    cur_no = tl.get(0x0C, b"\x00\x00")
    c = cur_no[0] | (cur_no[1] << 8) if len(cur_no) >= 2 else cur_no[0]
    start = tl.get(0x0B, b"\x00\x00")
    s = start[0] | (start[1] << 8) if len(start) >= 2 else start[0]
    if c == 1 or cur is None:
        cur = {"start": s, "chunks": [], "offs": []}
        groups.append(cur)
    cur["chunks"].append(tl[0x08])
    cur["offs"].append(off)

print("打印组数 =", len(groups))
digests = []
for gi, g in enumerate(groups):
    payload = b"".join(g["chunks"])
    h = hashlib.sha256(payload).hexdigest()
    digests.append(h)
    print("  组%d: startNo=%d 包数=%d payload=%d 字节 sha256=%s"
          % (gi + 1, g["start"], len(g["chunks"]), len(payload), h[:32]))

if len(groups) >= 2:
    a = b"".join(groups[0]["chunks"])
    b = b"".join(groups[1]["chunks"])
    print()
    print("两次 payload 长度: %d vs %d" % (len(a), len(b)))
    print("完全相同:", a == b)
    if a != b:
        diff = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
        print("不同字节数:", len(diff), "首个差异位置:", diff[0] if diff else None)
        if diff:
            i = diff[0]
            print("  位置 %d: %02x vs %02x" % (i, a[i], b[i]))

# 每组打印后的 BMP 头
for gi, g in enumerate(groups):
    payload = b"".join(g["chunks"])
    off = payload.find(b"BM")
    print()
    print("组%d BMP 头 @%d: %s" % (gi + 1, off, payload[off:off + 62].hex() if off >= 0 else "none"))
    if off >= 0 and len(payload) >= off + 62:
        import struct
        bfSize = struct.unpack_from("<I", payload, off + 2)[0]
        bfOffBits = struct.unpack_from("<I", payload, off + 10)[0]
        w = struct.unpack_from("<i", payload, off + 18)[0]
        h = struct.unpack_from("<i", payload, off + 22)[0]
        bpp = struct.unpack_from("<H", payload, off + 28)[0]
        print("     bfSize=%d bfOffBits=%d w=%d h=%d bpp=%d 期望=%d"
              % (bfSize, bfOffBits, w, h, bpp, 62 + ((w + 31) // 32) * 4 * abs(h)))

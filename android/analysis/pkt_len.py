# -*- coding: utf-8 -*-
"""Per-packet image length and whether each packet starts a new BMP."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("G4_WORK") or os.path.join(os.path.dirname(HERE), "work")
sys.path.insert(0, HERE)
import parse_frames3 as pf  # noqa: E402

if len(sys.argv) < 2:
    sys.exit("用法: python pkt_len.py <抓包.cfa>")
path = sys.argv[1]
recs = pf.parse_snoop(path)
pdus = pf.acl_pdus(recs)
streams, _ = pf.rfcomm_streams(pdus)
st = streams[('HOST', 0x0040, 2)]
frames = pf.scan_frames(bytes(st))

print("%-4s %-4s %-6s %-8s %s" % ("g", "curNo", "imgLen", "total", "head8"))
total_bytes = 0
for off, cmd, data, raw in frames:
    i = 0
    t = {}
    while i + 3 <= len(data):
        c = data[i]
        ln = data[i + 1] | (data[i + 2] << 8)
        t[c] = data[i + 3:i + 3 + ln]
        i += 3 + ln
    cn = t[0x0C][0] | (t[0x0C][1] << 8) if 0x0C in t else -1
    sn = t[0x0B][0] | (t[0x0B][1] << 8) if 0x0B in t else -1
    img = t.get(0x08, b'')
    mark = "  <== BMP" if img[:2] == b'BM' else ""
    print("%-4d %-4d %-6d %-8d %s%s" % (sn, cn, len(img), len(raw), img[:8].hex(' '), mark))
    total_bytes += len(img)

print("\nsum of img bytes = %d" % total_bytes)

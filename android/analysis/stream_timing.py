# -*- coding: utf-8 -*-
"""Map RFCOMM stream byte offsets to timestamps, then measure print frame cadence."""
import sys
import struct

if len(sys.argv) < 2:
    sys.exit("用法: python stream_timing.py <抓包.cfa>")
path = sys.argv[1]
data = open(path, 'rb').read()
off = 16
recs = []
while off + 24 <= len(data):
    orig_len, incl_len, flags, drops, ts = struct.unpack('>IIIIq', data[off:off + 24])
    off += 24
    pkt = data[off:off + incl_len]
    off += incl_len
    if off > len(data):
        break
    recs.append((flags, ts, pkt))

base = recs[0][1]
buf = {}
# streams: key -> (bytearray, list of (end_offset, t_ms))
streams = {}
for flags, ts, pkt in recs:
    if not pkt or pkt[0] != 0x02:
        continue
    p = pkt[1:]
    if len(p) < 4:
        continue
    h = struct.unpack('<H', p[0:2])[0]
    dlen = struct.unpack('<H', p[2:4])[0]
    body = p[4:4 + dlen]
    handle = h & 0x0FFF
    pb = (h >> 12) & 0x3
    src = 'HOST' if (flags & 1) == 0 else 'CTRL'
    key = (src, handle)
    if pb in (0x2, 0x0):
        buf[key] = bytearray(body)
    elif pb == 0x1:
        buf.setdefault(key, bytearray()).extend(body)
    b = buf.get(key)
    if b is None or len(b) < 4:
        continue
    l2len = struct.unpack('<H', bytes(b[0:2]))[0]
    if len(b) < 4 + l2len:
        continue
    cid = struct.unpack('<H', bytes(b[2:4]))[0]
    payload = bytes(b[4:4 + l2len])
    buf[key] = bytearray(bytes(b[4 + l2len:]))

    if cid == 0x0001 or len(payload) < 4:
        continue
    addr = payload[0]
    dlci = addr >> 2
    if dlci == 0:
        continue
    skey = (src, cid, dlci)
    st = streams.setdefault(skey, [bytearray(), []])
    i = 0
    while i + 4 <= len(payload):
        a = payload[i]
        if a != addr:
            i += 1
            continue
        ln = payload[i + 2]
        j = i + 3
        if ln & 0x01:
            ln = ln >> 1
        else:
            if j >= len(payload):
                break
            ln = (ln >> 1) | (payload[j] << 7)
            j += 1
        info = payload[j:j + ln]
        if len(info) < ln:
            break
        st[0].extend(info)
        st[1].append((len(st[0]), (ts - base) / 1000.0))
        i = j + ln

key = ('HOST', 0x0040, 2)
st, marks = streams[key]
stream = bytes(st)
print("HOST stream bytes=%d marks=%d" % (len(stream), len(marks)))


def time_at(p):
    for end, t in marks:
        if p < end:
            return t
    return marks[-1][1]


# scan frames
frames = []
i = 0
n = len(stream)
while i < n:
    if stream[i] != 0xAA:
        i += 1
        continue
    if i + 5 > n:
        break
    ln = stream[i + 1] | (stream[i + 2] << 8)
    total = 4 + ln
    if ln == 0 or ln > 4096 or i + total > n:
        i += 1
        continue
    body = stream[i:i + total]
    if sum(body) & 0xFF:
        i += 1
        continue
    frames.append((i, body[3], bytes(body[4:4 + ln]), total))
    i += total

print("frames=%d" % len(frames))
print("\nframe send time (ms from capture start):")
prev = None
deltas = []
for off_, cmd, d, total in frames:
    t = time_at(off_)
    dl = "" if prev is None else "  +%8.2f ms" % (t - prev)
    print("  @%06d t=%9.2f cmd=0x%02X len=%5d%s" % (off_, t, cmd, total, dl))
    if prev is not None:
        deltas.append(t - prev)
    prev = t

if deltas:
    s = sorted(deltas)
    print("\ndelta ms: min=%.2f p10=%.2f p50=%.2f p90=%.2f max=%.2f" % (
        s[0], s[len(s) // 10], s[len(s) // 2], s[int(len(s) * .9)], s[-1]))

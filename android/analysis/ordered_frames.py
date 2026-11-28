# -*- coding: utf-8 -*-
"""Timestamp every frame in BOTH directions to establish the real ordering."""
import sys
import struct

if len(sys.argv) < 2:
    sys.exit("用法: python ordered_frames.py <抓包.cfa>")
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


def time_at(marks, p):
    for end, t in marks:
        if p < end:
            return t
    return marks[-1][1]


rows = []
for key, (st, marks) in streams.items():
    stream = bytes(st)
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
        rows.append((time_at(marks, i), key[0], key[1], body[3] & 0xFF, bytes(body[4:4 + ln]), total))
        i += total

rows.sort()
print("%-6s %-10s %-6s %-5s %s" % ("dir", "t(ms)", "cid", "cmd", "detail"))
for t, src, cid, cmd, d, total in rows:
    # decode TLVs for short frames
    subs = []
    k = 0
    ok = True
    while k + 3 <= len(d):
        c = d[k]
        l2 = d[k + 1] | (d[k + 2] << 8)
        if k + 3 + l2 > len(d):
            ok = False
            break
        v = d[k + 3:k + 3 + l2]
        if c != 0x08:
            subs.append("t%02X=%s" % (c, v.hex() if len(v) <= 8 else v[:8].hex() + ".."))
        else:
            subs.append("img[%d]" % len(v))
        k += 3 + l2
    print("%-6s %10.2f cid=%04X cmd=%02X len=%4d  %s" % (
        src, t, cid, cmd, total, " ".join(subs) if subs else d.hex()))

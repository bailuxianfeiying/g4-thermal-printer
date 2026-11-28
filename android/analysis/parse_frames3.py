# -*- coding: utf-8 -*-
"""Parse btsnoop -> reassemble ACL fragments -> L2CAP -> RFCOMM -> GTx 0xAA frames."""
import struct
import sys
import os

CMDS = {
    0x01: 'HAND', 0x02: 'SET_TYPE0', 0x03: 'SETTING', 0x04: 'PRINT',
    0x05: 'FW_UPDATE', 0x06: 'ICON', 0x07: 'TEXT', 0x08: 'IMAGE',
    0x09: 'QRCODE', 0x0A: 'EMOJI', 0x0B: 'START_NO', 0x0C: 'CUR_NO',
    0x0D: 'FEED', 0x0E: 'SEQ', 0x10: 'UNDERLINE', 0x11: 'BOLD',
    0x13: 'SET_TYPE2', 0x16: 'LONG_PIC', 0x17: 'NO_HEADER', 0x18: 'NO_FOOTER',
    0x19: 'DENSITY_NEW', 0x1A: 'BATTERY',
}


def parse_snoop(path):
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
    return recs


def acl_pdus(recs):
    """Reassemble HCI ACL fragments into complete L2CAP PDUs."""
    out = []
    buf = {}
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
        if pb == 0x2 or pb == 0x0:  # first fragment (or unsegmented)
            buf[key] = bytearray(body)
        elif pb == 0x1:  # continuation
            buf.setdefault(key, bytearray()).extend(body)
        # try to emit complete L2CAP PDU
        b = buf.get(key)
        if b is not None and len(b) >= 4:
            l2len = struct.unpack('<H', bytes(b[0:2]))[0]
            if len(b) >= 4 + l2len:
                cid = struct.unpack('<H', bytes(b[2:4]))[0]
                out.append((src, cid, bytes(b[4:4 + l2len])))
                rest = bytes(b[4 + l2len:])
                buf[key] = bytearray(rest)
    return out


def rfcomm_streams(pdus):
    """Split RFCOMM UIH frames into per-DLCI byte streams."""
    streams = {}
    dlci_of = {}
    for src, cid, payload in pdus:
        if cid == 0x0001:
            continue
        if len(payload) < 4:
            continue
        addr = payload[0]
        dlci = addr >> 2
        key = (src, cid, dlci)
        i = 0
        # RFCOMM multiplexer control channel DLCI 0 carries commands; skip
        if dlci == 0:
            continue
        while i + 4 <= len(payload):
            a = payload[i]
            ctrl = payload[i + 1]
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
            streams.setdefault(key, bytearray()).extend(info)
            i = j + ln
            # optional FCS byte for UIH with CRC
    return streams, dlci_of


def scan_frames(stream):
    out = []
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
        out.append((i, body[3], bytes(body[4:4 + ln]), bytes(body)))
        i += total
    return out


def describe(cmd, data):
    parts = []
    i = 0
    while i + 3 <= len(data):
        sub = data[i]
        ln = data[i + 1] | (data[i + 2] << 8)
        if i + 3 + ln > len(data):
            break
        parts.append((sub, data[i + 3:i + 3 + ln]))
        i += 3 + ln
    if i != len(data) or not parts:
        return "%-12s len=%4d raw=%s" % (CMDS.get(cmd, '?'), len(data), data[:48].hex())
    txt = ", ".join("s%02X[%d]:%s" % (s, len(v), v[:20].hex() + ('..' if len(v) > 20 else '')) for s, v in parts)
    return "%-12s len=%4d %s" % (CMDS.get(cmd, '?'), len(data), txt)


def main(path, show_all=False):
    recs = parse_snoop(path)
    pdus = acl_pdus(recs)
    streams, _ = rfcomm_streams(pdus)
    print("== %s ==" % os.path.basename(path))
    print("acl pdus=%d streams=%d" % (len(pdus), len(streams)))
    for key in sorted(streams, key=lambda k: -len(streams[k])):
        st = streams[key]
        print("  %s cid=0x%04X dlci=%d : %d bytes" % (key[0], key[1], key[2], len(st)))

    for key in sorted(streams, key=lambda k: -len(streams[k])):
        st = streams[key]
        fs = scan_frames(st)
        print("\n--- %s cid=0x%04X dlci=%d frames=%d ---" % (key[0], key[1], key[2], len(fs)))
        if not fs:
            print("  head: %s" % st[:64].hex())
            continue
        hist = {}
        for _, cmd, data, raw in fs:
            hist[cmd] = hist.get(cmd, 0) + 1
        print("histogram: " + ", ".join("%s(%02X)x%d" % (CMDS.get(c, '?'), c, n) for c, n in sorted(hist.items())))
        shown = fs if show_all else fs[:80]
        for off, cmd, data, raw in shown:
            print("  @%06d %s" % (off, describe(cmd, data)))
    return streams


if __name__ == '__main__':
    show_all = '--all' in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    for f in args:
        main(f, show_all)
        print()


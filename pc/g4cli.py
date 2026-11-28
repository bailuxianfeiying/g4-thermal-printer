# -*- coding: utf-8 -*-
"""咕咕机 G4 命令行打印工具

  python g4cli.py list                列出蓝牙串口并探测哪一个是 G4
  python g4cli.py status              查询电量 / SN
  python g4cli.py test                打测试页
  python g4cli.py print 文件...       打印 PDF / 图片 / 文本
  python g4cli.py watch 目录          监视目录：把文件丢进去就自动打印

print 选项:
  --density N      浓度 1-15 (默认 15)
  --bold N         加粗 0/1/2/3 (默认 1)
  --no-dither      关闭抖动（默认对文字关闭，照片建议 --dither 打开）
  --dither         打开抖动
  --pages 1-3,5    只打指定页（PDF）
  --gap MM         页间空白毫米 (默认 4)
  --lead MM        页首空白毫米 (默认 2)
  --width DOTS     打印宽度，默认 576
  --port COM5      指定端口，默认自动探测
  --copy N         重复打印 N 份
"""
import argparse
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g4drv


def out(msg):
    print(msg, flush=True)


def connect(args_port=None, quiet=False):
    """返回已连接的 G4；失败时返回 None 并打印原因。"""
    if args_port:
        info = g4drv.probe_port(args_port)
        if not info:
            out("端口 %s 无响应（打印机可能未开机，或被别的程序占用）" % args_port)
            return None, None
        g = g4drv.G4(args_port)
        return g, info
    if not quiet:
        out("扫描蓝牙串口 …")
    port, info = g4drv.detect_g4()
    if not port:
        out("没有找到能握手的咕咕机。检查：1) 打印机已开机 2) Windows 已配对 MEMOBIRD G4 3) 在蓝牙范围内")
        return None, None
    if not quiet:
        out("已连接 %s" % port)
    g = g4drv.G4(port)
    return g, info


def describe(info):
    if not info:
        return "无响应"
    parts = []
    bat = info.get(0x04, b"")[:1]
    if bat:
        parts.append("电量 %d%%" % bat[0])
    sn = info.get(0x0F, b"")
    if sn:
        try:
            parts.append("SN " + sn.decode("ascii"))
        except Exception:
            pass
    return "  ".join(parts) or "已连接"


def parse_pages(s, n):
    if not s:
        return None
    out_ = []
    for part in s.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            try:
                a, b = int(a), int(b)
            except ValueError:
                continue
            out_ += [i for i in range(a, b + 1) if 1 <= i <= n]
        else:
            try:
                i = int(part)
            except ValueError:
                continue
            if 1 <= i <= n:
                out_.append(i)
    return sorted(set(out_))


def do_print_file(g, path, args):
    if not os.path.exists(path):
        out("找不到文件: %s" % path)
        return 0, 0
    t0 = time.time()
    try:
        pages = g4drv.render_file(path, args.width, None)
    except Exception as e:
        out("无法解析 %s: %s" % (path, e))
        return 0, 0
    if args.pages and os.path.splitext(path)[1].lower() == ".pdf":
        idx = parse_pages(args.pages, len(pages))
        if idx:
            pages = [pages[i - 1] for i in idx]
    out("%s: %d 页, 解析 %.1fs" % (os.path.basename(path), len(pages), time.time() - t0))
    done = 0
    for rep in range(max(1, args.copy)):
        for i, img in enumerate(pages):
            lead = args.lead if (i == 0 and rep == 0) else 0.0
            padded = g4drv.pad_image(img, top_mm=lead, bottom_mm=args.gap)
            bmp, w, h = g4drv.to_bmp(padded, args.width, args.bold, args.black_cut,
                                     args.white_cut, args.dither)
            ok, cost, ack = g4drv.print_bmp(g, bmp, args.density)
            mm = h * g4drv.MM_PER_DOT
            if ok:
                done += 1
                out("  第 %d/%d 页 ✓  %.0fmm  %.2fs" % (i + 1, len(pages), mm, cost))
            else:
                out("  第 %d/%d 页 ✗  %.0fs 无回执（已停止）" % (i + 1, len(pages), cost))
                return done, len(pages)
    return done, len(pages) * max(1, args.copy)


def cmd_list(args):
    ports = g4drv.find_g4_ports()
    if not ports:
        out("没有蓝牙串口。请先在「设置 → 蓝牙」里配对 MEMOBIRD G4。")
        return 1
    out("蓝牙串口 %d 个，正在探测 …" % len(ports))
    port, info = g4drv.detect_g4(ports)
    for p, d in ports:
        mark = "  <== G4" if p == port else ""
        out("  %-6s %s%s" % (p, d, mark))
    if port:
        out("设备信息: %s" % describe(info))
        return 0
    out("注意: 这些端口都没有握手成功。打印机可能未开机。")
    return 2


def cmd_status(args):
    g, info = connect(args.port)
    if not g:
        return 2
    try:
        out("端口 %s  %s" % (g.port, describe(info)))
        return 0
    finally:
        g.close()


def cmd_test(args):
    g, info = connect(args.port)
    if not g:
        return 2
    try:
        from PIL import Image, ImageDraw
        img = Image.new("L", (args.width, 260), 255)
        d = ImageDraw.Draw(img)
        d.text((14, 12), "咕咕机 G4 打印测试", font=g4drv._font(40), fill=0)
        d.text((14, 74), "电脑蓝牙直连 · GTx 协议", font=g4drv._font(24), fill=0)
        d.text((14, 112), "%d 点 / 300dpi / 浓度 %d" % (args.width, args.density), font=g4drv._font(24), fill=0)
        d.text((14, 150), time.strftime("%Y-%m-%d %H:%M:%S"), font=g4drv._font(24), fill=0)
        for i in range(0, args.width, 8):
            d.line([(i, 200), (i, 236)], fill=0)
        img = g4drv.pad_image(img, top_mm=args.lead, bottom_mm=args.gap)
        bmp, w, h = g4drv.to_bmp(img, args.width, args.bold, args.black_cut, args.white_cut, args.dither)
        ok, cost, ack = g4drv.print_bmp(g, bmp, args.density)
        out("测试页 %s (%.2fs)" % ("成功" if ok else "超时", cost))
        return 0 if ok else 3
    finally:
        g.close()


def cmd_print(args):
    files = []
    for pat in args.files:
        if any(ch in pat for ch in "*?"):
            files += sorted(glob.glob(pat))
        else:
            files.append(pat)
    if not files:
        out("没有可打印的文件")
        return 1
    g, info = connect(args.port)
    if not g:
        return 2
    try:
        tag = describe(info)
        out("已连接 %s  %s" % (g.port, tag))
        total_ok = total_all = 0
        for f in files:
            ok, n = do_print_file(g, f, args)
            total_ok += ok
            total_all += n
        out("完成 %d/%d 页" % (total_ok, total_all))
        return 0 if total_ok == total_all else 3
    finally:
        g.close()


EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff",
        ".txt", ".md", ".csv", ".log")


def cmd_watch(args):
    folder = os.path.abspath(args.folder)
    os.makedirs(folder, exist_ok=True)
    sub = os.path.join(folder, "printed")
    os.makedirs(sub, exist_ok=True)
    out("监视目录: %s" % folder)
    out("把 PDF/图片/文本拖进这个文件夹，就会自动打印；打过的会被移到 printed\\ 子目录。")
    out("Ctrl+C 退出。")
    seen = set()
    g = None
    try:
        while True:
            for name in sorted(os.listdir(folder)):
                p = os.path.join(folder, name)
                if not os.path.isfile(p):
                    continue
                if not name.lower().endswith(EXTS):
                    continue
                if p in seen:
                    continue
                # 等文件写完（大小稳定）
                s1 = os.path.getsize(p)
                time.sleep(1.0)
                if os.path.getsize(p) != s1:
                    continue
                seen.add(p)
                out("\n>>> %s" % name)
                if not g:
                    g, _info = connect(args.port)
                    if not g:
                        out("    打印机不可用，稍后重试")
                        seen.discard(p)
                        time.sleep(3)
                        continue
                try:
                    do_print_file(g, p, args)
                except Exception as e:
                    out("    打印失败: %s" % e)
                    try:
                        g.close()
                    except Exception:
                        pass
                    g = None
                try:
                    os.replace(p, os.path.join(sub, name))
                except Exception:
                    pass
            time.sleep(1.5)
    except KeyboardInterrupt:
        out("\n退出")
    finally:
        if g:
            g.close()
    return 0


def build_parser():
    p = argparse.ArgumentParser(description="咕咕机 G4 命令行打印工具", add_help=True)
    p.add_argument("--port", default=None, metavar="COM5",
                   help="指定串口，默认并发探测所有蓝牙串口")
    p.add_argument("--density", type=int, default=15, metavar="N",
                   help="打印浓度 1-15（默认 15）")
    p.add_argument("--bold", type=int, default=1, metavar="N",
                   help="加粗 0/1/2/3：0 关、1 水平扩 1px、2 四邻域、3 水平扩 2px（默认 1）")
    p.add_argument("--width", type=int, default=g4drv.DOTS, metavar="DOTS",
                   help="渲染宽度点数，整页等比缩放不裁切（默认 %d）" % g4drv.DOTS)
    p.add_argument("--black-cut", dest="black_cut", type=int, default=96, metavar="N",
                   help="黑阈值 0-255，灰度不高于此值直接判黑（默认 96）")
    p.add_argument("--white-cut", dest="white_cut", type=int, default=235, metavar="N",
                   help="白阈值 0-255，灰度不低于此值直接判白（默认 235）")
    p.add_argument("--gap", type=float, default=4.0, metavar="MM",
                   help="页与页之间的空白毫米（默认 4）")
    p.add_argument("--lead", type=float, default=2.0, metavar="MM",
                   help="第一张纸顶部留白毫米（默认 2）")
    p.add_argument("--pages", default=None, metavar="SPEC",
                   help="只打指定页，仅对 PDF 生效，如 1-3,5")
    p.add_argument("--copy", type=int, default=1, metavar="N",
                   help="重复打印份数（默认 1）")
    dg = p.add_mutually_exclusive_group()
    dg.add_argument("--dither", dest="dither", action="store_true", default=False,
                    help="打开 Floyd-Steinberg 抖动（照片建议开）")
    dg.add_argument("--no-dither", dest="dither", action="store_false",
                    help="关闭抖动（默认；文字更清晰）")

    sp = p.add_subparsers(dest="cmd")
    sp.add_parser("list", help="列出蓝牙串口")
    sp.add_parser("status", help="查询设备状态")
    sp.add_parser("test", help="打印测试页")
    pp = sp.add_parser("print", help="打印文件",
                       description="打印 PDF / 图片 / 文本。全局选项要写在 print 前面。")
    pp.add_argument("files", nargs="+", metavar="FILE",
                    help="文件路径，支持 * 与 ? 通配符")
    wp = sp.add_parser("watch", help="监视目录自动打印",
                       description="轮询目录，发现新文件就打印，打完移到 printed\\ 子目录。")
    wp.add_argument("folder", metavar="DIR", help="要监视的目录")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.cmd:
        build_parser().print_help()
        return 0
    return {"list": cmd_list, "status": cmd_status, "test": cmd_test,
            "print": cmd_print, "watch": cmd_watch}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

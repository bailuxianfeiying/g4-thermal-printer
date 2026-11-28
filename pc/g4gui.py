# -*- coding: utf-8 -*-
"""咕咕机 G4 电脑打印助手 —— tkinter 图形界面

依赖: pyserial, Pillow, pypdfium2 (仅 PDF 需要)
用法: python g4gui.py          图形界面
      python g4gui.py a.pdf    直接载入文件
"""
import os
import queue
import sys
import threading
import time
import traceback

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

import g4drv

APP_TITLE = "咕咕机 G4 打印助手"

FILETYPES = [
    ("支持的文件", "*.pdf *.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff *.txt *.md *.csv *.log"),
    ("PDF 文档", "*.pdf"),
    ("图片", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff"),
    ("文本", "*.txt *.md *.csv *.log"),
    ("全部文件", "*.*"),
]


class App(tk.Tk):
    def __init__(self, initial=None):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("980x720")
        self.minsize(860, 620)
        try:
            self.iconbitmap(default="")
        except Exception:
            pass

        self.q = queue.Queue()
        self.g4 = None
        self.port = None
        self.pages = []
        self.preview_idx = 0
        self._photo = None
        self.busy = False
        self.src_path = None

        self._build()
        self.after(60, self._drain)
        self.after(120, self._autodetect)
        if initial:
            self.load_file(initial)

    # ------------------------------------------------------------ 界面
    def _build(self):
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("Big.TButton", font=("Microsoft YaHei UI", 11, "bold"), padding=(14, 8))
        style.configure("TLabel", font=("Microsoft YaHei UI", 9))
        style.configure("H.TLabel", font=("Microsoft YaHei UI", 10, "bold"))

        # 顶部：设备
        top = ttk.LabelFrame(self, text="设备")
        top.pack(fill="x", padx=10, pady=(8, 4))

        ttk.Label(top, text="端口").pack(side="left", padx=(10, 4), pady=8)
        self.port_var = tk.StringVar()
        self.port_cb = ttk.Combobox(top, textvariable=self.port_var, width=34, state="readonly")
        self.port_cb.pack(side="left", padx=4, pady=8)
        ttk.Button(top, text="刷新", width=6, command=self._autodetect).pack(side="left", padx=4)
        ttk.Button(top, text="连接", width=6, command=self._connect).pack(side="left", padx=4)

        self.dev_lbl = ttk.Label(top, text="未连接", style="H.TLabel", foreground="#888")
        self.dev_lbl.pack(side="left", padx=14)

        # 中部左：文件 + 预览
        mid = ttk.Frame(self)
        mid.pack(fill="both", expand=True, padx=10, pady=4)

        left = ttk.LabelFrame(mid, text="内容")
        left.pack(side="left", fill="both", expand=True)

        bar = ttk.Frame(left)
        bar.pack(fill="x", padx=8, pady=6)
        ttk.Button(bar, text="选择文件…", command=self._pick).pack(side="left")
        ttk.Button(bar, text="粘贴剪贴板图片", command=self._paste).pack(side="left", padx=6)
        self.file_lbl = ttk.Label(bar, text="（未选择）", foreground="#666")
        self.file_lbl.pack(side="left", padx=8)

        pbar = ttk.Frame(left)
        pbar.pack(fill="x", padx=8)
        ttk.Button(pbar, text="◀", width=3, command=lambda: self._nav(-1)).pack(side="left")
        ttk.Button(pbar, text="▶", width=3, command=lambda: self._nav(1)).pack(side="left", padx=(2, 8))
        self.page_lbl = ttk.Label(pbar, text="第 0 / 0 页")
        self.page_lbl.pack(side="left")
        self.range_var = tk.StringVar()
        ttk.Label(pbar, text="  打印页码").pack(side="left", padx=(16, 4))
        ttk.Entry(pbar, textvariable=self.range_var, width=16).pack(side="left")
        ttk.Label(pbar, text="如 1-3,5 留空=全部", foreground="#888").pack(side="left", padx=6)

        self.canvas = tk.Canvas(left, bg="#f4f4f4", highlightthickness=1,
                                highlightbackground="#ccc")
        self.canvas.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas.bind("<Configure>", lambda e: self._draw_preview())

        # 中部右：参数
        right = ttk.LabelFrame(mid, text="打印设置")
        right.pack(side="left", fill="y", padx=(8, 0))
        right.columnconfigure(1, weight=1)

        self.density = tk.IntVar(value=15)
        self.bold = tk.IntVar(value=1)
        self.dither = tk.BooleanVar(value=False)
        self.gap = tk.DoubleVar(value=4.0)
        self.lead = tk.DoubleVar(value=2.0)
        self.cut_black = tk.IntVar(value=96)
        self.cut_white = tk.IntVar(value=235)

        r = 0
        ttk.Label(right, text="浓度 (1-15)").grid(row=r, column=0, sticky="w", padx=10, pady=(12, 2))
        self.d_lbl = ttk.Label(right, text="15", width=4)
        sc = ttk.Scale(right, from_=1, to=15, variable=self.density, command=self._sliders)
        sc.grid(row=r, column=1, sticky="we", padx=(0, 6))
        self.d_lbl.grid(row=r, column=2, padx=(0, 10))

        r += 1
        ttk.Label(right, text="加粗").grid(row=r, column=0, sticky="w", padx=10, pady=2)
        bf = ttk.Frame(right)
        bf.grid(row=r, column=1, columnspan=2, sticky="w")
        for txt, val in (("关", 0), ("1 级", 1), ("横竖", 2), ("2 级", 3)):
            ttk.Radiobutton(bf, text=txt, value=val, variable=self.bold,
                            command=self._draw_preview).pack(side="left", padx=2)

        r += 1
        ttk.Checkbutton(right, text="抖动（照片用）", variable=self.dither,
                        command=self._draw_preview).grid(row=r, column=0, columnspan=3, sticky="w", padx=10, pady=(10, 2))

        r += 1
        ttk.Label(right, text="页间空白 mm").grid(row=r, column=0, sticky="w", padx=10, pady=2)
        ttk.Spinbox(right, from_=2, to=30, increment=1, textvariable=self.gap,
                    width=6).grid(row=r, column=1, sticky="w")

        r += 1
        ttk.Label(right, text="页首空白 mm").grid(row=r, column=0, sticky="w", padx=10, pady=2)
        ttk.Spinbox(right, from_=0, to=20, increment=1, textvariable=self.lead,
                    width=6).grid(row=r, column=1, sticky="w")

        r += 1
        ttk.Separator(right, orient="horizontal").grid(row=r, column=0, columnspan=3, sticky="we", padx=8, pady=10)

        r += 1
        ttk.Label(right, text="黑阈值").grid(row=r, column=0, sticky="w", padx=10, pady=2)
        ttk.Spinbox(right, from_=20, to=160, increment=4, textvariable=self.cut_black,
                    width=6).grid(row=r, column=1, sticky="w")
        r += 1
        ttk.Label(right, text="白阈值").grid(row=r, column=0, sticky="w", padx=10, pady=2)
        ttk.Spinbox(right, from_=150, to=250, increment=4, textvariable=self.cut_white,
                    width=6).grid(row=r, column=1, sticky="w")
        r += 1
        ttk.Button(right, text="恢复默认", command=self._reset_defaults).grid(
            row=r, column=0, columnspan=3, sticky="we", padx=10, pady=(8, 2))

        r += 1
        ttk.Separator(right, orient="horizontal").grid(row=r, column=0, columnspan=3, sticky="we", padx=8, pady=10)
        r += 1
        self.info_lbl = ttk.Label(right, text="", foreground="#555", wraplength=200, justify="left")
        self.info_lbl.grid(row=r, column=0, columnspan=3, sticky="w", padx=10, pady=(0, 10))

        # 底部：操作 + 日志
        bot = ttk.Frame(self)
        bot.pack(fill="x", padx=10, pady=(2, 8))
        self.print_btn = ttk.Button(bot, text="打  印", style="Big.TButton", command=self._print)
        self.print_btn.pack(side="right")
        self.test_btn = ttk.Button(bot, text="测试页", command=self._test_page)
        self.test_btn.pack(side="right", padx=8)
        self.prog = ttk.Progressbar(bot, mode="determinate")
        self.prog.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.log = scrolledtext.ScrolledText(self, height=7, font=("Consolas", 9),
                                             state="disabled", bg="#fbfbfb")
        self.log.pack(fill="x", padx=10, pady=(0, 8))

    def _reset_defaults(self):
        self.density.set(15); self.bold.set(1); self.dither.set(False)
        self.gap.set(4.0); self.lead.set(2.0)
        self.cut_black.set(96); self.cut_white.set(235)
        self._sliders(); self._draw_preview()

    def _sliders(self, *_):
        self.d_lbl.configure(text=str(int(self.density.get())))

    def say(self, msg):
        self.q.put(("log", msg))

    def _drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "status":
                    self._set_dev(payload)
                elif kind == "prog":
                    self.prog["value"] = payload
                elif kind == "busy":
                    self.busy = payload
                    state = "disabled" if payload else "normal"
                    self.print_btn.configure(state=state)
                    self.test_btn.configure(state=state)
                elif kind == "done":
                    self.prog["value"] = 0
        except queue.Empty:
            pass
        self.after(60, self._drain)

    def _append_log(self, msg):
        self.log.configure(state="normal")
        self.log.insert("end", time.strftime("[%H:%M:%S] ") + msg + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_dev(self, text):
        self.dev_lbl.configure(text=text,
                               foreground="#1a7f37" if "已连接" in text or "%" in text else "#c62828")

    # ------------------------------------------------------------ 设备
    def _autodetect(self):
        ports = g4drv.find_g4_ports()
        self.port_cb["values"] = ["%s  —  %s" % (p, d) for p, d in ports]
        if ports:
            if not self.port_var.get():
                self.port_var.set("%s  —  %s" % ports[0])
            self.say("发现 %d 个蓝牙串口: %s" % (len(ports), ", ".join(p for p, _ in ports)))
        else:
            self.say("未发现蓝牙串口。请先在 Windows 设置里配对 MEMOBIRD G4。")
        self._auto_connect(ports)

    def _auto_connect(self, ports):
        if not ports:
            return

        def work():
            port, info = g4drv.detect_g4(ports)
            if port:
                self.q.put(("log", "自动连接: %s" % port))
                self.port = port
                try:
                    if self.g4:
                        self.g4.close()
                    self.g4 = g4drv.G4(port)
                    self.q.put(("status", self._status_of(info)))
                except Exception as e:
                    self.q.put(("log", "打开 %s 失败: %s" % (port, e)))
            else:
                self.q.put(("log", "没有端口握手成功。请确认打印机已开机、在蓝牙范围内。"))
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _status_of(info):
        bat = info.get(0x04, b"")[:1]
        sn = info.get(0x0F, b"")
        s = "已连接"
        if bat:
            s += "  电量 %d%%" % bat[0]
        if sn:
            try:
                s += "  SN " + sn.decode("ascii")
            except Exception:
                pass
        return s

    def _connect(self):
        sel = self.port_var.get()
        if not sel:
            messagebox.showwarning(APP_TITLE, "请先选择端口")
            return
        port = sel.split()[0]
        self.q.put(("busy", True))
        self.say("正在连接 %s …" % port)

        def work():
            try:
                if self.g4:
                    self.g4.close()
                self.g4 = g4drv.G4(port)
                info = self.g4.handshake()
                if info:
                    self.port = port
                    self.q.put(("status", self._status_of(info)))
                    self.q.put(("log", "握手成功: %s" % self._status_of(info)))
                else:
                    self.q.put(("status", "无响应"))
                    self.q.put(("log", "端口已打开，但没有收到握手回执"))
            except Exception as e:
                self.q.put(("status", "连接失败"))
                self.q.put(("log", "连接失败: %s" % e))
            finally:
                self.q.put(("busy", False))
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ 内容
    def _pick(self):
        p = filedialog.askopenfilename(title="选择要打印的文件", filetypes=FILETYPES)
        if p:
            self.load_file(p)

    def _paste(self):
        try:
            from PIL import ImageGrab
            img = ImageGrab.grabclipboard()
        except Exception as e:
            messagebox.showerror(APP_TITLE, "读取剪贴板失败: %s" % e)
            return
        if img is None:
            messagebox.showinfo(APP_TITLE, "剪贴板里没有图片。可以先用截图工具截一张。")
            return
        if isinstance(img, list):
            img = img[0]
        self.src_path = None
        self.pages = [img.convert("L")]
        self.preview_idx = 0
        self.file_lbl.configure(text="（剪贴板图片 %dx%d）" % img.size)
        self._refresh_pages()

    def load_file(self, path):
        self.src_path = path
        self.file_lbl.configure(text=os.path.basename(path))
        self.say("载入 %s" % path)
        self.current_cfg = None

        def work():
            try:
                t0 = time.time()
                pages = g4drv.render_file(path, g4drv.DOTS)
                self.pages = pages
                self.preview_idx = 0
                self.q.put(("log", "解析完成: %d 页, %.1fs" % (len(pages), time.time() - t0)))
                self.after(0, self._refresh_pages)
            except Exception as e:
                self.q.put(("log", "解析失败: %s" % e))
                self.after(0, lambda: messagebox.showerror(APP_TITLE, "无法读取该文件:\n%s" % e))
        threading.Thread(target=work, daemon=True).start()

    def _refresh_pages(self):
        n = len(self.pages)
        self.page_lbl.configure(text="第 %d / %d 页" % (min(self.preview_idx + 1, n) if n else 0, n))
        self._draw_preview()
        if n:
            img = self.pages[0]
            mm = img.height * g4drv.MM_PER_DOT
            total = sum(p.height for p in self.pages) * g4drv.MM_PER_DOT
            self.info_lbl.configure(text="宽度 %d 点 (48.8mm)\n本页长约 %.0f mm\n全部 %d 页合计约 %.0f mm" % (
                img.width, mm, n, total))
        else:
            self.info_lbl.configure(text="")

    def _nav(self, d):
        if not self.pages:
            return
        self.preview_idx = (self.preview_idx + d) % len(self.pages)
        self._refresh_pages()

    def _draw_preview(self):
        self.canvas.delete("all")
        if not self.pages:
            w = self.canvas.winfo_width() or 400
            h = self.canvas.winfo_height() or 400
            self.canvas.create_text(w // 2, h // 2, text="选择文件 / 粘贴图片后在此预览",
                                    fill="#999", font=("Microsoft YaHei UI", 11))
            return
        img = self.pages[min(self.preview_idx, len(self.pages) - 1)]
        try:
            pv = g4drv.preview_image(img, bold=int(self.bold.get()),
                                     black_cut=int(self.cut_black.get()),
                                     white_cut=int(self.cut_white.get()),
                                     dither=bool(self.dither.get()))
        except Exception:
            pv = img
        cw = max(120, self.canvas.winfo_width() - 16)
        ch = max(120, self.canvas.winfo_height() - 16)
        s = min(cw / pv.width, ch / pv.height, 2.5)
        if abs(s - 1.0) > 0.01:
            from PIL import Image
            pv = pv.resize((max(1, int(pv.width * s)), max(1, int(pv.height * s))), Image.LANCZOS)
        from PIL import ImageTk
        self._photo = ImageTk.PhotoImage(pv)
        self.canvas.create_image(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2,
                                 image=self._photo)

    # ------------------------------------------------------------ 打印
    def _parse_range(self, n):
        s = (self.range_var.get() or "").strip()
        if not s:
            return list(range(n))
        out = []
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
                out += [i - 1 for i in range(a, b + 1) if 1 <= i <= n]
            else:
                try:
                    i = int(part)
                except ValueError:
                    continue
                if 1 <= i <= n:
                    out.append(i - 1)
        return sorted(set(out))

    def _print(self):
        if self.busy:
            return
        if not self.pages:
            messagebox.showinfo(APP_TITLE, "请先选择要打印的内容")
            return
        if not self.g4:
            messagebox.showwarning(APP_TITLE, "还没有连接打印机，请先点「连接」")
            return
        idxs = self._parse_range(len(self.pages))
        if not idxs:
            messagebox.showwarning(APP_TITLE, "页码范围无效")
            return
        pages = [self.pages[i] for i in idxs]
        cfg = dict(density=int(self.density.get()), bold=int(self.bold.get()),
                   black_cut=int(self.cut_black.get()), white_cut=int(self.cut_white.get()),
                   dither=bool(self.dither.get()), gap_mm=float(self.gap.get()),
                   lead_mm=float(self.lead.get()))
        self.q.put(("busy", True))
        self.q.put(("prog", 0))
        self.say("开始打印 %d 页" % len(pages))

        def work():
            ok_all = 0
            try:
                for i, img in enumerate(pages):
                    lead = cfg["lead_mm"] if i == 0 else 0.0
                    gap = cfg["gap_mm"]
                    padded = g4drv.pad_image(img, top_mm=lead, bottom_mm=gap)
                    bmp, w, h = g4drv.to_bmp(padded, g4drv.DOTS, cfg["bold"],
                                             cfg["black_cut"], cfg["white_cut"], cfg["dither"])
                    self.q.put(("log", "第 %d/%d 页: %d 点高 ≈ %.0f mm, %d 字节" % (
                        i + 1, len(pages), h, h * g4drv.MM_PER_DOT, len(bmp))))
                    ok, cost, ack = g4drv.print_bmp(self.g4, bmp, cfg["density"])
                    self.q.put(("prog", (i + 1) * 100.0 / len(pages)))
                    if ok:
                        ok_all += 1
                        self.q.put(("log", "第 %d/%d 页打印完成 (%.2fs)" % (i + 1, len(pages), cost)))
                    else:
                        self.q.put(("log", "第 %d/%d 页超时无回执，停止" % (i + 1, len(pages))))
                        break
            except Exception as e:
                self.q.put(("log", "打印异常: %s" % e))
                self.q.put(("log", traceback.format_exc(limit=2)))
            finally:
                self.q.put(("log", "共完成 %d/%d 页" % (ok_all, len(pages))))
                self.q.put(("busy", False))
                self.q.put(("done", True))
                try:
                    info = self.g4.handshake() if self.g4 else None
                    if info:
                        self.q.put(("status", self._status_of(info)))
                except Exception:
                    pass
        threading.Thread(target=work, daemon=True).start()

    def _test_page(self):
        if self.busy:
            return
        if not self.g4:
            messagebox.showwarning(APP_TITLE, "还没有连接打印机，请先点「连接」")
            return
        from PIL import Image, ImageDraw
        img = Image.new("L", (g4drv.DOTS, 260), 255)
        d = ImageDraw.Draw(img)
        f1 = g4drv._font(40); f2 = g4drv._font(24)
        d.text((14, 12), "咕咕机 G4 打印测试", font=f1, fill=0)
        d.text((14, 74), "电脑蓝牙直连 · GTx 协议", font=f2, fill=0)
        d.text((14, 112), "576 点 / 300dpi / 浓度 %d" % int(self.density.get()), font=f2, fill=0)
        d.text((14, 150), time.strftime("%Y-%m-%d %H:%M:%S"), font=f2, fill=0)
        for i in range(0, g4drv.DOTS, 8):
            d.line([(i, 200), (i, 236)], fill=0)
        img = g4drv.pad_image(img, top_mm=float(self.lead.get()), bottom_mm=float(self.gap.get()))
        bmp, w, h = g4drv.to_bmp(img, g4drv.DOTS, int(self.bold.get()),
                                 int(self.cut_black.get()), int(self.cut_white.get()),
                                 bool(self.dither.get()))
        self.q.put(("busy", True))
        self.say("发送测试页 …")

        def work():
            try:
                ok, cost, ack = g4drv.print_bmp(self.g4, bmp, int(self.density.get()))
                self.q.put(("log", "测试页 %s (%.2fs)" % ("成功" if ok else "超时", cost)))
            except Exception as e:
                self.q.put(("log", "测试页失败: %s" % e))
            finally:
                self.q.put(("busy", False))
        threading.Thread(target=work, daemon=True).start()

    def on_close(self):
        try:
            if self.g4:
                self.g4.close()
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    app = App(sys.argv[1] if len(sys.argv) > 1 else None)
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()

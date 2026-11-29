"""PoE Flip - a small always-on-top helper for flipping currency at Faustus.

It READS ONLY: every few seconds, while Path of Exile is the window in front and the
Currency Exchange is open, it takes a picture of Faustus's panel, reads the pair and
the market ratio, and works out the two orders to post. It never clicks, types or
sends anything to the game. A pop-out scanner ranks pairs from GGG's public hourly
Currency Exchange data.
"""
import ctypes
import hashlib
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
import urllib.request
from ctypes import wintypes
from pathlib import Path
from tkinter import ttk

import flipcore as fc

__version__ = "1.1.0"
APP = "PoE Flip"
IS_WIN = sys.platform == "win32"
BASE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RES = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DATA = BASE / "poe_flip_data"
DATA.mkdir(exist_ok=True)
SETTINGS = DATA / "settings.json"
LOG = DATA / "flips.json"
ERRLOG = DATA / "errors.txt"
API = "https://web.poecdn.com/api/currency-exchange"
UA = {"User-Agent": f"PoEFlip/{__version__} (contact: github.com/Danielb1606)"}

# Dan's Workshop look
BG, CARD, RAISED, LINE = "#16181c", "#1f2227", "#262a30", "#2c3036"
TEXT, MUTED, GREEN, RED = "#e8e6e1", "#8b8f97", "#4cc38a", "#d9776b"
GOLD, GOLD_HI, GOLD_BG = "#c9a24a", "#dcb76a", "#231f15"
F, FS, FB, FBIG = ("Segoe UI", 10), ("Segoe UI", 9), ("Segoe UI Semibold", 10), ("Segoe UI Semibold", 13)

DEFAULTS = {"interval": 3, "lot": 10, "beat": 1, "league": "", "topmost": True, "geom": "", "min_volume": 50}


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def save_json(p: Path, data) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), "utf-8")
    os.replace(tmp, p)


def log_error(where: str) -> None:
    try:
        with open(ERRLOG, "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {where}\n{traceback.format_exc()}\n")
        if ERRLOG.stat().st_size > 200_000:
            ERRLOG.write_text(ERRLOG.read_text("utf-8")[-100_000:], "utf-8")
    except OSError:
        pass


# ----------------------------------------------------------------------------- Windows bits

if IS_WIN:
    _u32 = ctypes.windll.user32


def poe_client_rect():
    """Screen rectangle of Path of Exile's game area, only if it's the window in front."""
    if not IS_WIN:
        return None
    hwnd = _u32.GetForegroundWindow()
    if not hwnd:
        return None
    buf = ctypes.create_unicode_buffer(256)
    _u32.GetWindowTextW(hwnd, buf, 256)
    if not buf.value.startswith("Path of Exile"):
        return None
    rc = wintypes.RECT()
    _u32.GetClientRect(hwnd, ctypes.byref(rc))
    pt = wintypes.POINT(0, 0)
    _u32.ClientToScreen(hwnd, ctypes.byref(pt))
    if rc.right < 200 or rc.bottom < 200:
        return None
    return pt.x, pt.y, pt.x + rc.right, pt.y + rc.bottom


def set_window_icon(root, ico: Path) -> None:
    """Exact-size icons for the title bar and taskbar (same picture as the Workshop tile)."""
    if not IS_WIN or not ico.is_file():
        return
    try:
        root.update_idletasks()
        hwnd = int(root.wm_frame(), 16)
        try:
            dpi = _u32.GetDpiForWindow(hwnd) or 96
            big, small = _u32.GetSystemMetricsForDpi(11, dpi), _u32.GetSystemMetricsForDpi(49, dpi)
        except AttributeError:
            big, small = _u32.GetSystemMetrics(11), _u32.GetSystemMetrics(49)
        _u32.LoadImageW.restype = wintypes.HANDLE
        _u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        _u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        hb = _u32.LoadImageW(None, str(ico), 1, big, big, 0x10)
        hs = _u32.LoadImageW(None, str(ico), 1, small, small, 0x10)
        if hb:
            _u32.SendMessageW(hwnd, 0x80, 1, hb)
        if hs:
            _u32.SendMessageW(hwnd, 0x80, 0, hs)
        root._icons = (hb, hs)
    except Exception:
        log_error("icon")


# ----------------------------------------------------------------------------- the reader

class Reader(threading.Thread):
    """Reads Faustus's panel every few seconds. Read-only: screenshots + text recognition."""

    def __init__(self, out: queue.Queue, interval: float):
        super().__init__(daemon=True)
        self.out, self.interval = out, interval
        self.engine = None
        self.panel = None           # panel rectangle relative to the game window
        self.last_hash = None
        self.last_locate = 0.0
        self.paused = False
        self.last_reading = None

    def say(self, kind, value=None):
        self.out.put((kind, value))

    def ocr(self, img):
        import numpy as np
        res, _ = self.engine(np.array(img))
        return fc.boxes_from_ocr(res)

    def run(self):
        try:
            from rapidocr_onnxruntime import RapidOCR
            self.engine = RapidOCR()
        except Exception:
            log_error("ocr start")
            self.say("status", ("bad", "Text reading couldn't start - see poe_flip_data\\errors.txt"))
            return
        from PIL import ImageGrab
        while True:
            t0 = time.time()
            try:
                self.tick(ImageGrab)
            except Exception:
                log_error("read")
                self.say("status", ("bad", "Something went wrong reading the screen - trying again"))
            time.sleep(max(0.5, self.interval - (time.time() - t0)))

    def tick(self, grab):
        if self.paused:
            self.say("status", ("muted", "Reading paused"))
            return
        win = poe_client_rect()
        if not win:
            self.say("status", ("muted", "Waiting for Path of Exile to be in front"))
            return
        wx, wy, wr, wb = win
        if self.panel:
            x0, y0, x1, y1 = self.panel
            box = (max(wx, wx + x0), max(wy, wy + y0), min(wr, wx + x1), min(wb, wy + y1))
            img = grab.grab(bbox=box, all_screens=True)
            h = hashlib.md5(img.convert("L").resize((96, 24)).tobytes()).digest()
            if h == self.last_hash:                     # nothing changed: no text reading needed
                if self.last_reading and time.time() - self.last_reading.at > 30:
                    self.last_reading = fc.Reading(**{**self.last_reading.__dict__, "at": time.time()})
                    self.say("reading", self.last_reading)  # still on screen, so still current
                return
            boxes = self.ocr(img)
            r = fc.parse_panel(boxes)
            if r:
                self.last_hash, self.last_reading = h, r
                self.say("reading", r)
                self.say("status", ("good", "Reading Faustus"))
                return
            if fc.find_anchor(boxes):
                self.last_hash = h
                self.say("status", ("muted", "Pick a pair in Faustus (or there are no orders for it)"))
                return
            self.panel, self.last_hash, self.last_reading = None, None, None   # closed or moved: look again
        if time.time() - self.last_locate < 6:
            self.say("status", ("muted", "Open Faustus's Currency Exchange"))
            return
        self.last_locate = time.time()
        img = grab.grab(bbox=win, all_screens=True)
        boxes = self.ocr(img)
        a = fc.find_anchor(boxes)
        if not a:
            self.say("status", ("muted", "Open Faustus's Currency Exchange"))
            return
        self.panel = fc.panel_rect(a)
        r = fc.parse_panel(boxes)
        if r:
            self.say("reading", r)
            self.say("status", ("good", "Reading Faustus"))


# ----------------------------------------------------------------------------- small widgets

class Btn(tk.Label):
    def __init__(self, parent, text, cmd, kind="plain", **kw):
        colours = {"plain": (RAISED, TEXT, "#30353c"), "gold": (GOLD, "#1a1408", GOLD_HI),
                   "ghost": (CARD, GOLD, RAISED)}[kind]
        super().__init__(parent, text=text, bg=colours[0], fg=colours[1], font=FB, padx=10, pady=4,
                         cursor="hand2", **kw)
        self._c, self.cmd = colours, cmd
        self.bind("<Button-1>", lambda e: self.cmd())
        self.bind("<Enter>", lambda e: self.configure(bg=self._c[2]))
        self.bind("<Leave>", lambda e: self.configure(bg=self._c[0]))


class Stepper(tk.Frame):
    def __init__(self, parent, label, value, lo, on_change):
        super().__init__(parent, bg=CARD)
        self.v, self.lo, self.on_change = int(value), lo, on_change
        tk.Label(self, text=label, bg=CARD, fg=MUTED, font=FS).pack(side="left", padx=(0, 6))
        Btn(self, "−", lambda: self.step(-1)).pack(side="left")
        self.lab = tk.Label(self, text=str(self.v), width=5, bg=BG, fg=TEXT, font=FB)
        self.lab.pack(side="left", padx=2)
        Btn(self, "+", lambda: self.step(1)).pack(side="left")
        for w in (self.lab,):
            w.bind("<MouseWheel>", lambda e: self.step(1 if e.delta > 0 else -1))

    def step(self, d):
        big = 10 if self.v >= 100 else (5 if self.v >= 20 else 1)
        self.set(max(self.lo, self.v + d * big))

    def set(self, v):
        self.v = int(v)
        self.lab.configure(text=str(self.v))
        self.on_change()


# ----------------------------------------------------------------------------- the window

class FlipApp:
    MODES = (("sell", "Sell"), ("buy", "Buy"), ("flip", "Flip"))

    def __init__(self):
        self.cfg = {**DEFAULTS, "mode": "sell", "qty": 10, **load_json(SETTINGS, {})}
        self.flips = load_json(LOG, [])
        self.book = fc.Book()
        self.item, self.base = "Exalted Orb", fc.CHAOS
        self.have_pair = False
        self.last_pair = None
        self.last_qty_seen = None
        self.last_gold = 0
        self.cur = None
        self.q = queue.Queue()
        self.scanner = None

        self.root = tk.Tk()
        self.root.title(APP)
        self.root.configure(bg=BG)
        self.root.minsize(380, 360)
        if self.cfg.get("geom"):
            try:
                self.root.geometry(self.cfg["geom"])
            except tk.TclError:
                pass
        self.root.attributes("-topmost", bool(self.cfg["topmost"]))
        set_window_icon(self.root, RES / "flip.ico")
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.build()

        self.reader = Reader(self.q, float(self.cfg["interval"]))
        self.reader.start()
        self.root.after(200, self.poll)
        self.refresh()

    # ---- layout
    def build(self):
        r = self.root
        top = tk.Frame(r, bg=BG)
        top.pack(fill="x", padx=12, pady=(10, 4))
        self.dot = tk.Label(top, text="●", bg=BG, fg=MUTED, font=F)
        self.dot.pack(side="left")
        self.status = tk.Label(top, text="Starting…", bg=BG, fg=MUTED, font=FS, anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.pin = Btn(top, "", self.toggle_top, "ghost")
        self.pin.pack(side="right")
        self.pause_btn = Btn(top, "Pause", self.toggle_pause, "ghost")
        self.pause_btn.pack(side="right", padx=(0, 4))

        modes = tk.Frame(r, bg=BG)
        modes.pack(fill="x", padx=12, pady=(2, 4))
        self.mode_btns = {}
        for key, label in self.MODES:
            b = tk.Label(modes, text=label, font=FB, padx=16, pady=5, cursor="hand2")
            b.pack(side="left", padx=(0, 2))
            b.bind("<Button-1>", lambda e, k=key: self.set_mode(k))
            self.mode_btns[key] = b

        card = tk.Frame(r, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        card.pack(fill="both", expand=True, padx=12, pady=4)
        self.card = card

        pick = tk.Frame(card, bg=CARD)
        pick.pack(fill="x", padx=12, pady=(10, 4))
        self.verb = tk.Label(pick, text="Selling", bg=CARD, fg=MUTED, font=FS, width=7, anchor="w")
        self.verb.pack(side="left")
        names = sorted(fc.KNOWN)
        style = ttk.Style(r)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=RAISED, background=RAISED, foreground=TEXT, arrowcolor=GOLD,
                        bordercolor=LINE, lightcolor=RAISED, darkcolor=RAISED)
        style.map("TCombobox", fieldbackground=[("readonly", RAISED)], foreground=[("readonly", TEXT)],
                  selectbackground=[("readonly", RAISED)], selectforeground=[("readonly", TEXT)])
        r.option_add("*TCombobox*Listbox.background", CARD)
        r.option_add("*TCombobox*Listbox.foreground", TEXT)
        r.option_add("*TCombobox*Listbox.selectBackground", GOLD_BG)
        self.item_cb = ttk.Combobox(pick, values=names, state="readonly", width=17)
        self.item_cb.pack(side="left")
        self.prep = tk.Label(pick, text="for", bg=CARD, fg=MUTED, font=FS)
        self.prep.pack(side="left", padx=6)
        self.base_cb = ttk.Combobox(pick, values=names, state="readonly", width=13)
        self.base_cb.pack(side="left")
        Btn(pick, "⇄", self.swap_pair, "ghost").pack(side="left", padx=(6, 0))
        self.item_cb.bind("<<ComboboxSelected>>", lambda e: self.picked())
        self.base_cb.bind("<<ComboboxSelected>>", lambda e: self.picked())

        ctl = tk.Frame(card, bg=CARD)
        ctl.pack(fill="x", padx=12, pady=(4, 6))
        self.qty = Stepper(ctl, "Amount", self.cfg["qty"], 1, self.changed)
        self.lot = Stepper(ctl, "Per flip", self.cfg["lot"], 1, self.changed)
        self.beat = Stepper(ctl, "Beat by", self.cfg["beat"], 1, self.changed)

        self.market = tk.Label(card, text="", bg=CARD, fg=TEXT, font=F, anchor="w", justify="left")
        self.market.pack(fill="x", padx=12, pady=(2, 6))

        ans = tk.Frame(card, bg=GOLD_BG, highlightbackground="#4a3d1e", highlightthickness=1)
        ans.pack(fill="x", padx=12, pady=3)
        self.ans_title = tk.Label(ans, text="", bg=GOLD_BG, fg=MUTED, font=FS, anchor="w")
        self.ans_title.pack(fill="x", padx=10, pady=(7, 0))
        self.ans = tk.Label(ans, text="", bg=GOLD_BG, fg=TEXT, font=FBIG, anchor="w", justify="left")
        self.ans.pack(fill="x", padx=10)
        self.ans_sub = tk.Label(ans, text="", bg=GOLD_BG, fg=GOLD_HI, font=FB, anchor="w", justify="left")
        self.ans_sub.pack(fill="x", padx=10, pady=(0, 8))
        self.ans2 = tk.Label(card, text="", bg=CARD, fg=TEXT, font=FB, anchor="w", justify="left")

        self.note = tk.Label(card, text="", bg=CARD, fg=MUTED, font=FS, anchor="w", justify="left")
        self.note.pack(fill="x", padx=12, pady=(6, 4))
        self.fix = Btn(card, "", lambda: None, "ghost")

        bot = tk.Frame(r, bg=BG)
        bot.pack(fill="x", padx=12, pady=(4, 10))
        Btn(bot, "Scanner", self.open_scanner, "gold").pack(side="left")
        self.log_btn = Btn(bot, "Log this flip", self.log_flip)
        self.total = tk.Label(bot, text="", bg=BG, fg=MUTED, font=FS)
        self.total.pack(side="right")
        self.root.bind("<Configure>", lambda e: self._wrap())
        self.set_mode(self.cfg.get("mode", "sell"), save=False)

    def _wrap(self):
        w = max(220, self.root.winfo_width() - 84)
        for l in (self.market, self.ans, self.ans_sub, self.ans2, self.note):
            l.configure(wraplength=w)

    # ---- choices
    def set_mode(self, mode, save=True):
        self.cfg["mode"] = mode
        for k, b in self.mode_btns.items():
            on = k == mode
            b.configure(bg=GOLD if on else RAISED, fg="#1a1408" if on else TEXT)
        self.verb.configure(text={"sell": "Selling", "buy": "Buying", "flip": "Flipping"}[mode])
        self.prep.configure(text={"sell": "for", "buy": "with", "flip": "in"}[mode])
        for w in (self.qty, self.lot, self.beat):
            w.pack_forget()
        if mode == "flip":
            self.lot.pack(side="left")
            self.beat.pack(side="left", padx=(12, 0))
            self.log_btn.pack(side="left", padx=6)
        else:
            self.qty.pack(side="left")
            self.log_btn.pack_forget()
        if save:
            self.save()
        self.refresh()

    def picked(self):
        i, b = self.item_cb.get(), self.base_cb.get()
        if i and b and i != b:
            self.item, self.base, self.have_pair = i, b, True
        self.refresh()

    def swap_pair(self):
        self.item, self.base = self.base, self.item
        self.have_pair = True
        self.refresh()

    # ---- events
    def poll(self):
        try:
            while True:
                kind, v = self.q.get_nowait()
                if kind == "status":
                    tone, text = v
                    self.dot.configure(fg={"good": GREEN, "bad": RED}.get(tone, MUTED))
                    self.status.configure(text=text)
                elif kind == "reading":
                    self.got(v)
                elif kind == "scan" and self.scanner:
                    self.scanner.show(*v)
        except queue.Empty:
            pass
        self.root.after(250, self.poll)

    def got(self, v):
        self.book.add(v)
        if v.gold:
            self.last_gold = v.gold
        pair = frozenset((v.want, v.have))
        if pair != self.last_pair:              # a new pair in Faustus: follow it
            self.last_pair = pair
            if {self.item, self.base} != set(pair):
                self.item, self.base = fc.base_of(v.want, v.have, v.price)
            self.have_pair = True
        # an amount typed in Faustus for the currency you're trading becomes the amount here
        typed = v.have_qty if v.have == self.item else (v.want_qty if v.want == self.item else 0)
        if typed and typed != self.last_qty_seen:
            self.last_qty_seen = typed
            if self.cfg["mode"] != "flip":
                self.qty.v = typed
                self.qty.lab.configure(text=str(typed))
                self.cfg["qty"] = typed
        self.refresh()

    def changed(self):
        self.cfg["qty"], self.cfg["lot"], self.cfg["beat"] = self.qty.v, self.lot.v, self.beat.v
        self.save()
        self.refresh()

    def toggle_top(self):
        self.cfg["topmost"] = not self.cfg["topmost"]
        self.root.attributes("-topmost", self.cfg["topmost"])
        self.save()
        self.refresh()

    def toggle_pause(self):
        self.reader.paused = not self.reader.paused
        self.pause_btn.configure(text="Resume" if self.reader.paused else "Pause")

    def save(self):
        try:
            save_json(SETTINGS, self.cfg)
        except OSError:
            log_error("save settings")

    def quit(self):
        self.cfg["geom"] = self.root.geometry()
        self.save()
        self.root.destroy()

    # ---- the answer
    def show_fix(self, text, cmd):
        self.fix.configure(text=text)
        self.fix.cmd = cmd
        self.fix.pack(anchor="w", padx=12, pady=(0, 10))

    def answer(self, title, big, sub="", note="", tone=TEXT):
        self.ans_title.configure(text=title)
        self.ans.configure(text=big, fg=tone)
        self.ans_sub.configure(text=sub)
        self.note.configure(text=note)

    def refresh(self):
        self.pin.configure(text="On top ✓" if self.cfg["topmost"] else "On top")
        self.fix.pack_forget()
        self.ans2.pack_forget()
        self.cur = None
        self.item_cb.set(self.item)
        self.base_cb.set(self.base)
        mode = self.cfg["mode"]
        item, base = self.item, self.base
        I, B = fc.short(item), fc.short(base)
        ask, bid, ra, rb = self.book.sides(item, base)

        # what's been read so far, with the one thing to do next
        sellers = (f"✓  Cheapest seller:  {self.fmt(ask)} {B} per {I}   {self.age(ra)}" if ask else
                   f"✗  Cheapest seller:  not read yet - in Faustus pick  I want {I} / I have {B}")
        buyers = (f"✓  Best buyer:  {self.fmt(bid)} {B} per {I}   {self.age(rb)}" if bid else
                  f"✗  Best buyer:  not read yet - click the ⇄ arrows in Faustus once")
        self.market.configure(text=f"{sellers}\n{buyers}")
        self.update_total()

        if not self.have_pair and not (ask or bid):
            self.answer("How to use it",
                        "Open Faustus and pick the pair.",
                        "",
                        f"1. In Faustus, choose the two currencies (for example I want Chaos, I have {I}).\n"
                        f"2. Click the ⇄ arrows in Faustus once, so both sides get read.\n"
                        f"3. Pick Sell or Buy here and set the amount. The order to type in appears here.")
            return
        if ask and bid and bid >= ask:
            self.answer("Prices just crossed", "Read again in a moment.", "",
                        "Buyers are paying as much as sellers ask - this usually clears within seconds.")
            return
        if mode == "sell":
            self.sell_view(item, base, I, B, ask, bid)
        elif mode == "buy":
            self.buy_view(item, base, I, B, ask, bid)
        else:
            self.flip_view(item, base, I, B, ask, bid)

    def sell_view(self, item, base, I, B, ask, bid):
        q = self.qty.v
        a = fc.sell_advice(q, bid, ask, self.beat.v)
        if not a:
            self.answer("Recommended order", "Need the sellers' price first.", "",
                        f"In Faustus pick  I want {I} / I have {B}  - that shows the cheapest seller.")
            return
        if bid and not a.better:
            self.answer("Sell instantly", f"About {self.fmt(a.instant)} {B} for {q} {I}",
                        f"In Faustus: I want {B} / I have {q} {I}, at the market ratio",
                        f"At {q} the gap between buyers and sellers is smaller than one {B}, so a waiting "
                        f"order can't beat selling straight away.")
            best = fc.min_qty_for_better("sell", bid, ask, self.beat.v)
            if best:
                self.show_fix(f"Sell {best} or more to make an order worth it - use {best}", lambda: self.qty.set(best))
            return
        sub = f"Ratio {fc.faustus_ratio(a.order_base, q)}   ·   {self.fmt(a.ratio)} {B} each"
        note = (f"That's {self.beat.v} {B} under the cheapest seller, so yours sells first. "
                + (f"Selling instantly would get about {self.fmt(a.instant)} {B} - this gets "
                   f"{self.fmt(a.extra)} more." if bid else "Read the buyers' side too to compare with selling instantly."))
        if self.last_gold:
            note += f"  Gold: about {self.last_gold:,}."
        self.answer("Type this into Faustus", f"I want  {a.order_base} {base}\nI have  {q} {item}", sub, note)

    def buy_view(self, item, base, I, B, ask, bid):
        q = self.qty.v
        a = fc.buy_advice(q, bid, ask, self.beat.v)
        if not a:
            self.answer("Recommended order", "Need the buyers' price first.", "",
                        f"In Faustus pick  I want {B} / I have {I}  - that shows the best buyer.")
            return
        if ask and not a.better:
            self.answer("Buy instantly", f"About {self.fmt(a.instant)} {B} for {q} {I}",
                        f"In Faustus: I want {q} {I} / I have {B}, at the market ratio",
                        f"At {q} the gap is smaller than one {B}, so a waiting order can't beat buying straight away.")
            best = fc.min_qty_for_better("buy", bid, ask, self.beat.v)
            if best:
                self.show_fix(f"Buy {best} or more to make an order worth it - use {best}", lambda: self.qty.set(best))
            return
        sub = f"Ratio {fc.faustus_ratio(q, a.order_base)}   ·   {self.fmt(a.ratio)} {B} each"
        note = (f"That's {self.beat.v} {B} more than the best buyer offers, so sellers fill yours first. "
                + (f"Buying instantly would cost about {self.fmt(a.instant)} {B} - this saves "
                   f"{self.fmt(a.extra)}." if ask else "Read the sellers' side too to compare with buying instantly."))
        self.answer("Type this into Faustus", f"I want  {q} {item}\nI have  {a.order_base} {base}", sub, note)

    def flip_view(self, item, base, I, B, ask, bid):
        if not (ask and bid):
            self.answer("Flip", "Needs both sides.", "", "Click the ⇄ arrows in Faustus once so both prices get read.")
            return
        n, k = self.lot.v, self.beat.v
        p = fc.plan(n, bid, ask, k)
        gold = f"   ·   gold ≈ {self.last_gold * 2:,} a flip" if self.last_gold else ""
        if p.profit <= 0:
            best = fc.smallest_lot(bid, ask, k)
            self.answer("Flip", f"No profit at {n} per flip", "",
                        f"Whole numbers eat the gap at this size.{gold}" if best else
                        f"The gap is too thin to flip right now. Try another pair.", RED)
            if best:
                self.show_fix(f"Use {best} per flip", lambda: self.lot.set(best))
            return
        self.answer("1  Buy order", f"I want  {n} {item}\nI have  {p.buy} {base}",
                    f"Then when it fills:  I want {p.sell} {base}  /  I have {n} {item}",
                    f"Profit +{p.profit} {B} a flip ({p.profit / p.buy * 100:.1f}%){gold}")
        self.cur = {"item": item, "base": base, "n": n, "buy": p.buy, "sell": p.sell, "profit": p.profit}

    @staticmethod
    def fmt(x):
        if x is None:
            return "–"
        if x >= 100:
            return f"{x:,.0f}"
        return f"{x:,.2f}".rstrip("0").rstrip(".") if x >= 1 else f"{x:.4f}".rstrip("0")

    @staticmethod
    def age(r):
        if not r:
            return ""
        s = time.time() - r.at
        return "· just now" if s < 60 else f"· {int(s // 60)} min ago"

    # ---- flip log
    def log_flip(self):
        if not self.cur:
            self.note.configure(text="Nothing to log yet - this needs a profitable flip on screen.")
            return
        self.flips.append({**self.cur, "t": time.time()})
        try:
            save_json(LOG, self.flips)
        except OSError:
            log_error("save log")
        self.update_total()

    def update_total(self):
        if not self.flips or self.cfg["mode"] != "flip":
            self.total.configure(text="")
            return
        tot = {}
        for f in self.flips:
            tot[f["base"]] = tot.get(f["base"], 0) + f["profit"]
        self.total.configure(text=f"{len(self.flips)} flips: " + ", ".join(f"+{v} {fc.short(b)}" for b, v in tot.items()))

    # ---- scanner
    def open_scanner(self):
        if self.scanner and self.scanner.win.winfo_exists():
            self.scanner.win.lift()
            return
        self.scanner = Scanner(self)


class Scanner:
    """Pop-out: last hour's real trades in your league, widest price range first."""

    def __init__(self, app: FlipApp):
        self.app = app
        self.data, self.hour = None, 0
        w = self.win = tk.Toplevel(app.root)
        w.title(f"{APP} - Scanner")
        w.configure(bg=BG)
        w.geometry("620x520")
        w.attributes("-topmost", bool(app.cfg["topmost"]))
        set_window_icon(w, RES / "flip.ico")
        top = tk.Frame(w, bg=BG)
        top.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(top, text="League", bg=BG, fg=MUTED, font=FS).pack(side="left")
        self.league = ttk.Combobox(top, state="readonly", width=26)
        self.league.pack(side="left", padx=6)
        self.league.bind("<<ComboboxSelected>>", lambda e: self.fill())
        Btn(top, "Refresh", self.load, "ghost").pack(side="right")
        self.note = tk.Label(w, text="Loading the last hour of trades…", bg=BG, fg=MUTED, font=FS, anchor="w",
                             justify="left", wraplength=590)
        self.note.pack(fill="x", padx=12)

        st = ttk.Style(w)
        st.theme_use("clam")
        st.configure("F.Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT, rowheight=26,
                     bordercolor=LINE, font=F)
        st.configure("F.Treeview.Heading", background=RAISED, foreground=MUTED, relief="flat", font=FS)
        st.map("F.Treeview", background=[("selected", GOLD_BG)], foreground=[("selected", GOLD_HI)])
        st.configure("TCombobox", fieldbackground=RAISED, background=RAISED, foreground=TEXT, arrowcolor=GOLD,
                     bordercolor=LINE, lightcolor=RAISED, darkcolor=RAISED)
        st.map("TCombobox", fieldbackground=[("readonly", RAISED)], foreground=[("readonly", TEXT)],
               selectbackground=[("readonly", RAISED)], selectforeground=[("readonly", TEXT)])
        w.option_add("*TCombobox*Listbox.background", CARD)
        w.option_add("*TCombobox*Listbox.foreground", TEXT)
        w.option_add("*TCombobox*Listbox.selectBackground", GOLD_BG)
        cols = ("pair", "price", "range", "volume")
        self.tv = ttk.Treeview(w, columns=cols, show="headings", style="F.Treeview")
        for c, t, wd, anc in (("pair", "Pair", 230, "w"), ("price", "Price", 120, "e"),
                              ("range", "Hourly range", 110, "e"), ("volume", "Traded / hour", 120, "e")):
            self.tv.heading(c, text=t, anchor=anc)
            self.tv.column(c, width=wd, anchor=anc, stretch=c == "pair")
        self.tv.pack(fill="both", expand=True, padx=12, pady=8)
        self.tv.bind("<Double-1>", self.pick)
        tk.Label(w, text="A wide range with good volume usually means a wide gap between buyers and sellers. "
                         "Double-click a pair, then open it in Faustus to read the live prices.",
                 bg=BG, fg=MUTED, font=FS, anchor="w", justify="left", wraplength=590).pack(fill="x", padx=12, pady=(0, 10))
        self.markets = []
        self.load()

    def load(self):
        self.note.configure(text="Loading the last hour of trades…")

        def work():
            try:
                data, hour = fetch_hour()
                self.app.q.put(("scan", (data, hour, "")))
            except Exception as e:
                log_error("scanner")
                self.app.q.put(("scan", (None, 0, str(e))))
        threading.Thread(target=work, daemon=True).start()

    def show(self, data, hour, err):
        if not self.win.winfo_exists():
            return
        if err or not data:
            self.note.configure(text=f"Couldn't load prices from GGG: {err or 'no data'}. Try Refresh in a minute.")
            return
        self.data, self.hour = data, hour
        leagues = fc.leagues_in(data)
        self.league["values"] = leagues
        self.league.set(fc.pick_league(leagues, self.app.cfg.get("league", "")))
        self.fill()

    def fill(self):
        lg = self.league.get()
        if lg and lg != self.app.cfg.get("league"):
            self.app.cfg["league"] = lg
            self.app.save()
        self.markets = fc.scan(self.data or {}, lg, float(self.app.cfg.get("min_volume", 50)))
        self.tv.delete(*self.tv.get_children())
        for i, m in enumerate(self.markets[:60]):
            self.tv.insert("", "end", iid=str(i), values=(
                f"{m.item} / {fc.short(m.base)}", f"{FlipApp.fmt(m.mid)} {fc.short(m.base)}",
                f"{m.range_pct:.1f}%", f"{m.volume_base:,.0f} {fc.short(m.base)}"))
        when = time.strftime("%I%p", time.localtime(self.hour)).lstrip("0").lower()
        self.note.configure(text=f"{len(self.markets)} pairs traded in {lg} during the hour from {when}. "
                                 f"GGG publishes this hourly, so it's for choosing pairs, not live prices.")

    def pick(self, _e=None):
        sel = self.tv.selection()
        if not sel:
            return
        m = self.markets[int(sel[0])]
        self.app.item, self.app.base, self.app.have_pair = m.item, m.base, True
        self.app.refresh()
        self.app.root.lift()


def fetch_hour():
    """Newest complete hour of GGG's Currency Exchange digest (cached in poe_flip_data)."""
    for back in (1, 2, 3):
        hid = fc.hour_id(back=back)
        cache = DATA / f"market_{hid}.json"
        if cache.is_file():
            return load_json(cache, {}), hid
        req = urllib.request.Request(f"{API}/{hid}", headers=UA)
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        if data.get("markets"):
            for old in DATA.glob("market_*.json"):
                old.unlink(missing_ok=True)
            save_json(cache, data)
            return data, hid
    raise RuntimeError("GGG hasn't published recent hours yet")


def selftest(png: str, out: str) -> None:
    """Used by the build: proves the packaged app can read a Faustus screenshot."""
    try:
        import numpy as np
        from PIL import Image
        from rapidocr_onnxruntime import RapidOCR
        res, _ = RapidOCR()(np.array(Image.open(png).convert("RGB")))
        r = fc.parse_panel(fc.boxes_from_ocr(res))
        result = {"ok": bool(r), "reading": r.__dict__ if r else None}
    except Exception:
        result = {"ok": False, "error": traceback.format_exc()}
    Path(out).write_text(json.dumps(result), "utf-8")


def main():
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        selftest(sys.argv[i + 1], sys.argv[i + 2])
        return
    if IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DansWorkshop.PoEFlip")
        except Exception:
            pass
    try:
        FlipApp().root.mainloop()
    except Exception:
        log_error("main")
        raise


if __name__ == "__main__":
    main()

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

__version__ = "1.0.0"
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
    def __init__(self):
        self.cfg = {**DEFAULTS, **load_json(SETTINGS, {})}
        self.flips = load_json(LOG, [])
        self.book = fc.Book()
        self.focus = None           # (item, base)
        self.last_gold = 0
        self.q = queue.Queue()
        self.scanner = None

        self.root = tk.Tk()
        self.root.title(APP)
        self.root.configure(bg=BG)
        self.root.minsize(360, 300)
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

        card = tk.Frame(r, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        card.pack(fill="both", expand=True, padx=12, pady=4)
        self.pair = tk.Label(card, text="", bg=CARD, fg=GOLD, font=FBIG, anchor="w")
        self.pair.pack(fill="x", padx=12, pady=(10, 2))
        self.sides = tk.Label(card, text="", bg=CARD, fg=TEXT, font=F, anchor="w", justify="left")
        self.sides.pack(fill="x", padx=12)

        ctl = tk.Frame(card, bg=CARD)
        ctl.pack(fill="x", padx=12, pady=8)
        self.lot = Stepper(ctl, "Per flip", self.cfg["lot"], 1, self.changed)
        self.lot.pack(side="left")
        self.beat = Stepper(ctl, "Beat by", self.cfg["beat"], 1, self.changed)
        self.beat.pack(side="left", padx=(12, 0))

        self.o1 = self.order_box(card, "1  Buy order")
        self.o2 = self.order_box(card, "2  When it fills, sell order")
        self.result = tk.Label(card, text="", bg=CARD, fg=TEXT, font=FB, anchor="w", justify="left")
        self.result.pack(fill="x", padx=12, pady=(6, 2))
        self.hint = tk.Label(card, text="", bg=CARD, fg=MUTED, font=FS, anchor="w", justify="left")
        self.hint.pack(fill="x", padx=12, pady=(0, 10))
        self.use_lot = Btn(card, "", lambda: None, "ghost")

        bot = tk.Frame(r, bg=BG)
        bot.pack(fill="x", padx=12, pady=(4, 10))
        Btn(bot, "Scanner", self.open_scanner, "gold").pack(side="left")
        Btn(bot, "Log this flip", self.log_flip).pack(side="left", padx=6)
        self.total = tk.Label(bot, text="", bg=BG, fg=MUTED, font=FS)
        self.total.pack(side="right")
        self.root.bind("<Configure>", lambda e: self._wrap())

    def order_box(self, parent, title):
        f = tk.Frame(parent, bg=GOLD_BG, highlightbackground="#4a3d1e", highlightthickness=1)
        f.pack(fill="x", padx=12, pady=3)
        tk.Label(f, text=title, bg=GOLD_BG, fg=MUTED, font=FS, anchor="w").pack(fill="x", padx=10, pady=(6, 0))
        lab = tk.Label(f, text="", bg=GOLD_BG, fg=TEXT, font=FB, anchor="w", justify="left")
        lab.pack(fill="x", padx=10, pady=(0, 7))
        return lab

    def _wrap(self):
        w = max(200, self.root.winfo_width() - 50)
        for l in (self.sides, self.result, self.hint, self.o1, self.o2):
            l.configure(wraplength=w)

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
                    self.book.add(v)
                    if v.gold:
                        self.last_gold = v.gold
                    item, base = fc.base_of(v.want, v.have, v.price)
                    self.focus = (item, base)
                    self.refresh()
                elif kind == "scan":
                    if self.scanner:
                        self.scanner.show(*v)
        except queue.Empty:
            pass
        self.root.after(250, self.poll)

    def changed(self):
        self.cfg["lot"], self.cfg["beat"] = self.lot.v, self.beat.v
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

    # ---- the numbers
    def refresh(self):
        self.pin.configure(text="On top ✓" if self.cfg["topmost"] else "On top")
        self.use_lot.pack_forget()
        self.cur = None
        if not self.focus:
            self.pair.configure(text="No pair yet")
            self.sides.configure(text="Open the Currency Exchange at Faustus and pick a pair. "
                                      "Then swap the two currencies once so both sides get read.")
            for l in (self.o1, self.o2, self.result, self.hint):
                l.configure(text="")
            self.o1.configure(text="–")
            self.o2.configure(text="–")
            self.update_total()
            return
        item, base = self.focus
        I, B = fc.short(item), fc.short(base)
        self.pair.configure(text=f"{item}  ·  priced in {base}")
        ask, bid, ra, rb = self.book.sides(item, base)
        lines = [f"Sellers want:  {self.fmt(ask)} {B} each   {self.age(ra)}" if ask else
                 f"Sellers want:  not read yet - in Faustus pick  I want {I}, I have {B}",
                 f"Buyers pay:    {self.fmt(bid)} {B} each   {self.age(rb)}" if bid else
                 f"Buyers pay:    not read yet - swap to  I want {B}, I have {I}"]
        self.sides.configure(text="\n".join(lines))
        if not (ask and bid):
            self.o1.configure(text="Waiting for both sides…")
            self.o2.configure(text="Swap the two currencies in Faustus once and this fills in.")
            self.result.configure(text="", fg=TEXT)
            self.hint.configure(text="")
            self.update_total()
            return
        if bid >= ask:
            self.o1.configure(text="Buyers are paying as much as sellers ask - no gap to flip.")
            self.o2.configure(text="–")
            self.result.configure(text="")
            self.hint.configure(text="Prices may have just moved; it'll update on the next read.")
            self.update_total()
            return
        n, k = self.lot.v, self.beat.v
        p = fc.plan(n, bid, ask, k)
        self.o1.configure(text=f"I want  {n} {item}\nI have  {p.buy} {base}     ({self.fmt(p.buy / n)} each)")
        self.o2.configure(text=f"I want  {p.sell} {base}\nI have  {n} {item}     ({self.fmt(p.sell / n)} each)")
        spread = (ask - bid) / ask * 100
        gold = f"   ·   gold ≈ {self.last_gold * 2:,} a flip" if self.last_gold else ""
        if p.profit > 0:
            self.result.configure(text=f"Profit  +{p.profit} {B} a flip  ({p.profit / p.buy * 100:.1f}%){gold}", fg=GREEN)
            self.hint.configure(text=f"Market gap {spread:.1f}%. If your order sits unfilled, someone has beaten it: "
                                     f"look at the pair in Faustus again and this updates.")
            self.cur = {"item": item, "base": base, "n": n, "buy": p.buy, "sell": p.sell, "profit": p.profit}
        else:
            best = fc.smallest_lot(bid, ask, k)
            self.result.configure(text=f"No profit at {n} per flip ({p.profit} {B}){gold}", fg=RED)
            if best:
                self.hint.configure(text=f"Whole numbers eat the gap at this size. The smallest size that profits is {best}.")
                self.use_lot.configure(text=f"Use {best} per flip")
                self.use_lot.cmd = lambda: self.lot.set(best)
                self.use_lot.pack(anchor="w", padx=12, pady=(0, 10))
            else:
                self.hint.configure(text=f"The gap ({spread:.1f}%) is too thin to flip right now. Try another pair.")
        self.update_total()

    @staticmethod
    def fmt(x):
        if x is None:
            return "–"
        return f"{x:,.0f}" if x >= 100 else (f"{x:,.2f}" if x >= 1 else f"{x:.4f}".rstrip("0"))

    @staticmethod
    def age(r):
        if not r:
            return ""
        s = time.time() - r.at
        return "(just now)" if s < 60 else f"({int(s // 60)} min ago)"

    # ---- flip log
    def log_flip(self):
        if not getattr(self, "cur", None):
            self.hint.configure(text="Nothing to log yet - this needs a profitable flip on screen.")
            return
        self.flips.append({**self.cur, "t": time.time()})
        try:
            save_json(LOG, self.flips)
        except OSError:
            log_error("save log")
        self.update_total()

    def update_total(self):
        if not self.flips:
            self.total.configure(text="")
            return
        tot = {}
        for f in self.flips:
            tot[f["base"]] = tot.get(f["base"], 0) + f["profit"]
        bits = ", ".join(f"+{v} {fc.short(b)}" for b, v in tot.items())
        self.total.configure(text=f"{len(self.flips)} flips logged: {bits}")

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
        self.app.focus = (m.item, m.base)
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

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

__version__ = "1.3.0"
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
    """Walks you through: what you're selling -> how many -> show me both sides in Faustus -> your order.
    Two looks (Dan's choice, switchable): one step per screen, or a checklist that ticks itself off."""

    def __init__(self):
        self.cfg = {**DEFAULTS, "mode": "sell", "qty": 10, "style": "steps", "item": "Orb of Alteration",
                    "base": fc.CHAOS, **load_json(SETTINGS, {})}
        if self.cfg["mode"] not in ("sell", "buy", "flip"):
            self.cfg["mode"] = "sell"
        self.flips = load_json(LOG, [])
        self.book = fc.Book()
        self.item, self.base = self.cfg["item"], self.cfg["base"]
        self.pair_ok = False          # step 1 confirmed
        self.qty_ok = False           # step 2 confirmed
        self.skip_second = False
        self.block_pair = None        # after "change", don't auto-pick this Faustus pair again until it changes
        self.block_qty = None         # same for the amount typed in Faustus
        self.last_gold = 0
        self.typed_qty = 0
        self.cur = None
        self.sig = None
        self.q = queue.Queue()
        self.scanner = None

        self.root = tk.Tk()
        self.root.title(APP)
        self.root.configure(bg=BG)
        self.root.minsize(380, 420)
        self.root.geometry(self.cfg.get("geom") or "440x680")
        self.root.attributes("-topmost", bool(self.cfg["topmost"]))
        set_window_icon(self.root, RES / "flip.ico")
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.qty_var = tk.StringVar(value=str(self.cfg["qty"]))
        self.style_combo()
        self.build()

        self.reader = Reader(self.q, float(self.cfg["interval"]))
        self.reader.start()
        self.root.after(200, self.poll)
        self.render(force=True)

    # ---------------------------------------------------------------- frame
    def style_combo(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure("TCombobox", fieldbackground=RAISED, background=RAISED, foreground=TEXT, arrowcolor=GOLD,
                     bordercolor=LINE, lightcolor=RAISED, darkcolor=RAISED, padding=6)
        st.map("TCombobox", fieldbackground=[("readonly", RAISED)], foreground=[("readonly", TEXT)],
               selectbackground=[("readonly", RAISED)], selectforeground=[("readonly", TEXT)])
        self.root.option_add("*TCombobox*Listbox.background", CARD)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", GOLD_BG)
        self.root.option_add("*TCombobox*Listbox.font", F)

    def build(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=14, pady=(10, 0))
        self.dot = tk.Label(top, text="●", bg=BG, fg=MUTED, font=F)
        self.dot.pack(side="left")
        self.status = tk.Label(top, text="Starting…", bg=BG, fg=MUTED, font=FS, anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.pin = self.link(top, "", self.toggle_top)
        self.pin.pack(side="right")
        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=14, pady=8)
        bot = tk.Frame(self.root, bg=BG)
        bot.pack(fill="x", padx=14, pady=(0, 10))
        self.style_link = self.link(bot, "", self.toggle_style)
        self.style_link.pack(side="left")
        self.link(bot, "Scanner", self.open_scanner).pack(side="right")
        self.root.bind("<Configure>", lambda e: e.widget is self.root and self.render())

    def link(self, parent, text, cmd, fg=GOLD, font=FS, bg=BG):
        l = tk.Label(parent, text=text, bg=bg, fg=fg, font=font, cursor="hand2")
        l.bind("<Button-1>", lambda e: cmd())
        l.bind("<Enter>", lambda e: l.configure(fg=GOLD_HI))
        l.bind("<Leave>", lambda e: l.configure(fg=fg))
        return l

    def text(self, parent, s, fg=TEXT, font=F, bg=None, pady=(0, 0)):
        bg = bg or parent["bg"]
        l = tk.Label(parent, text=s, bg=bg, fg=fg, font=font, anchor="w", justify="left",
                     wraplength=max(260, self.root.winfo_width() - 90))
        l.pack(fill="x", pady=pady)
        return l

    def big_button(self, parent, s, cmd, kind="gold"):
        b = Btn(parent, s, cmd, kind)
        b.configure(font=FB, padx=18, pady=8)
        return b

    # ---------------------------------------------------------------- state
    @property
    def mode(self):
        return self.cfg["mode"]

    def words(self):
        I, B = self.item, self.base
        return {
            "sell": dict(verb="selling", q1="What are you selling?", prep="for",
                         q2=f"How many {I} are you selling?",
                         first=("sellers", f"Show me what other sellers want"),
                         second=("buyers", f"Now click the ⇄ arrows in Faustus")),
            "buy": dict(verb="buying", q1="What do you want to buy?", prep="with",
                        q2=f"How many {I} do you want?",
                        first=("buyers", f"Show me what other buyers offer"),
                        second=("sellers", f"Now click the ⇄ arrows in Faustus")),
            "flip": dict(verb="flipping", q1="What do you want to flip?", prep="priced in",
                         q2=f"How many {I} per flip?",
                         first=("sellers", f"Show me what sellers want"),
                         second=("buyers", f"Now click the ⇄ arrows in Faustus")),
        }[self.mode]

    def faustus_for(self, side):
        """What Faustus must show to read a side: sellers = I want item / I have base."""
        return (self.item, self.base) if side == "sellers" else (self.base, self.item)

    def sides(self):
        ask, bid, ra, rb = self.book.sides(self.item, self.base)
        return {"sellers": ask, "buyers": bid}

    def step(self):
        """First unfinished step (1-4), or 5 = the answer."""
        if not self.pair_ok:
            return 1
        if not self.qty_ok:
            return 2
        w, s = self.words(), self.sides()
        first, second = w["first"][0], w["second"][0]
        if not s[first]:
            return 3
        if self.mode == "flip" and not s[second]:       # selling/buying only need one side
            return 4
        return 5

    def first_title(self):
        w = self.words()
        other = w["second"][0]
        if self.sides()[other]:                     # already looking at the other side: just say swap
            return "Now click the ⇄ arrows in Faustus"
        return w["first"][1]

    def steps_total(self):
        return 4 if self.mode == "flip" else 3

    def qty(self):
        try:
            return max(1, int(self.qty_var.get()))
        except ValueError:
            return 0

    # ---------------------------------------------------------------- actions
    def set_mode(self, m):
        self.cfg["mode"] = m
        self.pair_ok = self.qty_ok = self.skip_second = False
        self.save()
        self.render(force=True)

    def confirm_pair(self):
        i, b = self.item_cb.get(), self.base_cb.get()
        if not i or not b or i == b:
            return
        self.item, self.base = i, b
        self.cfg["item"], self.cfg["base"] = i, b
        self.pair_ok, self.skip_second = True, False
        if self.typed_qty:
            self.qty_var.set(str(self.typed_qty))
        self.save()
        self.render(force=True)

    def confirm_qty(self):
        if not self.qty():
            return
        self.cfg["qty"] = self.qty()
        self.qty_ok = True
        self.block_qty = self.typed_qty
        self.save()
        self.render(force=True)

    def go(self, step):
        if step <= 1:
            self.pair_ok = False
            self.block_pair = frozenset((self.item, self.base))
        if step <= 2:
            self.qty_ok = False
            self.block_qty = self.typed_qty
        self.skip_second = False
        self.render(force=True)

    def skip(self):
        self.skip_second = True
        self.render(force=True)

    def toggle_style(self):
        self.cfg["style"] = "list" if self.cfg["style"] == "steps" else "steps"
        self.save()
        self.render(force=True)

    def toggle_top(self):
        self.cfg["topmost"] = not self.cfg["topmost"]
        self.root.attributes("-topmost", self.cfg["topmost"])
        self.save()
        self.render(force=True)

    def save(self):
        try:
            save_json(SETTINGS, self.cfg)
        except OSError:
            log_error("save settings")

    def quit(self):
        self.cfg["geom"] = self.root.geometry()
        self.save()
        self.root.destroy()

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
        if self.block_pair and pair != self.block_pair:
            self.block_pair = None
        new_pair = pair != frozenset((self.item, self.base))
        if (not self.pair_ok or new_pair) and pair != self.block_pair:
            # whatever pair is open in Faustus is the one you're trading: pick it up and move on
            item, base = fc.base_of(v.want, v.have, v.price)
            if self.mode == "sell" and v.want == fc.CHAOS and v.have != fc.CHAOS:
                item, base = v.have, v.want        # "I want chaos, I have X" = selling X
            if self.mode == "buy" and v.have == fc.CHAOS and v.want != fc.CHAOS:
                item, base = v.want, v.have        # "I want X, I have chaos" = buying X
            if new_pair:
                self.qty_ok = False
            self.item, self.base, self.pair_ok = item, base, True
            self.cfg["item"], self.cfg["base"] = item, base
            self.save()
        typed = v.have_qty if v.have == self.item else (v.want_qty if v.want == self.item else 0)
        if typed:
            self.typed_qty = typed
            if self.block_qty is not None and typed != self.block_qty:
                self.block_qty = None
            if self.pair_ok and not self.qty_ok and self.block_qty is None:
                self.qty_var.set(str(typed))           # the amount you typed into Faustus: use it
                self.qty_ok = True
                self.cfg["qty"] = typed
                self.save()
        self.render()

    # ---------------------------------------------------------------- drawing
    def render(self, force=False):
        s = self.sides()
        sig = (self.cfg["style"], self.mode, self.step(), self.item, self.base, self.pair_ok, self.qty_ok,
               self.qty() if self.qty_ok else None, round(s["sellers"] or 0, 6), round(s["buyers"] or 0, 6),
               self.root.winfo_width() // 40, self.cfg["topmost"])
        if sig == self.sig and not force:
            return
        focus = self.root.focus_get()
        refocus = focus is not None and getattr(self, "qty_entry", None) is focus
        self.sig = sig
        for w in self.body.winfo_children():
            w.destroy()
        self.pin.configure(text="Stay on top ✓" if self.cfg["topmost"] else "Stay on top")
        self.style_link.configure(text="Show as a checklist" if self.cfg["style"] == "steps" else "Show one step at a time")
        self.qty_entry = None
        (self.render_steps if self.cfg["style"] == "steps" else self.render_list)()
        if refocus and self.qty_entry:
            self.qty_entry.focus_set()
            self.qty_entry.icursor("end")

    def header(self, parent, n, title):
        if n <= self.steps_total():
            self.text(parent, f"Step {n} of {self.steps_total()}", MUTED, FS)
        self.text(parent, title, GOLD, FBIG, pady=(0, 10))

    def render_steps(self):
        n = self.step()
        page = tk.Frame(self.body, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        page.pack(fill="both", expand=True)
        inner = tk.Frame(page, bg=CARD)
        inner.pack(fill="both", expand=True, padx=16, pady=14)
        titles = {1: self.words()["q1"], 2: self.words()["q2"], 3: self.first_title(),
                  4: self.words()["second"][1], 5: "Your order" if self.mode != "flip" else "Your flip"}
        self.header(inner, n, titles[n])
        getattr(self, f"step{n}")(inner)
        if 2 <= n <= 4:
            nav = tk.Frame(page, bg=CARD)
            nav.pack(fill="x", side="bottom", padx=16, pady=(0, 12))
            self.link(nav, "‹ Back", lambda: self.go(n - 1 if n <= 2 else 2), MUTED, bg=CARD).pack(side="left")

    def render_list(self):
        n = self.step()
        w = self.words()
        rows = [(1, w["q1"], f"{self.item} {w['prep']} {self.base}"),
                (2, w["q2"].replace(f" {self.item}", ""), str(self.qty()) if self.qty_ok else ""),
                (3, self.first_title(), "read ✓")] + ([(4, w["second"][1], "read ✓")] if self.mode == "flip" else [])
        for k, title, summary in rows:
            done, now = k < n, k == n
            box = tk.Frame(self.body, bg=CARD if now else BG,
                           highlightbackground=GOLD if now else LINE, highlightthickness=1)
            box.pack(fill="x", pady=2)
            head = tk.Frame(box, bg=box["bg"])
            head.pack(fill="x", padx=12, pady=8 if now or not done else 4)
            mark = "✓" if done else ("●" if now else "○")
            tk.Label(head, text=mark, bg=box["bg"], fg=GREEN if done else (GOLD if now else MUTED), font=FB).pack(side="left")
            tk.Label(head, text=f"  {k}. {title}", bg=box["bg"], fg=TEXT if (done or now) else MUTED,
                     font=FB, anchor="w").pack(side="left")
            if done:
                tk.Label(head, text=summary, bg=box["bg"], fg=MUTED, font=FS).pack(side="left", padx=8)
                if k <= 2:
                    self.link(head, "change", lambda k=k: self.go(k), bg=box["bg"]).pack(side="right")
            if now:
                inner = tk.Frame(box, bg=CARD)
                inner.pack(fill="x", padx=14, pady=(0, 12))
                getattr(self, f"step{k}")(inner)
        if n == 5:
            box = tk.Frame(self.body, bg=CARD, highlightbackground=GOLD, highlightthickness=1)
            box.pack(fill="both", expand=True, pady=(8, 0))
            inner = tk.Frame(box, bg=CARD)
            inner.pack(fill="both", expand=True, padx=14, pady=12)
            self.text(inner, "Your order" if self.mode != "flip" else "Your flip", GOLD, FBIG, pady=(0, 6))
            self.step5(inner)
        else:
            self.text(self.body, "Your order will appear here.", MUTED, FS, pady=(10, 0))

    # ---------------------------------------------------------------- the steps
    def step1(self, p):
        names = sorted(fc.KNOWN)
        row = tk.Frame(p, bg=p["bg"])
        row.pack(fill="x", pady=(0, 4))
        self.item_cb = ttk.Combobox(row, values=names, state="readonly", width=22, font=F)
        self.item_cb.set(self.item)
        self.item_cb.pack(side="left")
        row2 = tk.Frame(p, bg=p["bg"])
        row2.pack(fill="x", pady=(6, 4))
        tk.Label(row2, text=self.words()["prep"], bg=p["bg"], fg=MUTED, font=F).pack(side="left", padx=(0, 8))
        self.base_cb = ttk.Combobox(row2, values=names, state="readonly", width=16, font=F)
        self.base_cb.set(self.base)
        self.base_cb.pack(side="left")
        self.text(p, "Easiest: just open the pair in Faustus and type your amount there - "
                     "I'll pick both up and move on by myself.", MUTED, FS, pady=(8, 12))
        self.big_button(p, "Next", self.confirm_pair).pack(anchor="w")
        other = tk.Frame(p, bg=p["bg"])
        other.pack(fill="x", pady=(16, 0))
        for m, label in (("sell", "I'm selling"), ("buy", "I'm buying"), ("flip", "I'm flipping")):
            if m != self.mode:
                self.link(other, label + " instead", lambda m=m: self.set_mode(m), MUTED, bg=p["bg"]).pack(side="left", padx=(0, 14))

    def step2(self, p):
        row = tk.Frame(p, bg=p["bg"])
        row.pack(fill="x", pady=(0, 4))
        e = tk.Entry(row, textvariable=self.qty_var, width=8, font=("Segoe UI Semibold", 16), bg=RAISED, fg=TEXT,
                     insertbackground=TEXT, relief="flat", justify="right")
        e.pack(side="left", ipady=4)
        e.bind("<Return>", lambda ev: self.confirm_qty())
        self.qty_entry = e
        tk.Label(row, text=f"  {self.item}", bg=p["bg"], fg=TEXT, font=F).pack(side="left")
        tip = ("Or type it into Faustus and I'll pick it up." if self.mode != "flip"
               else "Bigger flips leave more room for whole-number prices.")
        self.text(p, tip, MUTED, FS, pady=(8, 12))
        self.big_button(p, "Next", self.confirm_qty).pack(anchor="w")
        if self.pair_ok and not self.qty_ok:
            self.root.after(50, lambda: e.winfo_exists() and (e.focus_set(), e.select_range(0, "end")))

    def faustus_box(self, p, want, have):
        box = tk.Frame(p, bg=GOLD_BG, highlightbackground="#4a3d1e", highlightthickness=1)
        box.pack(fill="x", pady=(2, 10))
        tk.Label(box, text="In Faustus, set:", bg=GOLD_BG, fg=MUTED, font=FS, anchor="w").pack(fill="x", padx=12, pady=(8, 0))
        for k, v in (("I want", want), ("I have", have)):
            r = tk.Frame(box, bg=GOLD_BG)
            r.pack(fill="x", padx=12, pady=1)
            tk.Label(r, text=k, bg=GOLD_BG, fg=MUTED, font=F, width=7, anchor="w").pack(side="left")
            tk.Label(r, text=v, bg=GOLD_BG, fg=TEXT, font=FBIG, anchor="w").pack(side="left")
        tk.Frame(box, bg=GOLD_BG, height=8).pack()
        return box

    def waiting(self, p):
        r = tk.Frame(p, bg=p["bg"])
        r.pack(fill="x", pady=(2, 0))
        tk.Label(r, text="●", bg=p["bg"], fg=GOLD, font=F).pack(side="left")
        tk.Label(r, text="  Watching Faustus - this moves on by itself.", bg=p["bg"], fg=MUTED, font=FS).pack(side="left")

    def step3(self, p):
        side = self.words()["first"][0]
        want, have = self.faustus_for(side)
        self.faustus_box(p, want, have)
        why = {"sellers": "That shows the cheapest price other people are selling for.",
               "buyers": "That shows the best price other people are paying."}[side]
        self.text(p, why, MUTED, FS, pady=(0, 8))
        self.waiting(p)

    def step4(self, p):
        side = self.words()["second"][0]
        want, have = self.faustus_for(side)
        self.text(p, "It's the two arrows between I want and I have. Faustus should then show:", MUTED, FS, pady=(0, 6))
        self.faustus_box(p, want, have)
        self.text(p, "This lets me compare with trading instantly." if self.mode != "flip" else
                  "Flipping needs both prices.", MUTED, FS, pady=(0, 8))
        self.waiting(p)
        if self.mode != "flip":
            self.link(p, "Skip this step", self.skip, MUTED, bg=p["bg"]).pack(anchor="w", pady=(10, 0))

    def step5(self, p):
        s = self.sides()
        ask, bid = s["sellers"], s["buyers"]
        q, I, B = self.qty(), self.item, self.base
        if ask and bid and bid >= ask:
            self.text(p, "Prices just crossed - wait a moment and look at the pair in Faustus again.", MUTED)
            return
        if self.mode == "flip":
            return self.flip_answer(p, ask, bid)
        f = fc.sell_advice if self.mode == "sell" else fc.buy_advice
        a = f(q, bid, ask, self.cfg["beat"])
        if a and a.better:
            n = a.qty or q
            want, have = (f"{a.order_base} {B}", f"{n} {I}") if self.mode == "sell" else (f"{n} {I}", f"{a.order_base} {B}")
            self.faustus_box(p, want, have)
            self.text(p, "Then press Place Order.", TEXT, FB, pady=(0, 8))
            each = FlipApp.fmt(a.ratio)
            if self.mode == "sell":
                self.text(p, f"That's {each} {fc.short(B)} each - just under the cheapest seller, so yours sells first.", TEXT)
                if bid:
                    self.text(p, f"Selling instantly would get about {FlipApp.fmt(a.instant)} {fc.short(B)}. "
                                 f"This gets you {FlipApp.fmt(a.extra)} more.", GREEN, FB, pady=(6, 0))
            else:
                self.text(p, f"That's {each} {fc.short(B)} each - just above the best buyer, so sellers fill yours first.", TEXT)
                if ask:
                    self.text(p, f"Buying instantly would cost about {FlipApp.fmt(a.instant)} {fc.short(B)}. "
                                 f"This saves you {FlipApp.fmt(a.extra)}.", GREEN, FB, pady=(6, 0))
            if n < q:
                self.text(p, f"I left {q - n} out on purpose - with whole numbers, {n} gets a better price "
                             f"per {fc.short(I)}. Sell the rest next time.", MUTED, FS, pady=(6, 0))
            if not (ask and bid):
                self.text(p, "Optional: click the ⇄ arrows in Faustus and I'll also show how this compares "
                             f"with {'selling' if self.mode == 'sell' else 'buying'} instantly.", MUTED, FS, pady=(6, 0))
            self.text(p, f"Faustus will show the ratio as {fc.faustus_ratio(*((a.order_base, n) if self.mode == 'sell' else (n, a.order_base)))}."
                         + (f"  Gold: about {self.last_gold:,}." if self.last_gold else ""), MUTED, FS, pady=(6, 0))
        elif a and not a.instant:
            self.text(p, f"{q} is too few to beat the other {'sellers' if self.mode == 'sell' else 'buyers'} "
                         f"in whole {fc.short(B)}. Try a bigger amount.", TEXT)
        elif a:
            verb = "Sell" if self.mode == "sell" else "Buy"
            want, have = (B, f"{q} {I}") if self.mode == "sell" else (f"{q} {I}", B)
            self.text(p, f"{verb} instantly - an order won't beat it at this amount.", TEXT, FB, pady=(0, 6))
            self.faustus_box(p, want, have)
            self.text(p, f"Use the market ratio Faustus suggests and press Place Order. "
                         f"{'You get' if self.mode == 'sell' else 'It costs'} about {FlipApp.fmt(a.instant)} {fc.short(B)}.", TEXT)
            best = fc.min_qty_for_better(self.mode, bid, ask, self.cfg["beat"]) if (ask and bid) else 0
            if best:
                self.text(p, f"With {best} or more, an order would get you a better price.", MUTED, FS, pady=(8, 2))
                self.link(p, f"Use {best}", lambda: (self.qty_var.set(str(best)), self.confirm_qty()), bg=p["bg"]).pack(anchor="w")
        self.text(p, "Prices keep updating while Faustus is open.", MUTED, FS, pady=(10, 4))
        row = tk.Frame(p, bg=p["bg"])
        row.pack(fill="x", pady=(4, 0))
        self.link(row, "Change amount", lambda: self.go(2), bg=p["bg"]).pack(side="left", padx=(0, 16))
        self.link(row, f"{'Sell' if self.mode == 'sell' else 'Buy'} something else", lambda: self.go(1), bg=p["bg"]).pack(side="left")

    def flip_answer(self, p, ask, bid):
        n, I, B = self.qty(), self.item, self.base
        pl = fc.plan(n, bid, ask, self.cfg["beat"])
        if pl.profit <= 0:
            best = fc.smallest_lot(bid, ask, self.cfg["beat"])
            self.text(p, f"No profit flipping {n} at a time right now.", RED, FB, pady=(0, 6))
            if best:
                self.text(p, f"Whole numbers eat the gap. {best} at a time would make a profit.", MUTED)
                self.link(p, f"Use {best}", lambda: (self.qty_var.set(str(best)), self.confirm_qty()), bg=p["bg"]).pack(anchor="w", pady=(4, 0))
            else:
                self.text(p, "The gap between buyers and sellers is too thin. Try another pair (see Scanner).", MUTED)
        else:
            self.text(p, "1. Post this buy order:", TEXT, FB)
            self.faustus_box(p, f"{n} {I}", f"{pl.buy} {B}")
            self.text(p, "2. When it fills, collect from Faustus and post:", TEXT, FB)
            self.faustus_box(p, f"{pl.sell} {B}", f"{n} {I}")
            self.text(p, f"Profit: +{pl.profit} {fc.short(B)} each time.", GREEN, FB)
            self.cur = {"item": I, "base": B, "n": n, "buy": pl.buy, "sell": pl.sell, "profit": pl.profit}
        row = tk.Frame(p, bg=p["bg"])
        row.pack(fill="x", pady=(8, 0))
        self.link(row, "Change amount", lambda: self.go(2), bg=p["bg"]).pack(side="left", padx=(0, 16))
        self.link(row, "Flip something else", lambda: self.go(1), bg=p["bg"]).pack(side="left")

    @staticmethod
    def fmt(x):
        if x is None:
            return "–"
        if x >= 100:
            return f"{x:,.0f}"
        return f"{x:,.2f}".rstrip("0").rstrip(".") if x >= 1 else f"{x:.4f}".rstrip("0")

    # ---------------------------------------------------------------- scanner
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
        self.app.item, self.app.base = m.item, m.base
        self.app.pair_ok, self.app.qty_ok = True, False
        self.app.render(force=True)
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

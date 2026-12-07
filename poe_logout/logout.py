"""PoE Logout - Hardcore insurance for Path of Exile 1 and 2.

Two keys of your choice (keyboard keys, mouse side/middle buttons or the wheel):
- Logout: resets every connection the game has open, so the server drops you to the login
  screen at once (the Lutbot method).
- Pause: sends ONE Esc to the game (a 1:1 remap) and is swallowed so the game doesn't also see
  it. After it fires, presses are ignored for the next 2 s (from that press, never extended),
  so a panicked double-press can't unpause you.
One keypress = one action: it never clicks, types more than that one Esc, reads your life or
triggers by itself. Needs administrator (it gets it automatically from Dan's Workshop).
"""
import ctypes
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
from ctypes import wintypes
from pathlib import Path

import logoutcore as lc

__version__ = "1.2.1"
APP = "PoE Logout"
IS_WIN = sys.platform == "win32"
BASE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RES = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DATA = BASE / "poe_logout_data"
SETTINGS = DATA / "settings.json"
ERRLOG = DATA / "errors.txt"

# Dan's Workshop look
BG, CARD, RAISED, LINE = "#16181c", "#1f2227", "#262a30", "#2c3036"
TEXT, MUTED, GREEN, RED = "#e8e6e1", "#8b8f97", "#4cc38a", "#d9776b"
GOLD, GOLD_HI, GOLD_BG = "#c9a24a", "#dcb76a", "#231f15"
F, FS, FB, FBIG = ("Segoe UI", 10), ("Segoe UI", 9), ("Segoe UI Semibold", 10), ("Segoe UI Semibold", 15)


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def save_json(p: Path, data) -> None:
    try:
        DATA.mkdir(exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), "utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def log_error(where: str) -> None:
    try:
        DATA.mkdir(exist_ok=True)
        with open(ERRLOG, "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {where}\n{traceback.format_exc()}\n")
        if ERRLOG.stat().st_size > 200_000:
            ERRLOG.write_text(ERRLOG.read_text("utf-8")[-100_000:], "utf-8")
    except OSError:
        pass


# ----------------------------------------------------------------------------- Windows bits

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t


class MIB_TCPROW(ctypes.Structure):
    _fields_ = [("dwState", wintypes.DWORD), ("dwLocalAddr", wintypes.DWORD), ("dwLocalPort", wintypes.DWORD),
                ("dwRemoteAddr", wintypes.DWORD), ("dwRemotePort", wintypes.DWORD)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM) if IS_WIN else None
OUR_TAG = 0x504F454C  # "POEL" in dwExtraInfo: marks the Esc we send so the hook ignores it

if IS_WIN:
    _u32 = ctypes.windll.user32
    _k32 = ctypes.windll.kernel32
    _iphlp = ctypes.windll.iphlpapi
    _iphlp.SetTcpEntry.argtypes = [ctypes.POINTER(MIB_TCPROW)]
    _iphlp.SetTcpEntry.restype = wintypes.DWORD
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    _u32.SetWindowsHookExW.restype = wintypes.HHOOK
    _u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    _u32.CallNextHookEx.restype = LRESULT
    _u32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    _u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    _u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _k32.GetModuleHandleW.restype = wintypes.HMODULE


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def foreground_pid() -> int:
    if not IS_WIN:
        return 0
    pid = wintypes.DWORD(0)
    _u32.GetWindowThreadProcessId(_u32.GetForegroundWindow(), ctypes.byref(pid))
    return int(pid.value)


def find_poe():
    """{pid: exe path} of running Path of Exile 1/2 clients."""
    import psutil
    out = {}
    for p in psutil.process_iter(["name", "exe"]):
        if lc.is_poe_process(p.info.get("name")):
            out[p.pid] = p.info.get("exe") or ""
    return out


def game_connections(pids: set):
    import psutil
    conns = []
    for c in psutil.net_connections(kind="tcp4"):
        if c.pid in pids and c.raddr:
            conns.append(lc.Conn(c.pid, c.status, (c.laddr.ip, c.laddr.port), (c.raddr.ip, c.raddr.port)))
    return lc.pick(conns, pids)


def cut_connections(pids: set):
    """Reset every live connection of the game. Returns (cut, found, ms, last error code)."""
    t0 = time.perf_counter()
    conns = game_connections(pids)
    cut, code = 0, 0
    for c in conns:
        rc = _iphlp.SetTcpEntry(ctypes.byref(MIB_TCPROW(*lc.tcp_row(c))))
        if rc == 0:
            cut += 1
        else:
            code = rc
    return cut, len(conns), (time.perf_counter() - t0) * 1000, code


def send_esc() -> None:
    """One Esc press (down + up), as a hardware scan code so games see it."""
    ins = (INPUT * 2)()
    for i, flags in enumerate((0x0008, 0x0008 | 0x0002)):          # SCANCODE, SCANCODE|KEYUP
        ins[i].type = 1
        ins[i].u.ki = KEYBDINPUT(0, 0x01, flags, 0, OUR_TAG)
    _u32.SendInput(2, ins, ctypes.sizeof(INPUT))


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


def beep() -> None:
    try:
        import winsound
        winsound.MessageBeep(0x30)
    except Exception:
        pass


# ----------------------------------------------------------------------------- the hooks

class Hooks(threading.Thread):
    """Low-level keyboard + mouse hooks on their own thread.

    The callbacks must be quick (Windows drops slow hooks), so they only decide whether to
    swallow the input and hand the real work (cutting connections, sending Esc) to the
    worker queue. Our own Esc is tagged and ignored."""

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.tid = 0
        self.mods = set()          # Ctrl/Shift/Alt currently held
        self.held = set()          # (dev, code) of our keys currently down -> ignore auto-repeat
        self.swallow_up = set()    # (dev, code) whose release must be swallowed too
        self.ok = False
        self._kb = HOOKPROC(self._on_key)
        self._ms = HOOKPROC(self._on_mouse)

    def run(self):
        self.tid = _k32.GetCurrentThreadId()
        hmod = _k32.GetModuleHandleW(None)
        hk = _u32.SetWindowsHookExW(13, self._kb, hmod, 0)      # WH_KEYBOARD_LL
        hm = _u32.SetWindowsHookExW(14, self._ms, hmod, 0)      # WH_MOUSE_LL
        self.ok = bool(hk and hm)
        msg = wintypes.MSG()
        while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        for h in (hk, hm):
            if h:
                _u32.UnhookWindowsHookEx(h)

    def stop(self):
        if self.tid:
            _u32.PostThreadMessageW(self.tid, 0x0012, 0, 0)     # WM_QUIT

    # -- Windows calls these
    def _on_key(self, n, wp, lp):
        try:
            if n == 0:
                k = ctypes.cast(lp, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not (k.flags & 0x10) and k.dwExtraInfo != OUR_TAG:        # not injected
                    down = wp in (0x100, 0x104)
                    mod = lc.MOD_VKS.get(k.vkCode)
                    if mod:
                        (self.mods.add if down else self.mods.discard)(mod)
                    elif self.handle("key", int(k.vkCode), down):
                        return 1
        except Exception:
            log_error("key hook")
        return _u32.CallNextHookEx(None, n, wp, lp)

    def _on_mouse(self, n, wp, lp):
        try:
            if n == 0 and wp != 0x200:                                          # skip moves fast
                m = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not (m.flags & 0x01):                                        # not injected
                    ev = lc.mouse_input(int(wp), int(m.mouseData))
                    if ev and self.handle("mouse", ev[0], ev[1]):
                        return 1
        except Exception:
            log_error("mouse hook")
        return _u32.CallNextHookEx(None, n, wp, lp)

    # -- decide: True = swallow
    def handle(self, dev, code, down) -> bool:
        a = self.app
        ident = (dev, code)
        if not down:
            self.held.discard(ident)
            if ident in self.swallow_up:
                self.swallow_up.discard(ident)
                return True
            return False

        if a.capturing:
            if dev == "key" and code == lc.VK_ESC:
                a.jobs.put(("captured", None))
                self.swallow_up.add(ident)
                return True
            if dev == "mouse" and code in lc.BAD_MOUSE:
                return False                       # let clicks through while choosing
            a.jobs.put(("captured", lc.make_binding(dev, code, self.mods)))
            if dev == "key" or code in ("middle", "x1", "x2"):
                self.swallow_up.add(ident)
            return True

        if not a.s["armed"]:
            return False
        repeat = ident in self.held
        is_wheel = dev == "mouse" and code.startswith("wheel")

        if lc.matches_any(a.s["pause_keys"], dev, code, self.mods) and a.poe_in_front():
            if not is_wheel:
                self.held.add(ident)
                self.swallow_up.add(ident)
            if not repeat:                          # holding the key down isn't a new press
                if a.gate.press(time.monotonic()):
                    a.jobs.put(("esc", None))
                else:
                    a.jobs.put(("note", "Pause key ignored (double-press protection)"))
            return True

        if lc.matches_any(a.s["logout_keys"], dev, code, self.mods):
            if not is_wheel:
                self.held.add(ident)
            if not repeat:
                if not a.s["only_in_front"] or a.poe_in_front():
                    a.jobs.put(("logout", None))
                else:
                    a.jobs.put(("note", "Logout key ignored - Path of Exile wasn't the window in front"))
        return False


# ----------------------------------------------------------------------------- the window

class LogoutApp:
    def __init__(self):
        self.s = lc.merge_settings(load_json(SETTINGS, {}))
        self.poe = {}                      # pid -> exe
        self.pids = frozenset()
        self.jobs: "queue.Queue" = queue.Queue()
        self.events: "queue.Queue" = queue.Queue()
        self.gate = lc.Gate(self.s["pause_lockout"])
        self.capturing = ""                # "" | "logout_keys" | "pause_keys"
        self.admin = is_admin()

        r = self.root = tk.Tk()
        r.title(APP)
        r.configure(bg=BG)
        r.resizable(False, False)
        r.attributes("-topmost", self.s["topmost"])
        if self.s["geom"]:
            try:
                r.geometry(self.s["geom"])
            except tk.TclError:
                pass
        r.protocol("WM_DELETE_WINDOW", self.close)

        wrap = tk.Frame(r, bg=BG, padx=16, pady=14)
        wrap.pack(fill="both", expand=True)

        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text="PoE Logout", font=FBIG, fg=TEXT, bg=BG).pack(side="left")
        tk.Label(head, text=f"v{__version__}", font=FS, fg=MUTED, bg=BG).pack(side="left", padx=(8, 0), pady=(6, 0))

        if not self.admin:
            tk.Label(wrap, text="Not running as administrator - logouts won't work.\nOpen it from Dan's Workshop.",
                     font=FS, fg=RED, bg="#2a1c1a", justify="left", padx=10, pady=6, anchor="w"
                     ).pack(fill="x", pady=(10, 0))

        # big on/off card
        card = tk.Frame(wrap, bg=CARD, highlightthickness=1, highlightbackground=LINE, padx=14, pady=12)
        card.pack(fill="x", pady=(12, 0))
        self.state_lbl = tk.Label(card, font=("Segoe UI Semibold", 12), bg=CARD, anchor="w")
        self.state_lbl.pack(fill="x")
        self.hint_lbl = tk.Label(card, font=FS, fg=MUTED, bg=CARD, anchor="w", justify="left", wraplength=330)
        self.hint_lbl.pack(fill="x", pady=(2, 10))
        self.toggle_btn = self.button(card, "", self.toggle, primary=True)
        self.toggle_btn.pack(anchor="w")

        # keys: each action has a list of keys, each removable, plus "+ Add"
        self.key_boxes = {}
        for which, title, sub in (("logout_keys", "Logout", "cuts the connection"),
                                  ("pause_keys", "Pause", "sends Esc")):
            row = tk.Frame(wrap, bg=BG)
            row.pack(fill="x", pady=(12, 0))
            left = tk.Frame(row, bg=BG)
            left.pack(side="left", anchor="n")
            tk.Label(left, text=title, font=F, fg=TEXT, bg=BG, anchor="w", width=12).pack(anchor="w")
            tk.Label(left, text=sub, font=FS, fg=MUTED, bg=BG, anchor="w").pack(anchor="w")
            box = tk.Frame(row, bg=BG)
            box.pack(side="left", fill="x", expand=True, anchor="n")
            self.key_boxes[which] = box

        lock = tk.Frame(wrap, bg=BG)
        lock.pack(fill="x", pady=(6, 0))
        tk.Label(lock, text="Double-press protection: after a pause, ignore the pause key for", font=FS, fg=MUTED,
                 bg=BG).pack(side="left")
        self.lock_btn = self.button(lock, "", self.cycle_lockout)
        self.lock_btn.configure(font=FS, padx=8, pady=1)
        self.lock_btn.pack(side="left", padx=(6, 0))

        # game row
        row2 = tk.Frame(wrap, bg=BG)
        row2.pack(fill="x", pady=(10, 0))
        tk.Label(row2, text="Game", font=F, fg=MUTED, bg=BG).pack(side="left")
        self.game_lbl = tk.Label(row2, font=F, bg=BG, anchor="w")
        self.game_lbl.pack(side="left", padx=(10, 0))

        # options
        opts = tk.Frame(wrap, bg=BG)
        opts.pack(fill="x", pady=(8, 0))
        self.check(opts, "Logout key only when Path of Exile is the window in front", "only_in_front", self.render)
        self.check(opts, "Beep when it logs me out", "beep")
        self.check(opts, "Keep this window on top", "topmost",
                   lambda: r.attributes("-topmost", self.s["topmost"]))

        # last result
        tk.Frame(wrap, bg=LINE, height=1).pack(fill="x", pady=(12, 8))
        self.last_lbl = tk.Label(wrap, text="Nothing yet this session.", font=FS, fg=MUTED, bg=BG,
                                 anchor="w", justify="left", wraplength=360)
        self.last_lbl.pack(fill="x")

        set_window_icon(r, RES / "logout.ico")
        self.refresh_game()
        self.render()

        threading.Thread(target=self.worker, daemon=True).start()
        self.hooks = Hooks(self) if IS_WIN else None
        if self.hooks:
            self.hooks.start()
        r.after(150, self.poll_events)
        r.after(1000, self.check_hooks)

    # -- little widgets
    def button(self, parent, text, cmd, primary=False):
        b = tk.Label(parent, text=text, font=FB, cursor="hand2", padx=12, pady=4)
        b._primary = primary
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: b.configure(bg=GOLD_HI if b._primary else LINE))
        b.bind("<Leave>", lambda e: self.paint(b))
        self.paint(b)
        return b

    def paint(self, b):
        b.configure(fg="#1a1610" if b._primary else TEXT, bg=GOLD if b._primary else RAISED)

    def check(self, parent, text, key, after=None):
        v = tk.BooleanVar(value=self.s[key])

        def changed():
            self.s[key] = bool(v.get())
            self.save()
            if after:
                after()
        tk.Checkbutton(parent, text=text, variable=v, command=changed, font=FS, fg=TEXT, bg=BG,
                       selectcolor=CARD, activebackground=BG, activeforeground=TEXT, anchor="w",
                       highlightthickness=0, bd=0).pack(fill="x")
        return v

    # -- state
    def save(self):
        save_json(SETTINGS, self.s)

    def poe_in_front(self) -> bool:
        return foreground_pid() in self.pids

    def render(self):
        lk = " / ".join(lc.binding_label(b) for b in self.s["logout_keys"]) or "no logout key"
        pk = " / ".join(lc.binding_label(b) for b in self.s["pause_keys"])
        if self.capturing:
            what = "logout" if self.capturing == "logout_keys" else "pause"
            self.state_lbl.configure(text=f"Press the {what} key or mouse button…", fg=GOLD_HI)
            self.hint_lbl.configure(text="Any key, middle or side mouse button, or the wheel. Esc cancels.")
        elif self.s["armed"]:
            self.state_lbl.configure(text="● ON", fg=GREEN)
            lines = [f"{lk}: log out instantly"
                     + (" (while Path of Exile is in front)" if self.s["only_in_front"] else "")]
            if pk:
                lines.append(f"{pk}: pause (Esc), in Path of Exile only")
            self.hint_lbl.configure(text="\n".join(lines))
        else:
            self.state_lbl.configure(text="○ OFF", fg=MUTED)
            self.hint_lbl.configure(text="Your keys do nothing until you turn it on.")
        self.toggle_btn.configure(text="Turn off" if self.s["armed"] else "Turn on")
        self.toggle_btn._primary = not self.s["armed"]
        self.paint(self.toggle_btn)
        for which, box in self.key_boxes.items():
            for w in box.winfo_children():
                w.destroy()
            for i, b in enumerate(self.s[which]):
                chip = tk.Frame(box, bg=GOLD_BG)
                chip.pack(anchor="w", pady=(0, 4))
                tk.Label(chip, text=lc.binding_label(b), font=FB, fg=GOLD_HI, bg=GOLD_BG, padx=10, pady=2
                         ).pack(side="left")
                x = tk.Label(chip, text="✕", font=FS, fg=MUTED, bg=GOLD_BG, padx=8, cursor="hand2")
                x.pack(side="left")
                x.bind("<Button-1>", lambda e, w=which, n=i: self.remove_key(w, n))
                x.bind("<Enter>", lambda e, x=x: x.configure(fg=RED))
                x.bind("<Leave>", lambda e, x=x: x.configure(fg=MUTED))
            if self.capturing == which:
                tk.Label(box, text="press a key or mouse button…", font=FB, fg=TEXT, bg=RAISED, padx=10,
                         pady=2).pack(anchor="w", pady=(0, 4))
                self.button(box, "Cancel", lambda w=which: self.change_key(w)).pack(anchor="w")
            elif len(self.s[which]) < lc.MAX_KEYS:
                self.button(box, "+ Add a key", lambda w=which: self.change_key(w)).pack(anchor="w")
        self.lock_btn.configure(text=f"{self.s['pause_lockout']:g} s")

    def toggle(self):
        if self.capturing:
            return
        self.s["armed"] = not self.s["armed"]
        self.gate.reset()
        self.save()
        self.render()

    def cycle_lockout(self):
        self.s["pause_lockout"] = lc.next_lockout(self.s["pause_lockout"])
        self.gate = lc.Gate(self.s["pause_lockout"])
        self.save()
        self.render()

    def remove_key(self, which, n):
        if self.capturing:
            return
        self.s[which] = [b for i, b in enumerate(self.s[which]) if i != n]
        self.save()
        self.render()

    def change_key(self, which):
        if self.capturing == which:
            self.capturing = ""
        elif not self.capturing:
            self.capturing = which
        self.render()

    def key_chosen(self, b):
        which, self.capturing = self.capturing, ""
        if not which:
            return
        if b is not None:
            other = "pause_keys" if which == "logout_keys" else "logout_keys"
            new, why = lc.add_binding(self.s[which], b, self.s[other], "pause" if other == "pause_keys" else "logout")
            if why:
                self.events.put(f"Not added: {why}.")
            else:
                self.s[which] = new
                self.gate.reset()
                self.save()
        self.render()

    # -- background work (never on the hook thread)
    def worker(self):
        while True:
            job, arg = self.jobs.get()
            try:
                if job == "captured":
                    self.root.after(0, lambda b=arg: self.key_chosen(b))
                elif job == "esc":
                    send_esc()
                    self.events.put(f"{time.strftime('%H:%M:%S')}  Pause - Esc sent")
                elif job == "note":
                    self.events.put(f"{time.strftime('%H:%M:%S')}  {arg}")
                elif job == "logout":
                    pids = set(self.pids) or set(find_poe())
                    cut, found, ms, code = cut_connections(pids)
                    if cut and self.s["beep"]:
                        beep()
                    self.events.put(f"{time.strftime('%H:%M:%S')}  {lc.result_text(cut, found, ms, code)}")
            except Exception:
                log_error(job)
                self.events.put(f"{job} failed - see poe_logout_data\\errors.txt")

    def poll_events(self):
        try:
            while True:
                self.last_lbl.configure(text=self.events.get_nowait(), fg=TEXT)
        except queue.Empty:
            pass
        self.root.after(150, self.poll_events)

    def refresh_game(self):
        """Every 2 s: which Path of Exile is running (the hooks use the cached PIDs)."""
        try:
            self.poe = find_poe()
            self.pids = frozenset(self.poe)
            name = lc.game_name(self.poe.values())
            self.game_lbl.configure(text=f"{name} is running" if name else "Path of Exile isn't running",
                                    fg=GREEN if name else MUTED)
        except Exception:
            log_error("refresh")
        self.root.after(2000, self.refresh_game)

    def check_hooks(self):
        if self.hooks and not self.hooks.ok:
            self.events.put("Couldn't watch the keyboard and mouse - try reopening PoE Logout.")

    def close(self):
        try:
            self.s["geom"] = "+%d+%d" % (self.root.winfo_x(), self.root.winfo_y())
            self.save()
            if self.hooks:
                self.hooks.stop()
        except Exception:
            pass
        self.root.destroy()


def selftest(out: str) -> None:
    """For the build: check the packed exe has everything it needs (never cuts or presses anything)."""
    res = {"ok": False}
    try:
        import psutil
        row = MIB_TCPROW(*lc.tcp_row(lc.Conn(1, "ESTABLISHED", ("10.0.0.2", 50000), ("1.2.3.4", 6112))))
        res["row"] = [row.dwState, row.dwLocalAddr, row.dwLocalPort, row.dwRemoteAddr, row.dwRemotePort]
        res["poe"] = lc.game_name(find_poe().values())
        res["tcp_table"] = len(psutil.net_connections(kind="tcp4"))
        res["icon"] = (RES / "logout.ico").is_file()
        res["input_size"] = ctypes.sizeof(INPUT)
        # hooks can be installed (then removed straight away)
        cb = HOOKPROC(lambda n, w, l: _u32.CallNextHookEx(None, n, w, l))
        h = _u32.SetWindowsHookExW(13, cb, _k32.GetModuleHandleW(None), 0)
        res["hook"] = bool(h)
        if h:
            _u32.UnhookWindowsHookEx(h)
        res["ok"] = res["icon"] and row.dwRemotePort == 0xE017 and res["input_size"] in (28, 40)
    except Exception:
        res["error"] = traceback.format_exc()
    Path(out).write_text(json.dumps(res), "utf-8")


def main():
    if "--selftest" in sys.argv:
        selftest(sys.argv[sys.argv.index("--selftest") + 1])
        return
    if IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DansWorkshop.PoELogout")
        except Exception:
            pass
        # one copy at a time
        _k32.CreateMutexW(None, False, "DansWorkshop.PoELogout")
        if _k32.GetLastError() == 183:
            hwnd = _u32.FindWindowW(None, APP)
            if hwnd:
                _u32.ShowWindow(hwnd, 9)
                _u32.SetForegroundWindow(hwnd)
            return
    try:
        LogoutApp().root.mainloop()
    except Exception:
        log_error("main")
        raise


if __name__ == "__main__":
    main()

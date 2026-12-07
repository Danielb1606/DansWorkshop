"""PoE Logout - one key that drops you out of Path of Exile instantly (Hardcore insurance).

Press the hotkey and every connection the Path of Exile client has open is reset, so the
server logs you out straight away (the Lutbot method). One keypress = one action: it never
clicks, types, reads your life or sends anything to the game. Needs administrator, which
it gets automatically when opened from Dan's Workshop.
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

__version__ = "1.0.0"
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

class MIB_TCPROW(ctypes.Structure):
    _fields_ = [("dwState", wintypes.DWORD), ("dwLocalAddr", wintypes.DWORD), ("dwLocalPort", wintypes.DWORD),
                ("dwRemoteAddr", wintypes.DWORD), ("dwRemotePort", wintypes.DWORD)]


if IS_WIN:
    _u32 = ctypes.windll.user32
    _iphlp = ctypes.windll.iphlpapi
    _iphlp.SetTcpEntry.argtypes = [ctypes.POINTER(MIB_TCPROW)]
    _iphlp.SetTcpEntry.restype = wintypes.DWORD
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]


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


def find_poe_pids() -> set:
    import psutil
    pids = set()
    for p in psutil.process_iter(["name"]):
        if lc.is_poe_process(p.info.get("name")):
            pids.add(p.pid)
    return pids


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


# ----------------------------------------------------------------------------- the window

class LogoutApp:
    def __init__(self):
        self.s = lc.merge_settings(load_json(SETTINGS, {}))
        self.pids: set = set()
        self.pids_lock = threading.Lock()
        self.events: "queue.Queue[str]" = queue.Queue()
        self.hook = None
        self.capturing = False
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
        self.hint_lbl = tk.Label(card, font=FS, fg=MUTED, bg=CARD, anchor="w", justify="left")
        self.hint_lbl.pack(fill="x", pady=(2, 10))
        self.toggle_btn = self.button(card, "", self.toggle, primary=True)
        self.toggle_btn.pack(anchor="w")

        # hotkey row
        row = tk.Frame(wrap, bg=BG)
        row.pack(fill="x", pady=(12, 0))
        tk.Label(row, text="Logout key", font=F, fg=MUTED, bg=BG, width=11, anchor="w").pack(side="left")
        self.key_lbl = tk.Label(row, font=FB, fg=GOLD_HI, bg=GOLD_BG, padx=10, pady=2)
        self.key_lbl.pack(side="left")
        self.change_btn = self.button(row, "Change", self.change_key)
        self.change_btn.pack(side="left", padx=(8, 0))

        # game row
        row2 = tk.Frame(wrap, bg=BG)
        row2.pack(fill="x", pady=(8, 0))
        tk.Label(row2, text="Game", font=F, fg=MUTED, bg=BG, width=11, anchor="w").pack(side="left")
        self.game_lbl = tk.Label(row2, font=F, bg=BG, anchor="w")
        self.game_lbl.pack(side="left")

        # options
        opts = tk.Frame(wrap, bg=BG)
        opts.pack(fill="x", pady=(10, 0))
        self.v_front = self.check(opts, "Only when Path of Exile is the window in front", "only_in_front")
        self.v_beep = self.check(opts, "Beep when it logs me out", "beep")
        self.v_top = self.check(opts, "Keep this window on top", "topmost",
                                after=lambda: r.attributes("-topmost", self.s["topmost"]))

        # last logout
        tk.Frame(wrap, bg=LINE, height=1).pack(fill="x", pady=(12, 8))
        self.last_lbl = tk.Label(wrap, text="No logouts yet this session.", font=FS, fg=MUTED, bg=BG,
                                 anchor="w", justify="left", wraplength=330)
        self.last_lbl.pack(fill="x")

        set_window_icon(r, RES / "logout.ico")
        self.refresh_game()
        self.apply_hook()
        self.render()
        r.after(150, self.poll_events)

    # -- little widgets
    def button(self, parent, text, cmd, primary=False):
        b = tk.Label(parent, text=text, font=FB, cursor="hand2", padx=12, pady=4,
                     fg="#1a1610" if primary else TEXT, bg=GOLD if primary else RAISED)
        b._primary = primary
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: b.configure(bg=GOLD_HI if b._primary else LINE))
        b.bind("<Leave>", lambda e: b.configure(bg=GOLD if b._primary else RAISED))
        return b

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

    def render(self):
        on = self.s["armed"] and self.hook is not None
        key = lc.hotkey_label(self.s["hotkey"])
        if self.capturing:
            self.state_lbl.configure(text="Press the key you want…", fg=GOLD_HI)
            self.hint_lbl.configure(text="Esc cancels.")
        elif on:
            self.state_lbl.configure(text="● ON", fg=GREEN)
            where = " while Path of Exile is in front" if self.s["only_in_front"] else ""
            self.hint_lbl.configure(text=f"Press {key}{where} to log out instantly.")
        else:
            self.state_lbl.configure(text="○ OFF", fg=MUTED)
            self.hint_lbl.configure(text="The logout key does nothing until you turn it on.")
        self.toggle_btn.configure(text="Turn off" if self.s["armed"] else "Turn on")
        self.toggle_btn._primary = not self.s["armed"]
        self.toggle_btn.configure(bg=GOLD if self.toggle_btn._primary else RAISED,
                                  fg="#1a1610" if self.toggle_btn._primary else TEXT)
        self.key_lbl.configure(text=key)

    def toggle(self):
        if self.capturing:
            return
        self.s["armed"] = not self.s["armed"]
        self.save()
        self.apply_hook()
        self.render()

    def apply_hook(self):
        import keyboard
        if self.hook is not None:
            try:
                keyboard.remove_hotkey(self.hook)
            except (KeyError, ValueError):
                pass
            self.hook = None
        if self.s["armed"] and not self.capturing:
            try:
                self.hook = keyboard.add_hotkey(self.s["hotkey"], self.on_key, suppress=False)
            except Exception:
                log_error("hotkey")
                self.s["hotkey"] = lc.DEFAULTS["hotkey"]
                self.hook = keyboard.add_hotkey(self.s["hotkey"], self.on_key, suppress=False)

    # -- the logout (runs on the keyboard thread, never waits for the window)
    def on_key(self):
        try:
            with self.pids_lock:
                pids = set(self.pids)
            if not pids:
                pids = find_poe_pids()
            if self.s["only_in_front"] and foreground_pid() not in pids:
                self.events.put(f"{time.strftime('%H:%M:%S')}  Ignored - Path of Exile wasn't the window in front")
                return
            cut, found, ms, code = cut_connections(pids)
            if cut and self.s["beep"]:
                beep()
            self.events.put(f"{time.strftime('%H:%M:%S')}  {lc.result_text(cut, found, ms, code)}")
        except Exception:
            log_error("logout")
            self.events.put("Logout failed - see poe_logout_data\\errors.txt")

    def poll_events(self):
        try:
            while True:
                self.last_lbl.configure(text=self.events.get_nowait(), fg=TEXT)
        except queue.Empty:
            pass
        self.root.after(150, self.poll_events)

    def refresh_game(self):
        """Every 2 s: is the game running? (keeps the logout key from having to look it up)"""
        try:
            pids = find_poe_pids()
            with self.pids_lock:
                self.pids = pids
            if pids:
                self.game_lbl.configure(text="Path of Exile is running", fg=GREEN)
            else:
                self.game_lbl.configure(text="Path of Exile isn't running", fg=MUTED)
        except Exception:
            log_error("refresh")
        self.root.after(2000, self.refresh_game)

    # -- change the key
    def change_key(self):
        if self.capturing:
            return
        self.capturing = True
        self.apply_hook()        # off while choosing
        self.render()

        def read():
            import keyboard
            try:
                h = keyboard.read_hotkey(suppress=False)
            except Exception:
                log_error("read key")
                h = ""
            self.root.after(0, lambda: self.key_chosen(h))
        threading.Thread(target=read, daemon=True).start()

    def key_chosen(self, h):
        h = lc.clean_hotkey(h)
        self.capturing = False
        if h:
            self.s["hotkey"] = h
            self.save()
        self.apply_hook()
        self.render()

    def close(self):
        try:
            self.s["geom"] = "+%d+%d" % (self.root.winfo_x(), self.root.winfo_y())
            self.save()
            import keyboard
            keyboard.unhook_all()
        except Exception:
            pass
        self.root.destroy()


def selftest(out: str) -> None:
    """For the build: check the packed exe has everything it needs (never cuts anything)."""
    res = {"ok": False}
    try:
        import keyboard  # noqa: F401
        import psutil  # noqa: F401
        row = MIB_TCPROW(*lc.tcp_row(lc.Conn(1, "ESTABLISHED", ("10.0.0.2", 50000), ("1.2.3.4", 6112))))
        res["row"] = [row.dwState, row.dwLocalAddr, row.dwLocalPort, row.dwRemoteAddr, row.dwRemotePort]
        res["poe_running"] = bool(find_poe_pids())
        res["tcp_table"] = len(psutil.net_connections(kind="tcp4"))
        res["icon"] = (RES / "logout.ico").is_file()
        res["ok"] = res["icon"] and row.dwRemotePort == 0xE017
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
        ctypes.windll.kernel32.CreateMutexW(None, False, "DansWorkshop.PoELogout")
        if ctypes.windll.kernel32.GetLastError() == 183:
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

"""PoE Logout - the parts that don't need Windows (fully tested in tests/test_logout.py).

Logout: Windows lets an administrator reset any TCP connection (SetTcpEntry with state
DELETE_TCB). Resetting every connection the Path of Exile client has open drops you to the
login screen at once - the Lutbot method. One keypress = one action.

Pause: a key (or mouse button / wheel) of your choice sends ONE Esc to the game - a 1:1
remap. After it fires, further presses are ignored for the lockout time (default 2 s) from
that press, so a panicked double-press can't unpause you.
"""
import copy
import socket
import struct
from typing import Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

DELETE_TCB = 12

# PoE 1 and PoE 2 both: PathOfExile.exe, PathOfExile_x64.exe, PathOfExileSteam.exe,
# PathOfExile_x64Steam.exe, PathOfExile_KG.exe, PathOfExile_x64EGS.exe ...
PROCESS_PREFIX = "pathofexile"

MODS = ("ctrl", "shift", "alt")
MOD_VKS = {0x10: "shift", 0xA0: "shift", 0xA1: "shift", 0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl",
           0x12: "alt", 0xA4: "alt", 0xA5: "alt"}
VK_ESC = 0x1B
BAD_VKS = {0x1B, 0x0D, 0x20, 0x5B, 0x5C}            # Esc, Enter, Space, Windows keys
BAD_MOUSE = {"left", "right"}                         # you need these to play

LOGOUT_DEFAULT = {"dev": "key", "vk": 0xC0, "mods": []}   # ` (Lutbot's default)
LOCKOUTS = [1.0, 1.5, 2.0, 3.0, 5.0]

MAX_KEYS = 6                     # per action

DEFAULTS = {
    "logout_keys": [LOGOUT_DEFAULT],
    "pause_keys": [],           # send Esc; none until you pick some
    "pause_lockout": 2.0,       # seconds the pause key stays quiet after a press
    "armed": True,              # both keys on when the app opens
    "only_in_front": True,      # logout key only while Path of Exile is the window in front
    "beep": True,               # short sound after a logout
    "topmost": False,
    "geom": "",
}


# ----------------------------------------------------------------------------- the game

class Conn(NamedTuple):
    pid: int
    status: str
    laddr: Tuple[str, int]
    raddr: Tuple[str, int]


def is_poe_process(name: Optional[str]) -> bool:
    return (name or "").lower().startswith(PROCESS_PREFIX)


def game_name(exe_paths: Iterable[str]) -> str:
    """Which game is running, from the exe paths ('' if none)."""
    found = set()
    for p in exe_paths:
        low = (p or "").replace("/", "\\").lower()
        found.add("Path of Exile 2" if ("path of exile 2" in low or "pathofexile2" in low) else "Path of Exile")
    if not found:
        return ""
    return " and ".join(sorted(found))


def ip_dword(ip: str) -> int:
    """IPv4 address as Windows wants it in MIB_TCPROW: network byte order read as a DWORD."""
    return struct.unpack("<I", socket.inet_aton(ip))[0]


def port_dword(port: int) -> int:
    """Port in network byte order in the low 16 bits (what htons gives)."""
    return struct.unpack("<H", struct.pack(">H", int(port)))[0]


def tcp_row(c: Conn) -> Tuple[int, int, int, int, int]:
    return (DELETE_TCB, ip_dword(c.laddr[0]), port_dword(c.laddr[1]),
            ip_dword(c.raddr[0]), port_dword(c.raddr[1]))


def pick(conns: Iterable[Conn], pids: Set[int]) -> List[Conn]:
    """The game's live connections: owned by a PoE process, established, with a remote end."""
    return [c for c in conns
            if c.pid in pids and c.raddr and c.raddr[0] and str(c.status).upper() == "ESTABLISHED"]


def result_text(cut: int, found: int, ms: float, failed_code: int = 0) -> str:
    if found == 0:
        return "Nothing to cut - Path of Exile isn't connected"
    if cut == 0:
        why = " - needs administrator" if failed_code in (5, 317) else f" (error {failed_code})"
        return f"Couldn't log out{why}"
    extra = f", {found - cut} failed" if cut < found else ""
    return f"Logged out in {ms:.0f} ms ({cut} connection{'s' if cut != 1 else ''} cut{extra})"


# ----------------------------------------------------------------------------- inputs

WM = {"keydown": (0x100, 0x104), "keyup": (0x101, 0x105)}
WM_MOUSE = {0x201: ("left", True), 0x202: ("left", False), 0x204: ("right", True), 0x205: ("right", False),
            0x207: ("middle", True), 0x208: ("middle", False)}
WM_XDOWN, WM_XUP, WM_WHEEL, WM_HWHEEL = 0x20B, 0x20C, 0x20A, 0x20E


def mouse_input(msg: int, mouse_data: int) -> Optional[Tuple[str, bool]]:
    """(button name, is_down) from a low-level mouse message; None for moves.
    Wheel notches count as a press with no release."""
    if msg in WM_MOUSE:
        return WM_MOUSE[msg]
    hi = (mouse_data >> 16) & 0xFFFF
    if msg in (WM_XDOWN, WM_XUP):
        name = {1: "x1", 2: "x2"}.get(hi)
        return (name, msg == WM_XDOWN) if name else None
    if msg in (WM_WHEEL, WM_HWHEEL):
        delta = hi - 0x10000 if hi & 0x8000 else hi
        if delta == 0:
            return None
        if msg == WM_WHEEL:
            return ("wheel_up" if delta > 0 else "wheel_down", True)
        return ("wheel_right" if delta > 0 else "wheel_left", True)
    return None


def make_binding(dev: str, code, mods: Iterable[str]) -> Dict:
    ms = sorted({m for m in mods if m in MODS}, key=MODS.index)
    if dev == "key":
        return {"dev": "key", "vk": int(code), "mods": ms}
    return {"dev": "mouse", "btn": str(code), "mods": ms}


def binding_problem(b: Optional[Dict]) -> str:
    """'' if the binding is usable, else why not."""
    if not isinstance(b, dict):
        return "nothing chosen"
    if b.get("dev") == "key":
        vk = b.get("vk")
        if not isinstance(vk, int) or not 0 < vk < 256:
            return "unknown key"
        if vk in MOD_VKS:
            return "Ctrl, Shift and Alt can only be used together with another key"
        if vk in BAD_VKS:
            return f"{key_name(vk)} can't be used"
        return ""
    if b.get("dev") == "mouse":
        btn = b.get("btn")
        if btn in BAD_MOUSE:
            return f"the {btn} mouse button can't be used - you need it to play"
        if btn not in MOUSE_NAMES:
            return "unknown mouse button"
        return ""
    return "nothing chosen"


def same_input(a: Optional[Dict], b: Optional[Dict]) -> bool:
    """Do two bindings use the same key/button (ignoring Ctrl/Shift/Alt)?"""
    if not a or not b or a.get("dev") != b.get("dev"):
        return False
    return a.get("vk") == b.get("vk") if a.get("dev") == "key" else a.get("btn") == b.get("btn")


def matches_any(bs, dev: str, code, held_mods: Set[str]) -> bool:
    return any(matches(b, dev, code, held_mods) for b in bs or [])


def add_binding(mine: List[Dict], b: Optional[Dict], other: List[Dict], other_name: str):
    """(new list, '') or (unchanged list, why not). Same key with different Ctrl/Shift/Alt counts as the same."""
    why = binding_problem(b)
    if not why and any(same_input(b, o) for o in other):
        why = f"that's already one of your {other_name} keys"
    if not why and any(same_input(b, o) for o in mine):
        why = "you already have that one"
    if not why and len(mine) >= MAX_KEYS:
        why = f"{MAX_KEYS} keys is the most"
    return (mine, why) if why else (list(mine) + [b], "")


def matches(b: Optional[Dict], dev: str, code, held_mods: Set[str]) -> bool:
    """Does this input fire the binding? A binding with no Ctrl/Shift/Alt fires whatever
    else is held (so holding Shift to stand still doesn't block your pause key)."""
    if not b or b.get("dev") != dev:
        return False
    if (b.get("vk") if dev == "key" else b.get("btn")) != code:
        return False
    return set(b.get("mods") or []) <= set(held_mods)


MOUSE_NAMES = {"middle": "Middle mouse button", "x1": "Mouse 4 (back side button)",
               "x2": "Mouse 5 (front side button)", "wheel_up": "Mouse wheel up",
               "wheel_down": "Mouse wheel down", "wheel_left": "Wheel tilt left",
               "wheel_right": "Wheel tilt right", "left": "Left click", "right": "Right click"}

_NAMES = {0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x14: "Caps Lock", 0x1B: "Esc",
          0x20: "Space", 0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x25: "Left",
          0x26: "Up", 0x27: "Right", 0x28: "Down", 0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete",
          0x5B: "Windows", 0x5C: "Windows", 0x5D: "Menu", 0x6A: "Num *", 0x6B: "Num +", 0x6D: "Num -",
          0x6E: "Num .", 0x6F: "Num /", 0x90: "Num Lock", 0x91: "Scroll Lock", 0xBA: ";", 0xBB: "=",
          0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
          0xA0: "Shift", 0xA1: "Shift", 0xA2: "Ctrl", 0xA3: "Ctrl", 0xA4: "Alt", 0xA5: "Alt",
          0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt"}


def key_name(vk: int) -> str:
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    if 0x60 <= vk <= 0x69:
        return f"Num {vk - 0x60}"
    return _NAMES.get(vk, f"Key {vk:#04x}")


def binding_label(b: Optional[Dict]) -> str:
    if not b:
        return "not set"
    if b.get("dev") == "key":
        main = key_name(int(b.get("vk", 0)))
        if main == "`":
            main = "` (backtick)"
    else:
        main = MOUSE_NAMES.get(b.get("btn"), str(b.get("btn")))
    return "+".join([m.title() for m in b.get("mods") or []] + [main])


class Gate:
    """Pause-key lockout: after a press goes through, every press for the next `seconds` is ignored.
    The lockout runs from the press that went through and is NOT restarted by ignored presses
    (Dan's rule): pause at 0 s with 3 s set -> presses until 3.0 s are ignored, the first press
    from 3.0 s on goes through."""

    def __init__(self, seconds: float = 2.0):
        self.seconds = float(seconds)
        self.last: Optional[float] = None       # time of the last press that went through

    def press(self, now: float) -> bool:
        if self.last is not None and now - self.last < self.seconds:
            return False
        self.last = now
        return True

    def reset(self) -> None:
        self.last = None


# ----------------------------------------------------------------------------- settings

_OLD_KEYS = {"`": 0xC0, "grave": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, ";": 0xBA, "'": 0xDE,
             ",": 0xBC, ".": 0xBE, "/": 0xBF, "\\": 0xDC, "tab": 0x09, "insert": 0x2D, "delete": 0x2E,
             "home": 0x24, "end": 0x23, "page up": 0x21, "page down": 0x22, "caps lock": 0x14}


def old_hotkey_to_binding(h) -> Optional[Dict]:
    """v1.0 stored the key as text like '`' or 'ctrl+q'."""
    if not isinstance(h, str) or not h.strip():
        return None
    parts = [p.strip().lower() for p in h.split("+")]
    mods, key = [p for p in parts[:-1] if p in MODS], parts[-1]
    vk = _OLD_KEYS.get(key)
    if vk is None and len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif vk is None and key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
    if vk is None:
        return None
    b = make_binding("key", vk, mods)
    return b if not binding_problem(b) else None


def merge_settings(saved) -> dict:
    s = copy.deepcopy(DEFAULTS)
    if not isinstance(saved, dict):
        return s
    for k in ("armed", "only_in_front", "beep", "topmost"):
        if isinstance(saved.get(k), bool):
            s[k] = saved[k]
    if isinstance(saved.get("geom"), str):
        s["geom"] = saved["geom"]
    lo = saved.get("pause_lockout")
    if isinstance(lo, (int, float)) and not isinstance(lo, bool) and 0.2 <= lo <= 10:
        s["pause_lockout"] = float(lo)
    def clean(lst):
        out = []
        for b in lst if isinstance(lst, list) else []:
            if isinstance(b, dict) and not binding_problem(b) and not any(same_input(b, o) for o in out):
                out.append(make_binding(b["dev"], b.get("vk") if b["dev"] == "key" else b.get("btn"),
                                        b.get("mods") or []))
        return out[:MAX_KEYS]

    if "logout_keys" in saved:
        s["logout_keys"] = clean(saved.get("logout_keys"))
    else:                                           # 1.0 ("hotkey" text) / 1.1 (single "logout_key")
        old = saved.get("logout_key") or old_hotkey_to_binding(saved.get("hotkey"))
        if old:
            s["logout_keys"] = clean([old]) or s["logout_keys"]
    pk = saved.get("pause_keys") if "pause_keys" in saved else [saved.get("pause_key")]
    s["pause_keys"] = [b for b in clean(pk) if not any(same_input(b, o) for o in s["logout_keys"])]
    return s


def next_lockout(cur: float) -> float:
    for v in LOCKOUTS:
        if v > cur + 1e-9:
            return v
    return LOCKOUTS[0]

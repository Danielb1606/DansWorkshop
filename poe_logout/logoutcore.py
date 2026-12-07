"""PoE Logout - the parts that don't need Windows (fully tested in tests/test_logout.py).

How the logout works: Windows lets an administrator reset any TCP connection
(SetTcpEntry with state DELETE_TCB). Resetting every connection the Path of Exile
client has open drops you to the login screen at once - the same thing the well-known
Lutbot macro does. One keypress = one action; nothing is sent to the game.
"""
import socket
import struct
from typing import Iterable, List, NamedTuple, Optional, Set, Tuple

DELETE_TCB = 12

# PathOfExile.exe, PathOfExile_x64.exe, PathOfExileSteam.exe, PathOfExile_x64Steam.exe,
# PathOfExile_KG.exe, PathOfExile_x64EGS.exe ... (PoE 2 uses the same names)
PROCESS_PREFIX = "pathofexile"

DEFAULTS = {
    "hotkey": "`",            # Lutbot's default; anything the keyboard library understands
    "armed": True,            # hotkey on when the app opens
    "only_in_front": True,    # ignore the key unless Path of Exile is the window in front
    "beep": True,             # short sound after a logout
    "topmost": False,
    "geom": "",
}

# keys that would be a bad logout key (Esc is the game menu / our "cancel")
BAD_KEYS = {"esc", "escape", "enter", "space", "left windows", "right windows"}


class Conn(NamedTuple):
    pid: int
    status: str
    laddr: Tuple[str, int]
    raddr: Tuple[str, int]


def is_poe_process(name: Optional[str]) -> bool:
    return (name or "").lower().startswith(PROCESS_PREFIX)


def ip_dword(ip: str) -> int:
    """IPv4 address as Windows wants it in MIB_TCPROW: network byte order read as a DWORD."""
    return struct.unpack("<I", socket.inet_aton(ip))[0]


def port_dword(port: int) -> int:
    """Port in network byte order in the low 16 bits (what htons gives)."""
    return struct.unpack("<H", struct.pack(">H", int(port)))[0]


def tcp_row(c: Conn) -> Tuple[int, int, int, int, int]:
    """(state, local addr, local port, remote addr, remote port) for SetTcpEntry."""
    return (DELETE_TCB, ip_dword(c.laddr[0]), port_dword(c.laddr[1]),
            ip_dword(c.raddr[0]), port_dword(c.raddr[1]))


def pick(conns: Iterable[Conn], pids: Set[int]) -> List[Conn]:
    """The game's live connections: owned by a PoE process, established, with a remote end."""
    out = []
    for c in conns:
        if c.pid in pids and c.raddr and c.raddr[0] and str(c.status).upper() == "ESTABLISHED":
            out.append(c)
    return out


def clean_hotkey(h: Optional[str]) -> str:
    """Normalise what keyboard.read_hotkey gives; '' if it's not usable as a logout key."""
    h = (h or "").strip().lower()
    if not h or h in BAD_KEYS:
        return ""
    return h


def hotkey_label(h: str) -> str:
    if not h:
        return "none"
    names = {"`": "` (backtick)", "grave": "` (backtick)"}
    return "+".join(names.get(p, p.upper() if len(p) <= 3 else p.title()) for p in h.split("+"))


def merge_settings(saved) -> dict:
    s = dict(DEFAULTS)
    if isinstance(saved, dict):
        for k, v in saved.items():
            if k in DEFAULTS and type(v) is type(DEFAULTS[k]):
                s[k] = v
    if not clean_hotkey(s["hotkey"]):
        s["hotkey"] = DEFAULTS["hotkey"]
    return s


def result_text(cut: int, found: int, ms: float, failed_code: int = 0) -> str:
    if found == 0:
        return "Nothing to cut - Path of Exile isn't connected"
    if cut == 0:
        why = " - needs administrator" if failed_code in (5, 317) else f" (error {failed_code})"
        return f"Couldn't log out{why}"
    extra = f", {found - cut} failed" if cut < found else ""
    return f"Logged out in {ms:.0f} ms ({cut} connection{'s' if cut != 1 else ''} cut{extra})"

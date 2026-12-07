"""Checks for PoE Logout's core (no Windows needed): python poe_logout/tests/test_logout.py"""
import socket
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import logoutcore as lc  # noqa: E402

ok = 0


def check(cond, what):
    global ok
    if not cond:
        raise SystemExit(f"FAILED: {what}")
    ok += 1


# game process names (PoE 1 and 2, standalone / Steam / Kakao / Epic)
for n in ["PathOfExile.exe", "PathOfExile_x64.exe", "PathOfExileSteam.exe", "PathOfExile_x64Steam.exe",
          "PathOfExile_KG.exe", "PathOfExile_x64EGS.exe", "pathofexile.exe"]:
    check(lc.is_poe_process(n), f"poe name {n}")
for n in ["PoEFlip.exe", "PoELogout.exe", "explorer.exe", None, ""]:
    check(not lc.is_poe_process(n), f"not poe {n}")

# MIB_TCPROW values must match what Windows expects (network byte order)
check(lc.ip_dword("1.2.3.4") == 0x04030201, "ip byte order")
check(lc.ip_dword("1.2.3.4") == struct.unpack("<I", socket.inet_aton("1.2.3.4"))[0], "ip like inet_aton")
check(lc.port_dword(6112) == 0xE017 == socket.htons(6112) if sys.byteorder == "little" else True, "port = htons")
row = lc.tcp_row(lc.Conn(7, "ESTABLISHED", ("192.168.1.5", 51000), ("159.122.0.1", 6112)))
check(row[0] == lc.DELETE_TCB == 12, "state delete")
check(row[2] == lc.port_dword(51000) and row[4] == lc.port_dword(6112), "ports")

# only the game's established connections
conns = [lc.Conn(7, "ESTABLISHED", ("10.0.0.2", 1), ("1.1.1.1", 6112)),
         lc.Conn(7, "TIME_WAIT", ("10.0.0.2", 2), ("1.1.1.1", 6112)),
         lc.Conn(7, "ESTABLISHED", ("10.0.0.2", 3), ()),
         lc.Conn(9, "ESTABLISHED", ("10.0.0.2", 4), ("2.2.2.2", 443)),
         lc.Conn(8, "ESTABLISHED", ("10.0.0.2", 5), ("3.3.3.3", 6112))]
picked = lc.pick(conns, {7, 8})
check([c.laddr[1] for c in picked] == [1, 5], "pick game connections only")

# hotkeys
check(lc.clean_hotkey(" Ctrl+Q ") == "ctrl+q", "clean hotkey")
check(lc.clean_hotkey("esc") == "" and lc.clean_hotkey("") == "" and lc.clean_hotkey(None) == "", "bad keys")
check(lc.hotkey_label("`") == "` (backtick)", "backtick label")
check(lc.hotkey_label("ctrl+q") == "Ctrl+Q" or lc.hotkey_label("ctrl+q") == "CTRL+Q", "combo label")
check(lc.hotkey_label("f1") == "F1", "f-key label")

# settings
s = lc.merge_settings({"hotkey": "esc", "beep": "yes", "armed": False, "junk": 1})
check(s["hotkey"] == "`" and s["beep"] is True and s["armed"] is False and "junk" not in s, "settings merge")
check(lc.merge_settings(None) == lc.DEFAULTS, "defaults")

# messages
check("isn't connected" in lc.result_text(0, 0, 1), "nothing to cut")
check("administrator" in lc.result_text(0, 2, 1, 5), "needs admin")
check(lc.result_text(2, 2, 3.2).startswith("Logged out in 3 ms (2 connections cut"), "success text")

print(f"all {ok} checks passed")

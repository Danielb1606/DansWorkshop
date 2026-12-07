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

# which game
check(lc.game_name([r"C:\Program Files (x86)\Grinding Gear Games\Path of Exile 2\PathOfExile.exe"]) == "Path of Exile 2", "poe2 standalone")
check(lc.game_name([r"D:\Steam\steamapps\common\Path of Exile 2\PathOfExileSteam.exe"]) == "Path of Exile 2", "poe2 steam")
check(lc.game_name([r"C:\Program Files (x86)\Grinding Gear Games\Path of Exile\PathOfExile.exe"]) == "Path of Exile", "poe1")
check(lc.game_name([]) == "", "no game")
check(lc.game_name(["x/Path of Exile/a.exe", "y/Path of Exile 2/b.exe"]) == "Path of Exile and Path of Exile 2", "both")

# mouse messages
check(lc.mouse_input(0x20B, 1 << 16) == ("x1", True) and lc.mouse_input(0x20C, 2 << 16) == ("x2", False), "side buttons")
check(lc.mouse_input(0x20A, 120 << 16) == ("wheel_up", True), "wheel up")
check(lc.mouse_input(0x20A, (0x10000 - 120) << 16) == ("wheel_down", True), "wheel down")
check(lc.mouse_input(0x20E, 120 << 16) == ("wheel_right", True), "tilt")
check(lc.mouse_input(0x207, 0) == ("middle", True) and lc.mouse_input(0x201, 0) == ("left", True), "buttons")
check(lc.mouse_input(0x200, 0) is None and lc.mouse_input(0x20A, 0) is None, "moves / zero wheel")

# bindings
x1 = lc.make_binding("mouse", "x1", [])
wheel = lc.make_binding("mouse", "wheel_down", ["shift"])
q = lc.make_binding("key", 0x51, ["alt", "ctrl", "bogus"])
check(q["mods"] == ["ctrl", "alt"], "mods ordered + cleaned")
check(lc.binding_problem(x1) == "" and lc.binding_problem(wheel) == "" and lc.binding_problem(q) == "", "good bindings")
check(lc.binding_problem(lc.make_binding("mouse", "left", [])) != "", "no left click")
check(lc.binding_problem(lc.make_binding("mouse", "right", [])) != "", "no right click")
check(lc.binding_problem(lc.make_binding("key", 0x1B, [])) != "", "no esc")
check(lc.binding_problem(lc.make_binding("key", 0xA0, [])) != "", "no bare shift")
check(lc.binding_problem(None) != "", "none")
check(lc.matches(x1, "mouse", "x1", set()) and lc.matches(x1, "mouse", "x1", {"shift"}), "no-mod binding ignores held shift")
check(not lc.matches(x1, "mouse", "x2", set()) and not lc.matches(x1, "key", "x1", set()), "other inputs")
check(lc.matches(wheel, "mouse", "wheel_down", {"shift"}) and not lc.matches(wheel, "mouse", "wheel_down", set()), "mod needed")
check(not lc.matches(None, "key", 0x51, set()), "unset never matches")
check(lc.same_input(q, lc.make_binding("key", 0x51, [])) and not lc.same_input(q, x1), "same input")
check(lc.binding_label(lc.LOGOUT_DEFAULT) == "` (backtick)", "backtick label")
check(lc.binding_label(q) == "Ctrl+Alt+Q", "combo label")
check(lc.binding_label(x1).startswith("Mouse 4"), "mouse label")
check(lc.binding_label(lc.make_binding("key", 0x70, [])) == "F1" and lc.binding_label(None) == "not set", "f1 / unset")

# double-press protection: lockout counts from the press that went through, never restarted
g = lc.Gate(3.0)
check(g.press(10.0), "first press pauses")
check(not g.press(11.5), "press 1.5 s in is ignored")
check(not g.press(12.9), "still inside the 3 s")
check(g.press(13.0), "exactly 3 s after the pause goes through (not pushed back by the 11.5 s press)")
check(not g.press(13.4), "new lockout from 13.0")
g.reset()
check(g.press(13.5), "reset")
check(lc.next_lockout(2.0) == 3.0 and lc.next_lockout(5.0) == 1.0, "lockout cycle")

# lists of keys
wu, wd = lc.make_binding("mouse", "wheel_up", []), lc.make_binding("mouse", "wheel_down", [])
check(lc.matches_any([wu, wd], "mouse", "wheel_down", set()) and not lc.matches_any([wu], "mouse", "x2", set()), "any of")
check(not lc.matches_any([], "mouse", "x1", set()), "empty list")
lst, why = lc.add_binding([wu], wd, [lc.LOGOUT_DEFAULT], "logout")
check(lst == [wu, wd] and why == "", "add second pause key")
lst, why = lc.add_binding([wu], lc.make_binding("mouse", "wheel_up", ["ctrl"]), [], "logout")
check(lst == [wu] and "already" in why, "no duplicates")
lst, why = lc.add_binding([], lc.make_binding("key", 0xC0, []), [lc.LOGOUT_DEFAULT], "logout")
check(lst == [] and "logout" in why, "not in both lists")
lst, why = lc.add_binding([], lc.make_binding("mouse", "left", []), [], "logout")
check(lst == [] and why, "bad key not added")
full = [lc.make_binding("key", 0x70 + i, []) for i in range(lc.MAX_KEYS)]
check(lc.add_binding(full, x1, [], "logout")[1] != "", "max keys")

# settings (1.0 text hotkey, 1.1 single keys, 1.2 lists)
s = lc.merge_settings({"hotkey": "f2", "beep": "yes", "armed": False, "junk": 1})
check(s["logout_keys"] == [{"dev": "key", "vk": 0x71, "mods": []}] and s["beep"] is True and s["armed"] is False
      and "junk" not in s and s["pause_keys"] == [], "1.0 settings")
check(lc.merge_settings({"hotkey": "`"})["logout_keys"] == [lc.LOGOUT_DEFAULT], "1.0 backtick")
check(lc.merge_settings({"hotkey": "ctrl+q"})["logout_keys"] == [{"dev": "key", "vk": 0x51, "mods": ["ctrl"]}], "1.0 combo")
check(lc.merge_settings({"hotkey": "esc"})["logout_keys"] == [lc.LOGOUT_DEFAULT], "1.0 bad key")
s = lc.merge_settings({"logout_key": lc.make_binding("key", 0x46, []), "pause_key": x1, "pause_lockout": 3})
check(s["logout_keys"] == [lc.make_binding("key", 0x46, [])] and s["pause_keys"] == [x1]
      and s["pause_lockout"] == 3.0, "1.1 settings")
s = lc.merge_settings({"logout_keys": [lc.LOGOUT_DEFAULT, x1], "pause_keys": [wu, wd, x1, wu, {"dev": "mouse", "btn": "left"}]})
check(s["logout_keys"] == [lc.LOGOUT_DEFAULT, x1] and s["pause_keys"] == [wu, wd], "1.2 lists cleaned")
check(lc.merge_settings({"logout_keys": []})["logout_keys"] == [], "can have no logout key")
check(lc.merge_settings({"pause_lockout": 99})["pause_lockout"] == 2.0, "silly lockout")
d = lc.merge_settings(None)
d["logout_keys"].append(x1)
check(lc.DEFAULTS["logout_keys"] == [lc.LOGOUT_DEFAULT] and lc.merge_settings(None) == lc.DEFAULTS, "defaults copied")

# messages
check("isn't connected" in lc.result_text(0, 0, 1), "nothing to cut")
check("administrator" in lc.result_text(0, 2, 1, 5), "needs admin")
check(lc.result_text(2, 2, 3.2).startswith("Logged out in 3 ms (2 connections cut"), "success text")

print(f"all {ok} checks passed")

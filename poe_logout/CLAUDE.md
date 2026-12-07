# PoE Logout - notes for Claude

Read this before changing anything. Keep it up to date in the same commit as the change.

## What it is
A one-key instant logout for Path of Exile (Dan plays Hardcore - currently Hardcore Covens). Python 3.12 +
Tkinter, one-file PyInstaller exe `PoELogout.exe` built with `--uac-admin`, shown in Dan's Workshop as the
`poe-logout` tile (installed from this repo's releases). Dan wanted to make his own rather than download one.
More features will be added later (Dan will describe them) - it's meant to become his PoE helper program.

**One keypress = one action.** The logout resets the game's TCP connections (the Lutbot method), which GGG
treats like Alt+F4. Dan's rule / GGG's rule: never add anything that presses keys, clicks, types, or
triggers by itself (e.g. auto-logout on low life) - that's automation and bannable. Esc + click on "Exit"
was rejected for the same reason (two inputs) and because it's slower and depends on the screen.

## How it works
- `logoutcore.py` (no Windows needed, fully tested): PoE process names (prefix `pathofexile`, covers
  standalone/Steam/Kakao/Epic, PoE 1 and 2), MIB_TCPROW values (network byte order), picking the game's
  ESTABLISHED IPv4 connections, hotkey cleaning/labels, settings merge, result messages.
- `logout.py`: the window and the hook. The `keyboard` library's global hook (not suppressed) calls
  `on_key` on its own thread: it uses the cached PoE PIDs (refreshed every 2 s by the window), optionally
  checks PoE is the foreground window, lists TCP connections with psutil and calls
  `iphlpapi.SetTcpEntry(DELETE_TCB)` on each. It never waits for the window; results go through a queue.
- Needs administrator (SetTcpEntry error 5/317 otherwise). The Workshop launches everything elevated; on its
  own the exe asks for UAC. A red banner shows when it isn't elevated.
- Settings next to the exe in `poe_logout_data/settings.json` (hotkey, armed, only_in_front, beep, topmost,
  geom); errors in `poe_logout_data/errors.txt`. Portable.
- Single instance (mutex `DansWorkshop.PoELogout`); a second launch brings the first to the front.
- Default key ` (backtick, Lutbot's default). Change = press any key/combo; Esc cancels; Esc/Enter/Space/Win
  aren't allowed as the logout key.
- Icon: `logout.ico` (red life globe with "PoE" inside a power-symbol ring, "LOGOUT" underneath, gold-edged
  dark tile like PoE Flip). Drawn by `make_icon.py`, which also writes the tile picture
  `assets/app_poe-logout.png`. Window icons via WM_SETICON (never iconphoto).
- `--selftest <out.json>`: used by the build to check the packed exe (never cuts anything).

## Limits (tell Dan if relevant)
- Can't save you if the connection is already frozen (the server never hears the reset).
- IPv4 only (SetTcpEntry has no IPv6 version); PoE uses IPv4.
- Mouse buttons can't be the key yet (`keyboard` is keyboard-only).

## Releasing
Bump `__version__` in `poe_logout/logout.py`, push to main. `.github/workflows/logout.yml` runs the checks,
builds, runs the self-test, then publishes `PoELogout.exe` as release `logout-v<version>` (make_latest false).
Run `python poe_logout/tests/test_logout.py` first.

## History
- 1.0.0 - first version: on/off, choose the key, only-when-PoE-is-in-front, beep, keep on top, last result.

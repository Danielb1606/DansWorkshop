# PoE Logout - notes for Claude

Read this before changing anything. Keep it up to date in the same commit as the change.

## What it is
Hardcore insurance for Path of Exile 1 AND 2 (Dan plays Hardcore - currently Hardcore Covens; it must work
for both games): an instant-logout key and a panic-proof pause key. Python 3.12 +
Tkinter, one-file PyInstaller exe `PoELogout.exe` built with `--uac-admin`, shown in Dan's Workshop as the
`poe-logout` tile (installed from this repo's releases). Dan wanted to make his own rather than download one.
More features will be added later (Dan will describe them) - it's meant to become his PoE helper program.

**One keypress = one action.** The logout resets the game's TCP connections (the Lutbot method), which GGG
treats like Alt+F4. The pause key sends exactly ONE Esc (a 1:1 remap, Dan's request). GGG's rule: never add
anything that sends more than one input per press, clicks, types, or triggers by itself (e.g. auto-logout on
low life) - that's automation and bannable. Esc + click on "Exit" was rejected for the same reason (two
inputs) and because it's slower and depends on the screen. Esc closes an open panel before it pauses; we
can't send a second Esc for that.

## How it works
- `logoutcore.py` (no Windows needed, fully tested): PoE process names (prefix `pathofexile`, covers
  standalone/Steam/Kakao/Epic, PoE 1 and 2), `game_name()` (PoE 2 = "Path of Exile 2" in the exe path),
  MIB_TCPROW values (network byte order), picking ESTABLISHED IPv4 connections, low-level mouse messages
  (`mouse_input`: middle, x1/x2 side buttons, wheel up/down, tilt), bindings, `Gate` (lockout), settings merge
  (also converts 1.0's text `hotkey` and 1.1's single `logout_key`/`pause_key`), messages.
- Bindings: `{"dev": "key", "vk": <virtual key>, "mods": [...]}` or `{"dev": "mouse", "btn": "x1"|..., "mods": [...]}`.
  Each action has a LIST of bindings (Dan's request, 1.2: e.g. wheel up AND wheel down both pause), up to
  MAX_KEYS (6), shown as removable chips with "+ Add a key". `add_binding` refuses duplicates and a key that's
  already on the other action. All pause keys share ONE `Gate`, so a wheel flick (many notches) = one pause.
  A binding with no Ctrl/Shift/Alt fires whatever else is held (Shift to stand still mustn't block it).
  Not allowed: left/right click, Esc, Enter, Space, Windows, a bare modifier, the same key for both.
- `logout.py`: the window + `Hooks` (WH_KEYBOARD_LL + WH_MOUSE_LL on their own thread with a message loop;
  the `keyboard` library was dropped in 1.1 - it can't do mouse or per-event swallowing). Callbacks only
  decide swallow/pass and queue work; a worker thread cuts connections / sends Esc (Windows drops slow hooks).
  Injected input and our own Esc (dwExtraInfo tag "POEL") are ignored. Auto-repeat while held isn't a new press.
- Logout key: passes through to the game; only while PoE is in front (setting `only_in_front`, default on).
- Pause key (Dan's choices): sends one Esc via SendInput (scan code 0x01) and is SWALLOWED - but only while PoE
  is the window in front (elsewhere it behaves normally). Unpausing = press it again (option 1 of 3; Dan chose
  it over "pause only" and screen-reading). Double-press protection: `Gate` - after a press goes through, presses
  are ignored for `pause_lockout` s (default 2, cycles 1/1.5/2/3/5) counted from THAT press. Ignored presses
  never restart or extend it (Dan's rule, 1.2.1 - 1.1/1.2 restarted it on every press). Logout and pause have no lockout between them (Dan's choice).
- Needs administrator (SetTcpEntry error 5/317 otherwise). The Workshop launches everything elevated; on its
  own the exe asks for UAC. A red banner shows when it isn't elevated.
- Settings next to the exe in `poe_logout_data/settings.json` (logout_keys, pause_keys, pause_lockout, armed,
  only_in_front, beep, topmost, geom); errors in `poe_logout_data/errors.txt`. Portable.
- Single instance (mutex `DansWorkshop.PoELogout`); a second launch brings the first to the front.
- Default logout key ` (backtick, Lutbot's default); no pause keys until added. "+ Add a key" = press a key,
  combo, middle/side button or wheel; Esc or Cancel stops. ✕ removes one.
- Icon: `logout.ico` (red life globe with "PoE" inside a power-symbol ring, "LOGOUT" underneath, gold-edged
  dark tile like PoE Flip). Drawn by `make_icon.py`, which also writes the tile picture
  `assets/app_poe-logout.png`. Window icons via WM_SETICON (never iconphoto).
- `--selftest <out.json>`: used by the build to check the packed exe (never cuts anything).

## Limits (tell Dan if relevant)
- Can't save you if the connection is already frozen (the server never hears the reset).
- IPv4 only (SetTcpEntry has no IPv6 version); PoE uses IPv4.
- The app can't see whether the game is paused; it only counts presses.

## Releasing
Bump `__version__` in `poe_logout/logout.py`, push to main. `.github/workflows/logout.yml` runs the checks,
builds, runs the self-test, then publishes `PoELogout.exe` as release `logout-v<version>` (make_latest false).
Run `python poe_logout/tests/test_logout.py` first.

## History
- 1.2.1 - lockout runs exactly from the pause press; presses during it no longer extend it.
- 1.2.0 - several keys per action (e.g. wheel up + wheel down both pause), shared double-press protection.
- 1.1.0 - pause key (one Esc, swallowed, 2 s double-press protection); mouse buttons and wheel can be bound;
  own Windows hooks instead of the keyboard library; shows PoE 1 / PoE 2.
- 1.0.0 - first version: on/off, choose the key, only-when-PoE-is-in-front, beep, keep on top, last result.

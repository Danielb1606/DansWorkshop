# Dan's Workshop - notes for Claude

Read this before changing anything. Keep it up to date in the same commit as the change.

## What it is
A Steam-style launcher hub for Dan's own apps (Windows, Python 3.12 + Tkinter + Pillow, PyInstaller
**one-folder** build, built with `--uac-admin`). Apps stay completely separate programs; the hub installs,
opens, shows and updates them. Owner: GitHub `Danielb1606`. Repo: `Danielb1606/DansWorkshop`.

## Folder layout (portable - everything in one folder, default `C:\Users\Dan\Dan's Workshop`)
    Dan's Workshop.exe, _internal\          the hub (never edit _internal)
    apps\<App folder>\                     each app with its saved data
    workshop_data\settings.json            hub settings (accent, after_launch, name, task_path...)
    workshop_data\state.json               per-app state (version, ver_key, last_opened, recapture, custom_art), custom apps
    workshop_data\activity.json            opened/updated log (no play-time tracking - Dan asked for dates/times only)
    workshop_data\art\<app id>.png         card pictures (auto-captured from the app's window)

## Apps (workshop/core.py BUILTIN)
- **Poker Trainer** (`poker-trainer`): Neutralino 6.9 app, `Poker Trainer Dev.exe` + `resources.neu`.
  Exe name must never change. Version is read from neutralino.config.json inside resources.neu (asar).
  Updates: `https://danielb1606.github.io/PokerTrainer/win/update.json` (sha256 checked); the app also
  self-updates. Profiles/settings are in browser localStorage: the hub launches it with
  `WEBVIEW2_USER_DATA_FOLDER=apps\Poker Trainer\profile` so they live in the app folder (portable).
  Imported from `Desktop\Poker Trainer`, skipping `overlay misses` (Dan chose to leave screenshots behind);
  the old AppData profile `%APPDATA%\Poker Trainer Dev.exe` is copied into `profile\`.
- **Daniels Macro Recorder** (`daniels-assignment` - id kept from its old name so state/picture/history carry over):
  one-file PyInstaller exe `DanielsMacroRecorder.exe` from `Danielb1606/DanielsMacroRecorder` releases; self-updates.
  Renamed in 2.0.0 from Daniels Assignment (`apps\Daniels Assignment\DanielsAssignment.exe`, repo DanielsAssignment):
  `old_names` / `old_assets` on the AppDef; `migrate_renamed_apps()` (first_steps) moves the folder and renames the
  exe when the app isn't running (in a background thread); until then AppDef.dir / exe_path fall back to the old
  folder / exe. If both folders exist, missing items (exe, data) are moved in; anything in both stays and is reported. Releases from
  2.0.0 carry both DanielsMacroRecorder.exe and DanielsAssignment.exe (old self-updaters look for the old name).
  Installed version is found by matching the exe size to release asset sizes (new or old asset name).
  Imported from `Desktop\GamingProgram` (old exe name renamed on import).
- **Deadlock Auto Config** (`deadlock-config`, kind `script`): Dan's PowerShell tool (from an Oct 2026 chat) that
  re-applies his Deadlock settings and mods after patches: patch-safe merges into gameinfo.gi and video.txt
  (video.txt lives in Steam\userdata\<id>\1422450\local\cfg), mods/ copied to game\citadel\Addons as pakNN_dir.vpk.
  Imported from Desktop\Deadlock config files\Deadlock Auto Config (scripts\, files\, patches\, mods\, backups\).
  Main button = Apply Deadlock Settings.bat; menu: Save My Current In-Game Settings, Change Aspect Ratio,
  Open mods folder. .bat files run in their own console (they pause at the end). No repo, no updates.
- **Obsidian** (`obsidian`, kind `external`): Dan's notes. Linked, NOT copied (it has its own installer and
  updater); found at %LOCALAPPDATA%\Programs\Obsidian\Obsidian.exe (hidden if not installed). Launched as the
  normal user via explorer.exe (admin breaks obsidian:// links / drag-drop). Vaults read from
  %APPDATA%\obsidian\obsidian.json; card menu: Open vault, Play opens… (state `vault`). No updates row.
- Notes: vaults can be moved into `Dan's Workshop\notes\<vault>` (copy, verify, then Obsidian's vault list
  is switched; original left as backup; warns for OneDrive/Dropbox/Obsidian Sync/git). Stored as `workshop:<name>`
  so it survives moving PC; on start / when Obsidian closes, Workshop vaults are added to obsidian.json if
  missing. When Obsidian closes, changed vaults are zipped to `backups\Obsidian\<vault>\` (keep 20); Restore
  keeps the current version renamed "before restore". Install Obsidian button downloads the latest installer
  from obsidianmd/obsidian-releases and runs it as the normal user.
- **PoE Flip** (`poe-flip`, kind `github-exe`): Dan's Path of Exile currency-flip helper. Source lives in THIS repo
  under `poe_flip/` (its own notes: `poe_flip/CLAUDE.md`), built by `.github/workflows/flip.yml` and released as
  `flip-v<version>` with asset `PoEFlip.exe`, never marked "latest". `tag_version()` strips the `flip-` prefix.
  No import source, so its Install button downloads the newest release straight into `apps\PoE Flip\`.
  (A stopgap HTML calculator from the same chat may sit in `apps\PoE Flip Calculator\`; it's not a tile.)
- **PoE Logout** (`poe-logout`, kind `github-exe`): Dan's instant-logout + panic-proof pause key for PoE 1 and 2 (Hardcore).
  Source in THIS repo under `poe_logout/` (notes: `poe_logout/CLAUDE.md`), built by `.github/workflows/logout.yml`,
  released as `logout-v<version>` with asset `PoELogout.exe`, never "latest". Installs from its releases like PoE Flip.
  Will grow into Dan's PoE helper (more features to come).
- **PoE Stash Sorter** (`poe-stash-sorter`, kind `github-exe`): tidies one PoE2 stash tab in place, grouped by item
  type (reads types via the stash search). Source in its OWN repo `Danielb1606/PoEStashSorter` (notes: its CLAUDE.md;
  Dan keeps a clone in `apps\PoE Stash Sorter\source\`), released as `v<version>` with asset `PoEStashSorter.exe`.
  Tile picture = its D1 icon (`assets/app_poe-stash-sorter.png`, copied from that repo).
- Custom apps: "Add an app" copies the exe's folder into apps\ (kind `custom`, no updates).

## Behaviour decisions (from Dan)
- Graphite and gold look (Steam-like library), toolbox icon, 4 rail pages: Library, Updates, Activity, Settings.
- Library is always 3 x 2 tiles visible (Dan's rule): tiles size to fit both width and height, and after a
  resize the window snaps to the shape that fits 3 x 2 exactly (keeps whichever side you dragged most; not when
  maximised). All tiles the same height (one-line description with …). Slim scrollbar, nearly invisible until
  the mouse is over the tiles, for more than 6.
- Card art = screenshot of the app's main window, taken automatically when it's in front for ~4 s,
  retaken after updates; "Change picture" on the card menu.
- Everything runs as administrator. A scheduled task (`Dan's Workshop`, RunLevel Highest, Priority 4) +
  Desktop shortcut (`schtasks /run`) skip the UAC prompt; set up automatically on first elevated run and
  re-done if the folder moves (settings.task_path).
- No-prompt shortcuts (1.6.1): `assets/shortcuts.ps1` (C# via Add-Type: IShellLink + IPropertyStore) makes the
  Desktop shortcut and REPAIRS every .lnk in Desktop / taskbar pins / Start menu that opens the Workshop -
  directly (that's what caused the UAC prompt: Dan pinned the running window, which pinned the exe) or via the
  task - so it runs `schtasks /run /tn "Dan's Workshop"` and carries the taskbar ID `core.AUMID`. The window
  gets the same ID plus RelaunchCommand/Icon/DisplayName (`set_relaunch`), so pinning the running window pins
  the task and window + pin share ONE taskbar button. Repair runs when `ICON_REV` changes (now 5); output in
  workshop_data\shortcuts.log. The build tests the script on Windows before releasing.
- "Check for updates" button checks every app + the hub. Hub self-update: zip download + extract to
  workshop_data\update\new, then that NEW exe is started with `--install-update <old pid> <base>`: it waits for
  the old one to exit, swaps exe + _internal (keeps .old), starts the Workshop with `--updated`, and rolls back
  if it doesn't write `update\started.flag` in 45 s. (1.0-1.3.1 used a swap.cmd whose wait loop failed when
  detached - updates from those versions never installed; Dan had to extract 1.3.2 by hand once.)
- Messages (1.6.0, Dan picked "option C"): banners FLOAT over the top-right of the tiles (placed on the scroll
  area, 64% wide, max 4) so the tiles never shrink; nothing is packed above the grid. `say(text, tone, key)`:
  a newer message with the same key (app id / "check" / "hub") replaces the older; tone "good" ("done")
  fades after 6-15 s; "ready to install", progress and errors stay until closed or replaced.
- GitHub checks (1.6.2): without signing in GitHub allows 60 API calls/hour per internet connection; Dan hit it
  ("Couldn't reach GitHub"). Now each repo is asked ONCE per check (hub + PoE Flip + PoE Logout share this repo;
  `hub_latest` reads the newest release with DansWorkshop.zip from that list - no /releases/latest call), and
  `github_get` saves answers + ETags in workshop_data\github_cache.json: unchanged answers (304) cost nothing,
  and when GitHub refuses or is unreachable the saved answer is used. Limit with nothing saved -> message
  says so with the time it resets (X-RateLimit-Reset), not "check your internet".
- "Request a change" (card menu) copies a brief pointing at the app's repo CLAUDE.md and opens claude.ai.
- Lightweight: no background work except a 3 s process check; nothing runs when idle.

## Working with Dan
- Before bigger changes, show suggestions/examples to pick between. Small fixes: just do them and mention after.
- Speed matters: push and reply without waiting for the GitHub build; screenshots only for new screens.
- Never delete whole repos.

## Releasing
Bump `__version__` in workshop/core.py and push to main. The workflow tests, builds and publishes
`DansWorkshop.zip`; the commit message becomes the release notes (write it for Dan, plain English).
Run `python tests/test_core.py` first.

## History
- 1.8.0 - Daniels Assignment is now Daniels Macro Recorder: folder + exe renamed on start (data kept), new repo.
- 1.7.1 - Library and Updates page always agree (`core.update_ready`); an exe that matched no release is looked up
  again instead of being remembered as unknown (the main screen said "up to date" while Updates offered 0.4.0).
- 1.7.0 - PoE Stash Sorter tile.
- 1.6.2 - fewer GitHub calls, remembered answers, honest message when GitHub's hourly limit is reached.
- 1.6.1 - fixes the admin prompt from a taskbar pin that opened the exe; pins of the window now use the no-prompt task.
- 1.6.0 - messages float over the tiles instead of squeezing them; done messages fade; one message per app.
- 1.5.1 - PoE Logout tile description mentions the pause key.
- 1.5.0 - PoE Logout tile (red "PoE" power-button icon).
- 1.4.0 - PoE Flip tile; github-exe apps without an import source install straight from their releases
  (Install button); release tags may carry a name prefix (flip-v1.0.0).
- 1.0.0 - first version.
- 1.3.8 - app updates use their own temp names (.workshop-new.exe) so they never collide with Daniels Assignment's self-updater (.new.exe), skip if the app already updated itself, retry locked files, restore on failure.
- 1.3.7 - Rename… and Change picture… at the top of every tile's ⋯ menu (state apps[id].name; empty = default);
  square custom pictures show whole like icons; 'Use its own picture again' resets.
- 1.3.6 - icon = design B: gold toolbox on a dark tile with a gold edge, NO glow (Dan's pick); each size drawn
  separately with straight edges snapped to whole pixels for maximum sharpness (make_icon.py).
- 1.3.5 - real taskbar fix: window icons set with WM_SETICON from the .ico at the DPI's SM_CXICON/SM_CXSMICON
  (Tk's iconphoto handed Windows the 256 px tile version, which it shrank and blurred - never use iconphoto).
  Obsidian tile = Dan's purple stone picture, background removed, upscaled + sharpened (assets/app_obsidian.png).
- 1.3.4 - equal tile heights; window keeps a 3 x 2 shape; ghost scrollbar.
- 1.3.3 - taskbar sizes of the toolbox icon fill the slot (no dark tile, thin outline); shortcuts + pinned
  shortcut re-saved and Windows icon cache refreshed (ie4uinit -show) when ICON_REV changes; tiles show each
  app's OWN icon (Dan's rule: taskbar icon = tile picture): assets icon, else extracted from resources.neu
  (Neutralino) or from the exe (PrivateExtractIconsW), upscaled + sharpened when small.
- 1.3.2 - fixed self-update (new version installs itself instead of swap.cmd).
- 1.3.1 - app icons on tiles (`icon` field, assets/app_<id>.png): Daniels Assignment = red flask (Dan picked option A); Deadlock = DL art-deco diamond with a big outlined brass gear (option 3).
- 1.3.0 - Deadlock Auto Config tile; cards no longer cut off by the scrollbar.
- 1.2.0 - notes in the Workshop, automatic notes backups, restore, Install Obsidian.
- 1.1.0 - Obsidian tile.
- 1.0.1 - sharper, bolder toolbox icon (each size drawn separately by make_icon.py; window uses iconphoto with all sizes).

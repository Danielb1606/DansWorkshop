"""Offline checks for Dan's Workshop. Run: python tests/test_core.py"""
import json, os, struct, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from workshop import core

ok = 0
def check(cond, what):
    global ok
    if not cond:
        raise SystemExit(f"FAIL: {what}")
    ok += 1

tmp = Path(tempfile.mkdtemp())
core.set_base(tmp / "Dan's Workshop")
os.environ["USERPROFILE"] = str(tmp / "home")
os.environ["APPDATA"] = str(tmp / "home" / "AppData" / "Roaming")

# versions
check(core.newer("1.5.2", "1.5.1") and not core.newer("1.5", "1.5.0") and core.newer("v2.0", "1.9.9"), "version compare")

# a fake resources.neu (asar) with a version inside
def fake_neu(path, version):
    cfg = json.dumps({"version": version}).encode()
    header = json.dumps({"files": {"neutralino.config.json": {"size": len(cfg), "offset": "0"}}}).encode()
    hs = len(header)
    path.write_bytes(struct.pack("<IIII", 4, hs + 8, hs + 4, hs) + header + cfg)
fake = tmp / "r.neu"; fake_neu(fake, "1.5.5")
check(core.neu_version(fake) == "1.5.5", "read version from resources.neu")
check(core.neu_version(tmp / "missing") == "", "missing resources.neu")

# release matching by size
rels = [{"tag_name": "v1.5.1", "assets": [{"name": "DanielsAssignment.exe", "size": 111}]},
        {"tag_name": "v1.5.0", "assets": [{"name": "DanielsAssignment.exe", "size": 222}]}]
check(core.match_release_by_size(rels, "DanielsAssignment.exe", 222) == "1.5.0", "match by size")
check(core.match_release_by_size(rels, "DanielsAssignment.exe", 5) == "", "no match")

# importing: originals stay, skips work, profile comes along
pt_src = tmp / "home" / "Desktop" / "Poker Trainer"
(pt_src / "overlay misses").mkdir(parents=True)
(pt_src / "overlay misses" / "a.png").write_bytes(b"x")
(pt_src / "Poker Trainer Dev.exe").write_bytes(b"exe")
fake_neu(pt_src / "resources.neu", "1.5.5")
(pt_src / ".tmp").mkdir(); (pt_src / ".tmp" / "window_state.config.json").write_text("{}")
prof = tmp / "home" / "AppData" / "Roaming" / "Poker Trainer Dev.exe" / "EBWebView" / "Default" / "Local Storage"
prof.mkdir(parents=True); (prof / "leveldb.log").write_text("profiles")
da_src = tmp / "home" / "Desktop" / "GamingProgram"
(da_src / "daniels_assignment_data").mkdir(parents=True)
(da_src / "DanielsAssignment.exe").write_bytes(b"e" * 222)
(da_src / "DanielsAssignment.old.exe").write_bytes(b"old")
(da_src / "DanielsAssignment-report-20261116-010439.zip").write_bytes(b"z")
(da_src / "daniels_assignment_data" / "config.json").write_text("{}")

st = core.load_state()
c = core.import_candidates(st)
check({a.id for a, _ in c} == {"poker-trainer", "daniels-assignment"}, "finds both apps on the Desktop")
for app, src in c:
    core.import_app(app, src)
pt = next(a for a in core.BUILTIN if a.id == "poker-trainer")
da = next(a for a in core.BUILTIN if a.id == "daniels-assignment")
check(pt.installed and da.installed, "both installed")
check(not (pt.dir / "overlay misses").exists(), "screenshots left behind")
check((pt.dir / ".tmp" / "window_state.config.json").exists(), "window state copied")
check((pt.profile_dir / "EBWebView" / "Default" / "Local Storage" / "leveldb.log").read_text() == "profiles", "profiles copied into the app folder")
check((pt_src / "Poker Trainer Dev.exe").exists() and (prof / "leveldb.log").exists(), "originals untouched")
check(not (da.dir / "DanielsMacroRecorder.old.exe").exists() and not list(da.dir.glob("*report*")), "leftovers skipped")
check((da.dir / "daniels_assignment_data" / "config.json").exists(), "DA data copied")
check(core.import_candidates(st) == [], "nothing left to import")

# versions of installed apps
check(core.installed_version(pt, st) == "1.5.5", "PT version")
check(core.installed_version(da, st, rels) == "1.5.0", "DA version by size")

# launch environment points the browser data at the app folder
env = core.launch_env(pt)
check(env["WEBVIEW2_USER_DATA_FOLDER"] == str(pt.profile_dir), "portable profile env")
os.environ["_MEIPASS2"] = "x"; os.environ["_PYI_X"] = "y"
env = core.clean_env()
check("_MEIPASS2" not in env and "_PYI_X" not in env and env["PYINSTALLER_RESET_ENVIRONMENT"] == "1", "clean env")

# activity
core.log_activity("Poker Trainer", "opened", time.time() - 10)
core.log_activity("Daniels Assignment", "updated to v1.5.2")
a = core.activity()
check(a[0]["event"] == "updated to v1.5.2" and len(a) == 2, "activity newest first")
check(core.nice_date(time.time()) == "Today" and core.nice_date(time.time() - 86400) == "Yesterday", "dates")
check(core.ago(time.time() - 120) == "2 min ago" and core.ago(None) == "never", "ago")

# custom apps
ext = tmp / "Other" / "Thing"; ext.mkdir(parents=True); (ext / "thing.exe").write_bytes(b"x"); (ext / "save.dat").write_text("1")
app = core.add_custom_app("My Thing", ext / "thing.exe", True, st)
check(app.installed and (app.dir / "save.dat").exists(), "custom app copied in")
check(any(x.id == app.id for x in core.all_apps(core.load_state())), "custom app saved")
core.remove_custom_app(app.id, st)
check(all(x.id != app.id for x in core.all_apps(core.load_state())), "custom app removed")

# settings
s = core.load_settings(); s["accent"] = "nope"; core.save_settings(s)
check(core.load_settings()["accent"] == "gold", "bad accent falls back")

# change brief + task + updater script
b = core.change_brief(pt, "1.5.5")
check("CLAUDE.md" in b and "1.5.5" in b and "Danielb1606/PokerTrainer" in b, "change brief")
x = core.task_xml(Path(r"C:\Users\Dan\Dan's Workshop\Dan's Workshop.exe"))
check("HighestAvailable" in x and "<Priority>4</Priority>" in x and "Dan's Workshop.exe" in x, "task xml")
# hub self-update: the new version installs itself once the old one has closed
import subprocess as sp
def fake_install(tag):
    b = tmp / f"inst_{tag}"; n = b / "workshop_data" / "update" / "new"
    (b / "_internal").mkdir(parents=True); (b / "_internal" / "old.dll").write_text("old")
    (b / core.EXE_NAME).write_text("old exe"); (b / "apps").mkdir(); (b / "apps" / "keep.txt").write_text("app data")
    (n / "_internal").mkdir(parents=True); (n / "_internal" / "new.dll").write_text("new"); (n / core.EXE_NAME).write_text("new exe")
    return b, n
done = sp.Popen(["true"]); done.wait()
b, n = fake_install("ok")
def ok_launch(exe, args):
    if "--updated" in args:
        f = b / "workshop_data" / "update" / "started.flag"; f.write_text("ok")
    return None
check(core.install_update_helper(done.pid, b, n, ok_launch, start_timeout=3), "update installs")
check((b / core.EXE_NAME).read_text() == "new exe" and (b / "_internal" / "new.dll").exists()
      and not (b / "_internal" / "old.dll").exists(), "new program files in place")
check((b / "apps" / "keep.txt").read_text() == "app data", "apps and data untouched by an update")
b, n = fake_install("bad")
calls = []
check(not core.install_update_helper(done.pid, b, n, lambda e, a: calls.append(a), start_timeout=1), "failed start detected")
check((b / core.EXE_NAME).read_text() == "old exe" and (b / "_internal" / "old.dll").exists(), "old version put back")
check(calls[-1] == ["--update-failed"], "old version restarted with a message")

# hub startup marks the new version as started
msg = core.hub_startup(["--updated", "1.0.0"])
check("updated" in msg and (core.DATA_DIR / "update" / "started.flag").exists(), "update handshake")

# Obsidian: linked (not copied), only shown when installed, vaults read from its settings
os.environ["LOCALAPPDATA"] = str(tmp / "home" / "AppData" / "Local")
check(all(a.id != "obsidian" for a in core.all_apps(core.load_state())), "Obsidian hidden when not installed")
ob = tmp / "home" / "AppData" / "Local" / "Programs" / "Obsidian"; ob.mkdir(parents=True); (ob / "Obsidian.exe").write_bytes(b"x")
o = next((a for a in core.all_apps(core.load_state()) if a.id == "obsidian"), None)
check(o is not None and o.installed and o.exe_path == ob / "Obsidian.exe", "Obsidian found where it's installed")
check(not str(o.exe_path).startswith(str(core.APPS_DIR)), "Obsidian is linked, not copied")
cfgdir = tmp / "home" / "AppData" / "Roaming" / "obsidian"; cfgdir.mkdir(parents=True)
(cfgdir / "obsidian.json").write_text(json.dumps({"vaults": {"a": {"path": r"C:\Notes\Dan Notes", "ts": 5, "open": True},
                                                            "b": {"path": r"C:\Old Vault", "ts": 1}}}))
v = core.obsidian_vaults()
check([x["path"] for x in v] == [r"C:\Notes\Dan Notes", r"C:\Old Vault"], "vaults listed, newest first")
check(core.obsidian_link(r"C:\Notes\Dan Notes") == "obsidian://open?path=C%3A%5CNotes%5CDan%20Notes", "vault link")

# notes: move a vault into the Workshop, Obsidian follows, backups and restore
vault = tmp / "home" / "Documents" / "Dan Notes"
(vault / ".obsidian" / "plugins" / "calendar").mkdir(parents=True)
(vault / ".obsidian" / "plugins" / "calendar" / "data.json").write_text("{}")
(vault / "Daily").mkdir(); (vault / "Daily" / "Monday.md").write_text("hello")
(vault / ".trash").mkdir(); (vault / ".trash" / "old.md").write_text("x")
(cfgdir / "obsidian.json").write_text(json.dumps({"vaults": {"abc": {"path": str(vault), "ts": 9, "open": True}}}))
check(core.vault_warnings(str(vault)) == [], "no warnings for a plain vault")
check(core.vault_warnings(r"C:\Users\Dan\OneDrive\Notes"), "OneDrive vault warns")
new = core.move_vault_in(str(vault))
check(new == core.NOTES_DIR / "Dan Notes" and (new / "Daily" / "Monday.md").read_text() == "hello", "vault copied in")
check((new / ".obsidian" / "plugins" / "calendar" / "data.json").exists(), "plugins and settings came along")
check(not (new / ".trash").exists() and (vault / "Daily" / "Monday.md").exists(), "trash skipped, original kept")
oj = json.loads((cfgdir / "obsidian.json").read_text())["vaults"]
check(list(oj) == ["abc"] and oj["abc"]["path"] == str(new) and oj["abc"]["open"], "Obsidian now points at the Workshop copy")
check(core.stored_vault(str(new)) == "workshop:Dan Notes" and core.vault_path("workshop:Dan Notes") == str(new), "stored relative to the Workshop")
# another PC: Obsidian doesn't know the vault yet
(cfgdir / "obsidian.json").write_text(json.dumps({"vaults": {}}))
check(core.register_workshop_vaults() == 1 and core.register_workshop_vaults() == 0, "vault registered once on a new PC")
# backups: made, skipped when unchanged, restored with the current version kept
z1 = core.backup_vault(str(new))
check(z1 is not None and z1.exists(), "backup made")
check(core.backup_vault(str(new)) is None, "no backup when nothing changed")
time.sleep(1.1); (new / "Daily" / "Monday.md").write_text("changed")
z2 = core.backup_vault(str(new))
check(z2 is not None and len(core.list_backups("Dan Notes")) == 2, "new backup after a change")
core.restore_backup(z1, str(new))
check((new / "Daily" / "Monday.md").read_text() == "hello", "restored the older version")
check(any("before restore" in p.name for p in core.NOTES_DIR.iterdir()), "current version kept before restoring")
core.KEEP_BACKUPS = 2
for i in range(3):
    time.sleep(1.1); (new / "n.md").write_text(str(i)); core.backup_vault(str(new))
check(len(core.list_backups("Dan Notes")) == 2, "old backups pruned")

# Deadlock Auto Config: a folder of scripts, copied in with its files, mods and patches
dl = tmp / "home" / "Desktop" / "Deadlock config files" / "Deadlock Auto Config"
(dl / "mods").mkdir(parents=True); (dl / "patches").mkdir(); (dl / "scripts").mkdir()
for f in ("Apply Deadlock Settings.bat", "Save My Current In-Game Settings.bat", "Change Aspect Ratio.bat", "README.txt"):
    (dl / f).write_text("@echo off")
(dl / "mods" / "pak05_dir.vpk - daylock").write_bytes(b"v"); (dl / "patches" / "convars.txt").write_text("c")
st = core.load_state()
c = [a for a, _ in core.import_candidates(st)]
check([a.id for a in c] == ["deadlock-config"], "Deadlock Auto Config found on the Desktop")
dla = c[0]; core.import_app(dla, dl)
check(dla.installed and (dla.dir / "mods" / "pak05_dir.vpk - daylock").exists() and (dla.dir / "patches" / "convars.txt").exists(),
      "scripts, mods and patches copied in")
check(dla.kind == "script" and dla.play_label == "Apply settings" and len(dla.actions) == 2, "Apply is the main button, two more on the menu")
try:
    core.run_script(dla, "missing.bat"); check(False, "missing script should fail")
except RuntimeError:
    check(True, "missing script reported")
check("README" in core.change_brief(dla, ""), "change brief for scripts")

# tile icons: the app's own icon (Poker Trainer's comes out of its resources.neu)
real = Path("/mnt/user-data/uploads/Poker Trainer/resources.neu")
if real.exists():
    import shutil as _sh
    _sh.copy2(real, pt.dir / "resources.neu")
    ic = core.app_icon(pt)
    from PIL import Image
    check(ic is not None and Image.open(ic).size == (256, 256), "Poker Trainer's own icon used for its tile")
da2 = next(a for a in core.BUILTIN if a.id == "daniels-assignment")
check(core.app_icon(da2) is not None, "Daniels Assignment uses its flask icon")

# renaming tiles
st = core.load_state()
core.rename_app("poker-trainer", "Poker Coach", st)
check(next(a for a in core.all_apps(core.load_state()) if a.id == "poker-trainer").name == "Poker Coach", "tile renamed")
check(next(a for a in core.BUILTIN if a.id == "poker-trainer").name == "Poker Trainer", "built-in name untouched")
core.rename_app("poker-trainer", "", core.load_state())
check(next(a for a in core.all_apps(core.load_state()) if a.id == "poker-trainer").name == "Poker Trainer", "rename reset")


# PoE Flip: release tags with a prefix, and a first install straight from a release
check(core.tag_version("flip-v1.0.0") == "1.0.0" and core.tag_version("v1.4.0") == "1.4.0", "tag versions")
rels = [{"tag_name": "flip-v1.0.1", "assets": [{"name": "PoEFlip.exe", "size": 3000}]},
        {"tag_name": "v1.4.0", "assets": [{"name": "DansWorkshop.zip", "size": 9}]}]
pf = next(a for a in core.BUILTIN if a.id == "poe-flip")
check(core.match_release_by_size(rels, "PoEFlip.exe", 3000) == "1.0.1", "flip version by size")
src = tmp / "PoEFlip-download.exe"; src.write_bytes(b"f" * 3000)
info = core.UpdateInfo("1.0.1", "", src.resolve().as_uri(), 3000)
check(not pf.installed, "flip not installed yet")
core.install_update(pf, info)
check(pf.installed and pf.exe_path.stat().st_size == 3000, "flip installed fresh")
check(not list(pf.dir.glob("*.workshop-*")), "no temp files left")

# PoE Logout: shares the repo with the hub and PoE Flip; only its own asset counts
rels = [{"tag_name": "logout-v1.0.0", "assets": [{"name": "PoELogout.exe", "size": 4000}]},
        {"tag_name": "flip-v1.3.0", "assets": [{"name": "PoEFlip.exe", "size": 3000}]},
        {"tag_name": "v1.5.0", "assets": [{"name": "DansWorkshop.zip", "size": 9}]}]
pl = next(a for a in core.BUILTIN if a.id == "poe-logout")
check(pl.kind == "github-exe" and pl.asset == "PoELogout.exe", "logout tile")
check(core.match_release_by_size(rels, "PoELogout.exe", 4000) == "1.0.0", "logout version by size")
check(core.tag_version("logout-v1.0.0") == "1.0.0", "logout tag version")
check((core.ASSETS / pl.icon).is_file(), "logout icon file")

# PoE Stash Sorter: its own repo, plain v<version> tags
ps = next(a for a in core.BUILTIN if a.id == "poe-stash-sorter")
check(ps.kind == "github-exe" and ps.repo == "Danielb1606/PoEStashSorter" and ps.asset == "PoEStashSorter.exe",
      "stash sorter tile")
check(core.match_release_by_size([{"tag_name": "v0.1.0", "assets": [{"name": "PoEStashSorter.exe", "size": 5000}]}],
                                  "PoEStashSorter.exe", 5000) == "0.1.0", "stash sorter version by size")
check((core.ASSETS / ps.icon).is_file(), "stash sorter icon file")

# GitHub: answers are remembered with their ETag; "nothing changed" (304) and the hourly limit fall back to
# the saved answer; the limit with nothing saved raises GitHubLimited; each repo is asked once per check
import http.server
import threading as _th
hits = {"n": 0, "mode": "ok"}


class FakeGitHub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        hits["n"] += 1
        if hits["mode"] == "limited":
            self.send_response(403)
            self.send_header("X-RateLimit-Remaining", "0")
            self.send_header("X-RateLimit-Reset", "2000000000")
            self.end_headers()
            return
        if self.headers.get("If-None-Match") == '"v1"':
            self.send_response(304)
            self.end_headers()
            return
        body = json.dumps([{"tag_name": "logout-v1.2.1", "assets": [{"name": "PoELogout.exe", "size": 5,
                            "browser_download_url": "x"}]},
                           {"tag_name": "v1.6.2", "assets": [{"name": "DansWorkshop.zip", "size": 9,
                            "browser_download_url": "y"}]}]).encode()
        self.send_response(200)
        self.send_header("ETag", '"v1"')
        self.end_headers()
        self.wfile.write(body)


srv = http.server.HTTPServer(("127.0.0.1", 0), FakeGitHub)
_th.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}/repos/x/releases"
d1, c1 = core.github_get(url)
check(c1 == 0 and d1[1]["tag_name"] == "v1.6.2", "first answer")
d2, c2 = core.github_get(url)
check(d2 == d1 and c2 == 0 and hits["n"] == 2, "304 uses the saved answer")
hits["mode"] = "limited"
d3, c3 = core.github_get(url)
check(d3 == d1 and c3 > 0, "limit used up -> saved answer, flagged as old")
try:
    core.github_get(url + "?other")
    check(False, "should be limited")
except core.GitHubLimited as e:
    check(e.reset == 2000000000, "limited with nothing saved")
check(core.hub_latest(d1).version == "1.6.2", "hub release found among app releases")
srv.shutdown()

# an app whose release wasn't in the list yet: looked up again, and its update offered (1.7.1)
import tempfile as _tf
with _tf.TemporaryDirectory() as _d:
    class FakeApp:
        id, name, kind, asset, installed = "fake", "Fake", "github-exe", "Fake.exe", True
        exe_path = Path(_d) / "Fake.exe"
    FakeApp.exe_path.write_bytes(b"x" * 31)

    def _rel(v, size):
        return {"tag_name": "v" + v, "assets": [{"name": "Fake.exe", "size": size}]}
    fs = {"apps": {}}
    info4 = core.UpdateInfo("0.4.0", "", "u", 40)
    check(core.installed_version(FakeApp, fs, [_rel("0.3.0", 30)]) == "", "no release matches yet")
    check(core.update_ready(FakeApp, fs, info4), "unknown version -> the newest release is offered")
    rels = [_rel("0.4.0", 40), _rel("0.3.1", 31), _rel("0.3.0", 30)]
    check(core.installed_version(FakeApp, fs, rels) == "0.3.1", "looked up again once the release is listed")
    check(core.installed_version(FakeApp, fs, None) == "0.3.1", "then remembered")
    check(core.update_ready(FakeApp, fs, info4), "0.3.1 -> 0.4.0 offered")
    FakeApp.exe_path.write_bytes(b"x" * 40)
    check(core.installed_version(FakeApp, fs, rels) == "0.4.0", "updated copy recognised")
    check(not core.update_ready(FakeApp, fs, info4), "nothing offered when up to date")
    check(not core.update_ready(FakeApp, fs, None), "nothing offered before a check")

# ---- renamed app: Daniels Assignment -> Daniels Macro Recorder (folder + exe moved, data kept) ----
da3 = next(a for a in core.BUILTIN if a.id == "daniels-assignment")
oldd = core.APPS_DIR / "Daniels Assignment"
newd = core.APPS_DIR / "Daniels Macro Recorder"
import shutil as _sh
_sh.rmtree(newd, ignore_errors=True); _sh.rmtree(oldd, ignore_errors=True)
(oldd / "daniels_assignment_data" / "profiles" / "p1").mkdir(parents=True)
(oldd / "daniels_assignment_data" / "config.json").write_text("{}")
(oldd / "DanielsAssignment.exe").write_bytes(b"x" * 333)
check(da3.installed and da3.exe_path.name == "DanielsAssignment.exe", "before the move: the tile still finds the old copy")
moved = core.migrate_renamed_apps()
check(not oldd.exists() and (newd / "DanielsMacroRecorder.exe").is_file()
      and (newd / "daniels_assignment_data" / "config.json").is_file() and len(moved) == 2,
      "rename: folder moved, exe renamed, data kept")
check(da3.installed and da3.exe_path == newd / "DanielsMacroRecorder.exe", "after the move: the tile uses the new exe")
check(core.migrate_renamed_apps() == [], "rename runs once")
rel = [{"tag_name": "v1.11.0", "assets": [{"name": "DanielsAssignment.exe", "size": 333}]}]
check(core.match_release_by_size(rel, [da3.asset, *da3.old_assets], 333) == "1.11.0",
      "versions of copies from before the rename are still recognised")
_sh.rmtree(newd, ignore_errors=True)
# both folders: an empty/new folder without the exe, the real install still in the old one
oldd.mkdir(parents=True, exist_ok=True)
(oldd / "DanielsAssignment.exe").write_bytes(b"x" * 333)
(oldd / "daniels_assignment_data").mkdir(exist_ok=True)
(oldd / "daniels_assignment_data" / "config.json").write_text("{}")
newd.mkdir(parents=True, exist_ok=True)
check(da3.dir == oldd, "both folders, new one has no exe: the tile still uses the old install")
core.migrate_renamed_apps()
check((newd / "DanielsMacroRecorder.exe").is_file() and (newd / "daniels_assignment_data" / "config.json").is_file()
      and not oldd.exists(), "both folders: exe + data brought into the new folder, empty old folder removed")
oldd.mkdir(parents=True, exist_ok=True)
(oldd / "daniels_assignment_data").mkdir(exist_ok=True)
said = []
core.migrate_renamed_apps(said.append)
check(oldd.is_dir() and said and "kept the new ones" in said[0], "both have data: nothing overwritten, and it says so")
_sh.rmtree(newd, ignore_errors=True)
_sh.rmtree(oldd, ignore_errors=True)

print(f"all {ok} checks passed")

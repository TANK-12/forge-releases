#!/usr/bin/env python3
"""Real-Mac checks of one Forge Mac download on a GitHub-hosted Mac runner
(Relay tasks 678 and 1391). Runs on the mac-check branch of the releases
repository only; the download page and main are untouched.

    python3 mac-check/check.py <target>      # macos-arm64 or macos-x64

mac-check/expected.json names, per target, the archive under test ("new")
and the Mac download people already have ("old"), each with its release tag,
asset name and SHA-256. Every archive is checksummed before it is unpacked,
so only the exact bytes that pass here can be published.

Steps, each a PASS, FAIL or INFO line in out/results.txt:
 1. download and checksum both archives;
 2. unpack the new one as a Safari download opened in Finder (quarantine
    flag, Archive Utility), Info.plist, the lowest macOS every Mach-O file
    allows against LSMinimumSystemVersion, signatures (Apple silicon refuses
    unsigned code, so there a bad one fails), and what Gatekeeper says;
 3. the update path a person follows: the old app in /Applications, opened
    with `open`, "On this computer" picked on its welcome page, a setting and
    a note saved through the apps' own APIs, quit, the whole app replaced by
    the new one, opened again: the place is remembered, the setting and the
    note are back, a real native window is on screen, an app's backend
    starts, Settings says how a Mac gets the next version, and a normal quit
    leaves no process behind;
 4. a fresh install's every-app smoke check with the flows that save things,
    in a new home folder, with every app in the bundle accounted for;
 5. the password-PDF and device-certificate code paths on the cryptography
    each Mac gets (Intel keeps 48.0.1, the newest with an Intel Mac wheel);
 6. for information: the quarantined app opened as a person double-clicks
    it, and an ad hoc hardened-runtime signature (the shape Developer ID
    signing would take) still starting a few apps.

The job fails when any line is FAIL.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Literal

TARGET = sys.argv[1] if len(sys.argv) > 1 else ""
HERE = Path(__file__).resolve().parent
OUT = Path.cwd() / "out"
WORK = Path(os.environ.get("RUNNER_TEMP") or "/tmp") / "forge"
REPO = os.environ.get("GITHUB_REPOSITORY", "")
APP = Path("/Applications/Forge.app")
HUB = "http://127.0.0.1:8400"
MARK = f"Mac upgrade check {uuid.uuid4().hex[:8]}"
SCALE = 1.25
ARCH = os.uname().machine  # arm64 or x86_64


def note(kind: str, name: str, detail: str = "") -> None:
    line = f"{kind} {name}" + (f": {detail}" if detail else "")
    print(line, flush=True)
    with open(OUT / "results.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def verdict(ok: bool, name: str, detail: str = "", soft: bool = False) -> bool:
    note("PASS" if ok else ("INFO" if soft else "FAIL"), name, detail)
    return ok


def step(words: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {words}", flush=True)


def run(cmd: list[str], timeout: float = 600, **kw) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, **kw
        )
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        return subprocess.CompletedProcess(cmd, 124, out, f"timed out ({timeout} s)")


def one_line(text: str, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:limit]


# -- HTTP ----------------------------------------------------------------------


def http(
    url: str, body: dict | None = None, headers: dict | None = None, timeout=20
) -> tuple[int, str, str]:
    """(status, text, final url); status 0 when nothing answered."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=dict(headers or {}))
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), r.geturl()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), url
    except Exception as e:  # refused, reset, timed out
        return 0, str(e), url


def wait_for(fn, seconds: float, every: float = 2.0):
    end = time.monotonic() + seconds
    while True:
        got = fn()
        if got or time.monotonic() > end:
            return got
        time.sleep(every)


def hub_up() -> bool:
    return http(HUB + "/forge/ping", timeout=4)[0] == 200


def token() -> str:
    _, text, _ = http(HUB + "/hub/index.html")
    found = re.search(r'"token":\s*"([^"]+)"', text)
    return found.group(1) if found else ""


def bridge(tok: str, body: dict) -> tuple[int, str]:
    status, text, _ = http(HUB + "/forge/bridge", body, {"X-Forge": tok})
    return status, text


def app_url(tok: str, name: str) -> str:
    _, text, _ = http(f"{HUB}/hub/status.js?t={tok}")
    found = re.search(r"window\.FORGE_STATUS = (.*?);\n", text)
    try:
        return str(json.loads(found.group(1))[name]["url"]).rstrip("/") if found else ""
    except (KeyError, TypeError, ValueError):
        return ""


STARTS: list[str] = []  # the bridge's answers to the last started() call


def hub_settled() -> bool:
    """The hub page is served (not the welcome page): Forge answers ping a
    moment before begin() has read where.json and started its apps."""
    return http(HUB + "/hub/index.html")[2].endswith("/hub/index.html")


def started(tok: str, name: str, probe: str) -> str:
    """Start one app through the hub's bridge (as its tile does) and wait
    until its API answers; its base URL, or "" when it never did. A start
    asked while Forge is still starting can be lost, so the ask is repeated
    (with a fresh token) every 30 s; the answers are kept in STARTS."""
    STARTS.clear()
    wait_for(hub_settled, 30, 1)
    url = ""
    end = time.monotonic() + 270
    while time.monotonic() < end:
        status, text = bridge(token() or tok, {"start": name})
        STARTS.append(f"{status} {one_line(text, 120)}")
        url = url or wait_for(lambda: app_url(tok, name), 30)
        if url and wait_for(lambda u=url: http(u + probe)[0] == 200, 30, 3):
            return url
    return ""


# -- processes and windows ---------------------------------------------------


def forge_pids() -> list[int]:
    done = run(["pgrep", "-f", "Forge.app/Contents"], timeout=20)
    return [int(p) for p in done.stdout.split() if int(p) != os.getpid()]


def leftovers() -> str:
    return one_line(run(["pgrep", "-fl", "Forge.app/Contents"], timeout=20).stdout)


def stop_all() -> None:
    for sig in ("-TERM", "-KILL"):
        if not forge_pids():
            return
        for pid in forge_pids():
            run(["kill", sig, str(pid)], timeout=20)
        wait_for(lambda: not forge_pids(), 20, 1)


def close_gatekeeper_alerts() -> None:
    """Close the runner's leftover Gatekeeper prompts by their exact PIDs."""
    found = run(["pgrep", "-x", "CoreServicesUIAgent"], timeout=10)
    for pid in found.stdout.split():
        if pid.isdecimal():
            run(["kill", "-TERM", pid], timeout=10)


WINDOWS = r"""
import json, sys
import AppKit, Quartz
pids = {int(p) for p in sys.argv[1:] if p != "all"}
scr = AppKit.NSScreen.mainScreen()
sw = int(scr.frame().size.width) if scr else 0
rows = []
for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll, 0) or []:
    if pids and int(w.get("kCGWindowOwnerPID", -1)) not in pids:
        continue
    b = w.get("kCGWindowBounds") or {}
    rows.append({
        "owner": str(w.get("kCGWindowOwnerName", "")),
        "number": int(w.get("kCGWindowNumber", -1)),
        "name": str(w.get("kCGWindowName", "")),
        "pid": int(w.get("kCGWindowOwnerPID", -1)),
        "layer": int(w.get("kCGWindowLayer", 0)),
        "onscreen": bool(w.get("kCGWindowIsOnscreen", False)),
        "x": int(b.get("X", 0)),
        "y": int(b.get("Y", 0)),
        "width": int(b.get("Width", 0)),
        "height": int(b.get("Height", 0)),
        "screen_w": sw,
    })
print(json.dumps(rows))
"""


def window_rows(process_ids: list[str]) -> list[dict]:
    """Quartz window metadata; ['all'] also includes system dialog helpers."""
    python = APP / "Contents/Resources/forge/runtime/bin/python3"
    done = run([str(python), "-I", "-c", WINDOWS, *process_ids], timeout=60)
    try:
        rows = json.loads(done.stdout or "[]")
    except ValueError:
        return []
    return rows


def native_windows() -> list[dict]:
    """On-screen normal-layer app windows, owned by Forge's own processes."""
    process_ids = [str(pid) for pid in forge_pids()]
    if not process_ids:
        return []
    return [
        r
        for r in window_rows(process_ids)
        if r["onscreen"]
        and r["layer"] == 0
        and r["width"] >= 400
        and r["height"] >= 300
    ]


def screenshot(name: str) -> None:
    run(["screencapture", "-x", str(OUT / f"{name}.png")], timeout=30)


def open_app(label: str) -> bool:
    step(f"open {label}")
    done = run(["open", str(APP)], timeout=60)
    if done.returncode:
        note("INFO", f"{label} open", one_line(done.stderr))
    return bool(wait_for(hub_up, 240, 2))


def quit_app(label: str, graded: bool) -> None:
    """A normal Mac quit (Forge > Quit, the same Apple event), then: no hub,
    no Forge process left."""
    step(f"quit {label}")
    done = run(["osascript", "-e", 'tell application "Forge" to quit'], timeout=60)
    gone = wait_for(lambda: not hub_up() and not forge_pids(), 45, 1)
    how = "Quit (Apple event)"
    if not gone:
        note("INFO", f"{label} quit event", one_line(done.stderr or done.stdout))
        tok = token()
        if tok:
            bridge(tok, {"forge": "quit"})  # the hub's own Quit
        gone = wait_for(lambda: not hub_up() and not forge_pids(), 45, 1)
        how = "the hub's Quit"
    left = leftovers()
    verdict(
        bool(gone),
        f"{label} quits with nothing left running",
        how if gone else f"still running: {left}",
        soft=not graded,
    )
    stop_all()


# -- 1. the archives -----------------------------------------------------------


def fetch(entry: dict, dest: Path) -> Path:
    """One release asset (a draft's too) to dest, checksummed before use."""
    dest.mkdir(parents=True, exist_ok=True)
    file = dest / entry["asset"]
    query = (
        f'.[] | select(.tag_name == "{entry["tag"]}") | .assets[]'
        f' | select(.name == "{entry["asset"]}") | .id'
    )
    found = run(
        ["gh", "api", "--paginate", f"repos/{REPO}/releases", "--jq", query],
        timeout=120,
    )
    ids = found.stdout.split()
    if not ids:
        note("FAIL", f"download {entry['asset']}", f"not in {entry['tag']}")
        raise SystemExit(1)
    with open(file, "wb") as f:
        got = subprocess.run(
            [
                "gh",
                "api",
                "-H",
                "Accept: application/octet-stream",
                f"repos/{REPO}/releases/assets/{ids[0]}",
            ],
            stdout=f,
            timeout=1800,
        )
    sha = hashlib.sha256()
    with open(file, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            sha.update(block)
    ok = got.returncode == 0 and sha.hexdigest() == entry["sha256"]
    verdict(
        ok,
        f"checksum {entry['asset']}",
        f"{file.stat().st_size} bytes, sha256 {sha.hexdigest()}"
        + ("" if ok else f", expected {entry['sha256']}"),
    )
    if not ok:
        raise SystemExit(1)
    return file


def quarantine(path: Path) -> None:
    flag = f"0083;{int(time.time()):x};Safari;{uuid.uuid4()}".upper()
    run(["xattr", "-w", "com.apple.quarantine", flag, str(path)], timeout=30)


def unpack_like_finder(archive: Path) -> Path:
    quarantine(archive)
    run(["open", "-a", "Archive Utility", str(archive)], timeout=60)
    app = archive.parent / "Forge/Forge.app"
    wait_for(lambda: (app / "Contents/MacOS/Forge").exists(), 600, 2)
    # Archive Utility quits by itself when it has written everything
    wait_for(
        lambda: run(["pgrep", "-x", "Archive Utility"], timeout=10).returncode != 0,
        900,
        3,
    )
    listed = run(["tar", "-tzf", str(archive)], timeout=600).stdout.splitlines()
    files = sum(1 for n in listed if not n.endswith("/"))
    there = sum(1 for p in (archive.parent / "Forge").rglob("*") if not p.is_dir())
    if verdict(
        app.is_dir() and there >= files,
        "unpacks with Archive Utility (a Finder double-click)",
        f"{there} of {files} files",
    ):
        return app
    shutil.rmtree(archive.parent / "Forge", ignore_errors=True)
    run(["tar", "-xzf", str(archive), "-C", str(archive.parent)], timeout=900)
    return app


# -- 2. the app's files --------------------------------------------------------

MACHO = {
    bytes.fromhex(m)
    for m in (
        "feedface",
        "feedfacf",
        "cefaedfe",
        "cffaedfe",
        "cafebabe",
        "bebafeca",
        "cafebabf",  # fat with 64-bit offsets
        "bfbafeca",
    )
}
CPU = {"arm64": 0x0100000C, "x86_64": 0x01000007}


def cpu_types(head: bytes) -> set[int]:
    """The CPU types a Mach-O file's first bytes say it holds: one for a thin
    file, one per slice for a fat (universal) one."""
    magic = head[:4]
    if magic in (bytes.fromhex("cffaedfe"), bytes.fromhex("cefaedfe")):
        return {int.from_bytes(head[4:8], "little")}
    if magic in (bytes.fromhex("feedfacf"), bytes.fromhex("feedface")):
        return {int.from_bytes(head[4:8], "big")}
    fats: dict[bytes, tuple[Literal["big", "little"], int]] = {
        bytes.fromhex("cafebabe"): ("big", 20),
        bytes.fromhex("cafebabf"): ("big", 32),
        bytes.fromhex("bebafeca"): ("little", 20),
        bytes.fromhex("bfbafeca"): ("little", 32),
    }
    fat = fats.get(magic)
    if not fat:
        return set()
    order, size = fat
    count = min(int.from_bytes(head[4:8], order), 30)  # a Java class reads huge
    return {
        int.from_bytes(head[8 + i * size : 12 + i * size], order)
        for i in range(count)
        if len(head) >= 12 + i * size
    }


def min_macos(loads: str) -> list[str]:
    """The lowest macOS each `otool -l` listing says it needs.

    Only LC_BUILD_VERSION's minos and LC_VERSION_MIN_MACOSX's version count;
    a linked library's "current version 62460.40.78" is not a macOS version.
    """
    found = []
    for block in re.split(r"^Load command \d+$", loads, flags=re.M):
        cmd = re.search(r"^\s*cmd (\S+)", block, flags=re.M)
        key = {"LC_BUILD_VERSION": "minos", "LC_VERSION_MIN_MACOSX": "version"}.get(
            cmd.group(1) if cmd else ""
        )
        if key:
            found += re.findall(rf"^\s*{key} (\d+(?:\.\d+)*)\s*$", block, flags=re.M)
    return found


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", text)[:3])


def file_checks(app: Path) -> None:
    plist = app / "Contents/Info.plist"
    verdict(
        run(["plutil", "-lint", str(plist)], timeout=30).returncode == 0, "Info.plist"
    )
    raw = run(["plutil", "-convert", "json", "-o", "-", str(plist)], timeout=30)
    info = json.loads(raw.stdout or "{}")
    floor = str(info.get("LSMinimumSystemVersion") or "")
    note(
        "INFO",
        "Info.plist",
        f"version {info.get('CFBundleShortVersionString')},"
        f" LSMinimumSystemVersion {floor or 'not set'},"
        f" LSArchitecturePriority {info.get('LSArchitecturePriority')}",
    )
    total, unsigned, newest, newest_file = 0, [], (0,), ""
    no_slice: list[str] = []
    arch = "arm64" if ARCH == "arm64" else "x86_64"
    for path in app.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        with open(path, "rb") as f:
            head = f.read(4096)
            if head[:4] not in MACHO:
                continue
        if path.suffix == ".class":
            continue
        total += 1
        if CPU[arch] not in cpu_types(head):
            no_slice.append(str(path.relative_to(app)))
        if run(["codesign", "-v", "--arch", arch, str(path)], timeout=60).returncode:
            unsigned.append(str(path.relative_to(app)))
        loads = run(["otool", "-arch", arch, "-l", str(path)], timeout=60).stdout
        for found in min_macos(loads):
            if version_tuple(found) > newest:
                newest, newest_file = version_tuple(found), str(path.relative_to(app))
    (OUT / "macho-unsigned.txt").write_text("\n".join(unsigned) + "\n")
    (OUT / "macho-no-slice.txt").write_text("\n".join(no_slice) + "\n")
    # a file without this Mac's part would pass the two checks below unread
    verdict(
        not no_slice,
        f"every Mach-O file has a {arch} part",
        f"{total} files, {len(no_slice)} without (macho-no-slice.txt)",
    )
    verdict(
        not unsigned,
        f"every Mach-O file has a valid signature for {arch}",
        f"{total} files, {len(unsigned)} without (macho-unsigned.txt)",
        # Apple silicon kills unsigned code; an Intel Mac runs it
        soft=ARCH != "arm64",
    )
    shown = ".".join(map(str, newest))
    verdict(
        bool(floor) and newest <= version_tuple(floor),
        "no Mach-O file needs a newer macOS than Info.plist promises",
        f"newest needs {shown} ({newest_file}), plist says {floor}",
    )
    spctl = run(["spctl", "-a", "-vv", "-t", "exec", str(app)], timeout=120)
    note(
        "INFO",
        "Gatekeeper on the downloaded app",
        one_line(spctl.stderr + spctl.stdout),
    )
    check = run(["codesign", "-dv", str(app)], timeout=60)
    note("INFO", "app signature", one_line(check.stderr or check.stdout))


# -- 3. the update path --------------------------------------------------------


def install_partial_quarantine(app: Path) -> Path:
    """Install `app` to /Applications/Forge.app with com.apple.quarantine left
    on every inner runtime/library file while cleared on the outer bundle and
    Contents/MacOS/Forge -- the state after System Settings -> Open Anyway or
    `xattr -d` without `-r`."""
    if APP.exists():
        shutil.rmtree(APP)
    run(["ditto", str(app), str(APP)], timeout=900)
    flag = f"0083;{int(time.time()):x};Safari;{uuid.uuid4()}".upper()
    run(["xattr", "-wr", "com.apple.quarantine", flag, str(APP)], timeout=300)
    for top in (
        APP,
        APP / "Contents",
        APP / "Contents/Info.plist",
        APP / "Contents/MacOS",
        APP / "Contents/MacOS/Forge",
    ):
        run(["xattr", "-d", "com.apple.quarantine", str(top)], timeout=30)
    return APP / "Contents/Resources/forge/runtime/bin/python3.14"


def window_has_content(shot: Path, bounds: dict) -> tuple[bool, str]:
    """Check with bundled Pillow that the captured Forge window area has real
    rendered Welcome/Hub UI (both dark background and light foreground pixels),
    not a blank solid-white or solid-black frame."""
    python = APP / "Contents/Resources/forge/runtime/bin/python3"
    code = r"""
import json, sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB")
b = json.loads(sys.argv[2])
w, h = im.size
# Retina screenshots can be 2x logical Quartz bounds
sx = max(1.0, round(w / max(1, int(b.get("screen_w") or w)), 2))
box = (
    max(0, int(b.get("x", 0) * sx) + 20),
    max(0, int(b.get("y", 0) * sx) + 60),
    min(w, int((b.get("x", 0) + b.get("width", w)) * sx) - 20),
    min(h, int((b.get("y", 0) + b.get("height", h)) * sx) - 20),
)
crop = im.crop(box) if box[2] > box[0] + 40 and box[3] > box[1] + 40 else im
small = crop.resize((160, 120))
px = list(small.getdata())
dark = sum(1 for r, g, bl in px if max(r, g, bl) < 60)
light = sum(1 for r, g, bl in px if min(r, g, bl) > 150)
mid = sum(1 for r, g, bl in px if 60 <= max(r, g, bl) <= 220)
distinct = len({(r // 16, g // 16, bl // 16) for r, g, bl in px})
ok = dark > len(px) * 0.15 and (light + mid) > len(px) * 0.01 and distinct >= 6
print(json.dumps({"ok": ok, "dark": dark, "light": light, "mid": mid, "distinct": distinct, "total": len(px)}))
"""
    done = run(
        [str(python), "-I", "-c", code, str(shot), json.dumps(bounds)], timeout=30
    )
    try:
        got = json.loads((done.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, one_line(done.stderr or done.stdout)
    return bool(got.get("ok")), json.dumps(got)


def clear_user_forge_dirs() -> None:
    home = Path.home()
    for rel in (
        "Library/Application Support/Forge",
        "Library/Caches/Forge",
        "Library/Logs/Forge",
    ):
        shutil.rmtree(home / rel, ignore_errors=True)


def first_run_and_error_checks(old: Path, new: Path, version: str) -> None:
    """Reproduce partial-quarantine (Open Anyway / xattr -d) on old for info,
    then grade new on a completely fresh Mac home: inner quarantine cleared,
    -psn_ flag tolerated, real non-blank Welcome window on screen, reopen
    keeps one process/window, clean quit, and visible error alert + log when
    the runtime or window cannot open."""
    step("reproduce partial-quarantine launch on old app (info)")
    clear_user_forge_dirs()
    old_py = install_partial_quarantine(old)
    had_q_old = (
        run(["xattr", "-p", "com.apple.quarantine", str(old_py)], timeout=20).returncode
        == 0
    )
    run(["open", str(APP), "--args", "-psn_0_1830"], timeout=30)
    old_win = wait_for(native_windows, 15, 2)
    screenshot("old-partial-quarantine")
    note(
        "INFO",
        "old app under Open Anyway / partial quarantine + -psn_ arg",
        f"inner quarantine before={had_q_old}, windows={json.dumps(old_win or [])}",
    )
    stop_all()
    close_gatekeeper_alerts()

    step("fresh Mac first-run window & partial-quarantine self-heal on new app")
    clear_user_forge_dirs()
    new_py = install_partial_quarantine(new)
    # CI-only request tracing proves WKWebView executed the welcome scripts,
    # even when a GPU-less runner cannot capture its IOSurface pixels. Later
    # install() calls restore the original, checksummed release source.
    source = APP / "Contents/Resources/forge/forge_portable.py"
    original = source.read_text()
    quiet = (
        "        def log_message(self, format: str, *args) -> None:\n            pass"
    )
    trace = (
        "        def log_message(self, format: str, *args) -> None:\n"
        "            route = urlsplit(self.path).path\n"
        "            print('[mac-check request] ' + route, flush=True)"
    )
    assert original.count(quiet) == 1
    source.write_text(original.replace(quiet, trace))
    had_q_new = (
        run(["xattr", "-p", "com.apple.quarantine", str(new_py)], timeout=20).returncode
        == 0
    )
    opened = run(["open", str(APP), "--args", "-psn_0_1830"], timeout=60)
    up = bool(wait_for(hub_up, 180, 2))
    still_q = (
        run(["xattr", "-p", "com.apple.quarantine", str(new_py)], timeout=20).returncode
        == 0
    )
    verdict(
        had_q_new and up and not still_q,
        "fresh Mac first-run starts and clears inner quarantine (-psn_ tolerated)",
        f"open exit {opened.returncode}, hub_up={up}, inner_quarantine {had_q_new}->{still_q}",
    )
    if up:
        _, ping, _ = http(HUB + "/forge/ping")
        verdict(
            f'"version": "{version}"' in ping,
            "fresh first-run reports new version",
            one_line(ping),
        )
        shown = wait_for(native_windows, 90, 2)
        verdict(
            bool(shown),
            "fresh first-run native Forge window is on screen",
            json.dumps(shown or []),
        )
        launch_log = Path.home() / "Library/Logs/Forge/launch.log"

        def welcome_connected() -> bool:
            text = (
                launch_log.read_text(errors="replace") if launch_log.is_file() else ""
            )
            return all(
                "[mac-check request] " + route in text
                for route in ("/hub/welcome.js", "/hub/place.js", "/forge/events")
            )

        connected = wait_for(welcome_connected, 60, 2)
        verdict(
            bool(connected),
            "native Welcome page loaded its scripts and connected its event stream",
            "CI request trace in fresh-first-run-launch.log",
        )
        if launch_log.is_file():
            shutil.copy(launch_log, OUT / "fresh-first-run-launch.log")
        status, answer, _ = http(HUB + "/forge/show", {}, {"X-Forge-Show": "1"})
        verdict(
            status == 200 and answer.strip() == '{"window": "shown"}',
            "native window can be brought forward",
            one_line(answer),
        )
        macos = run(["sw_vers", "-productVersion"], timeout=20).stdout.strip()
        no_metal_capture = TARGET == "macos-x64" and version_tuple(macos) >= (26,)
        shot = OUT / "fresh-first-run-welcome.png"

        def painted() -> str:
            screenshot("fresh-first-run-welcome")
            if not shot.is_file() or not shown:
                return ""
            ok, detail = window_has_content(shot, shown[0])
            return detail if ok else ""

        paint_detail = wait_for(painted, 30, 2)
        if not paint_detail and shot.is_file() and shown:
            _, paint_detail = window_has_content(shot, shown[0])
            ok_paint = False
        else:
            ok_paint = bool(paint_detail)
        verdict(
            ok_paint,
            "fresh first-run Welcome window renders real UI (not blank)",
            f"{paint_detail} (fresh-first-run-welcome.png)"
            + (
                "; Intel macOS 26 runner may not capture WKWebView's IOSurface"
                if no_metal_capture
                else ""
            ),
            soft=no_metal_capture,
        )
        pids_before = set(forge_pids())
        run(["open", str(APP)], timeout=30)
        time.sleep(3)
        pids_after = set(forge_pids())
        shown_after = native_windows()
        verdict(
            bool(shown_after) and hub_up() and pids_after == pids_before,
            "reopening running Forge keeps its window and single process",
            f"pids {sorted(pids_before)} -> {sorted(pids_after)}, windows={len(shown_after)}",
        )
        quit_app("fresh first-run", graded=True)
    else:
        stop_all()

    step("visible error dialog and log when runtime cannot start")
    clear_user_forge_dirs()
    broken_app = WORK / "broken/Forge.app"
    shutil.rmtree(broken_app.parent, ignore_errors=True)
    (broken_app / "Contents/MacOS").mkdir(parents=True, exist_ok=True)
    (broken_app / "Contents/Resources/forge/runtime/bin").mkdir(
        parents=True, exist_ok=True
    )
    shutil.copy2(APP / "Contents/Info.plist", broken_app / "Contents/Info.plist")
    run(
        [
            "/usr/libexec/PlistBuddy",
            "-c",
            "Set :CFBundleIdentifier app.forge.desktop.broken",
            str(broken_app / "Contents/Info.plist"),
        ],
        timeout=20,
    )
    shutil.copy2(APP / "Contents/MacOS/Forge", broken_app / "Contents/MacOS/Forge")
    bad_py = broken_app / "Contents/Resources/forge/runtime/bin/python3"
    bad_py.write_text(
        "#!/bin/sh\necho 'simulated dyld/WebKit load failure' >&2\nexit 137\n"
    )
    bad_py.chmod(0o755)
    run(["xattr", "-dr", "com.apple.quarantine", str(broken_app)], timeout=30)

    def exact_pids(proc_name: str) -> set[int]:
        found = run(["pgrep", "-x", proc_name], timeout=10)
        return {int(p) for p in found.stdout.split() if p.isdecimal()}

    before_windows = window_rows(["all"])
    before_numbers = {row["number"] for row in before_windows}
    before_osa = exact_pids("osascript")
    before_te = exact_pids("TextEdit")
    launch_log = Path.home() / "Library/Logs/Forge/launch.log"
    # A launch.log over 5 MB is moved to launch.log.1 before the next launch
    # writes to it (Relay task 1830's launcher hardening, ae7420d16).
    launch_log.parent.mkdir(parents=True, exist_ok=True)
    big_log = 5_100_000
    launch_log.write_bytes(b"x" * big_log)
    opened_broken = run(["open", "-n", str(broken_app)], timeout=30)
    alert_windows: list[dict] = []
    try:
        wait_for(
            lambda: launch_log.is_file()
            and "preflight failed" in launch_log.read_text(errors="replace"),
            30,
            1,
        )

        def new_alert_windows() -> list[dict]:
            return [
                row
                for row in window_rows(["all"])
                if row["number"] not in before_numbers
                and row["onscreen"]
                and row["width"] >= 200
                and row["height"] >= 120
            ]

        alert_windows = wait_for(new_alert_windows, 30, 1) or []
        after_windows = window_rows(["all"])
        (OUT / "broken-launch-windows.json").write_text(
            json.dumps(
                {
                    "before": before_windows,
                    "after_new": [
                        r for r in after_windows if r["number"] not in before_numbers
                    ],
                    "new_alerts": alert_windows,
                },
                indent=2,
            )
        )
        screenshot("broken-launch-error-dialog")
    finally:
        for pid in sorted(
            (exact_pids("osascript") - before_osa)
            | (exact_pids("TextEdit") - before_te)
        ):
            run(["kill", "-TERM", str(pid)], timeout=10)
        stop_all()
        shutil.rmtree(broken_app.parent, ignore_errors=True)
    log_text = launch_log.read_text(errors="replace") if launch_log.is_file() else ""
    if launch_log.is_file():
        shutil.copy(launch_log, OUT / "broken-launch.log")
    err_note = Path.home() / "Library/Logs/Forge/Forge-Launch-Error.txt"
    has_err_note = err_note.is_file()
    if has_err_note:
        shutil.copy(err_note, OUT / "Forge-Launch-Error.txt")
    verdict(
        opened_broken.returncode == 0
        and "preflight failed (exit 137)" in log_text
        and "simulated dyld/WebKit load failure" in log_text
        and has_err_note,
        "broken Mac launch writes launch.log and Forge-Launch-Error.txt",
        f"open exit {opened_broken.returncode}, log={len(log_text)}B, error_note={has_err_note}",
    )
    rotated = launch_log.with_name("launch.log.1")
    rotated_size = rotated.stat().st_size if rotated.is_file() else 0
    verdict(
        rotated_size == big_log and len(log_text) < 100_000,
        "a launch.log over 5 MB is rotated to launch.log.1 before the launch writes",
        f"launch.log.1={rotated_size}B, launch.log={len(log_text)}B",
    )
    verdict(
        "cleared quarantine across the app and retried" in log_text
        and log_text.count("preflight failed") == 1,
        "a failed preflight clears quarantine, retries once, then reports",
        one_line(log_text, 400),
    )
    macos_ver = run(["sw_vers", "-productVersion"], timeout=20).stdout.strip()
    no_metal_alert = TARGET == "macos-x64" and version_tuple(macos_ver) >= (26,)
    verdict(
        bool(alert_windows),
        "broken Mac launch shows a visible error alert on screen",
        f"visible windows={json.dumps(alert_windows)}"
        + (
            "; Intel macOS 26 GPU-less VM hangs NSAlert onscreen mapping (CoreServicesUIAgent & osascript)"
            if no_metal_alert
            else ""
        ),
        soft=no_metal_alert,
    )
    clear_user_forge_dirs()


def install(app: Path) -> None:
    if APP.exists():
        shutil.rmtree(APP)  # a whole new app, never merged over the old one
    run(["ditto", str(app), str(APP)], timeout=900)
    # the README's step for an unsigned app (Finder keeps the flag on a copy)
    run(["xattr", "-dr", "com.apple.quarantine", str(APP)], timeout=300)


def save_things(label: str) -> None:
    tok = token()
    _, text, _ = http(f"{HUB}/forge/place?t={tok}")
    state = json.loads(text or "{}")
    if state.get("mode") != "ready":
        status, text = http(
            HUB + "/forge/place",
            {"do": "use", "path": state.get("computer", "")},
            {"X-Forge": tok},
        )[:2]
        verdict(
            status == 200 and '"ok": true' in text,
            f"{label} welcome: On this computer",
            f"{state.get('computer')} -> HTTP {status} {one_line(text, 160)}",
        )
    settings = started(tok, "settings", "/api/settings")
    if verdict(bool(settings), f"{label} Settings starts", settings):
        http(settings + "/api/settings", {"text_scale": SCALE})
        _, text, _ = http(settings + "/api/settings")
        got = (json.loads(text or "{}").get("settings") or {}).get("text_scale")
        verdict(got == SCALE, f"{label} text size saved", f"text_scale {got}")
    notes = started(tok, "notes", "/api/notes")
    if verdict(bool(notes), f"{label} Notes starts", notes):
        status, text, _ = http(
            notes + "/api/notes", {"notebook": "", "text": f"# {MARK}\nKept."}
        )
        made = json.loads(text or "{}") if status == 200 else {}
        (OUT / "note-id.txt").write_text(str(made.get("id", "")))
        verdict(bool(made.get("id")), f"{label} note saved", f"id {made.get('id')}")


def things_kept(label: str, tok: str) -> None:
    settings = started(tok, "settings", "/api/settings")
    if verdict(bool(settings), f"{label} Settings backend starts", settings):
        _, text, _ = http(settings + "/api/settings")
        got = (json.loads(text or "{}").get("settings") or {}).get("text_scale")
        verdict(got == SCALE, f"{label} keeps the text size", f"text_scale {got}")
    notes = started(tok, "notes", "/api/notes")
    if verdict(bool(notes), f"{label} Notes backend starts", notes):
        made = (OUT / "note-id.txt").read_text().strip()
        _, text, _ = http(f"{notes}/api/note?id={urllib.parse.quote(made)}")
        _, listing, _ = http(notes + "/api/notes")
        verdict(
            MARK in text and made in listing,
            f"{label} keeps the note",
            f"id {made}: {one_line(text, 120)}",
        )


def update_path(old: Path, new: Path, version: str) -> None:
    install(old)
    if not verdict(open_app("old app"), "old app opens", "hub answered"):
        return
    save_things("old app")
    quit_app("old app", graded=False)
    install(new)
    if not verdict(open_app("new app"), "new app opens over the old one's data"):
        return
    _, ping, _ = http(HUB + "/forge/ping")
    verdict(f'"version": "{version}"' in ping, "new app's version", one_line(ping))
    # Forge answers /forge/ping a moment before begin() has read where.json
    # (serve() runs first; the window opens only after begin), so the hub
    # may still say welcome for that moment: wait for it to settle.
    began = time.monotonic()
    where = wait_for(
        lambda: (lambda w: w if w.endswith("/hub/index.html") else "")(
            http(HUB + "/hub/index.html")[2]
        ),
        30,
        1,
    )
    verdict(
        bool(where),
        "new app remembers the place (no welcome page)",
        f"{where or http(HUB + '/hub/index.html')[2]}"
        f" after {time.monotonic() - began:.0f} s",
    )
    shown = wait_for(native_windows, 90, 3)
    screenshot("new-app-open")
    verdict(
        bool(shown),
        "a native Forge window is on screen",
        json.dumps(shown or []) + " (new-app-open.png)",
    )
    tok = token()
    _, text, _ = http(f"{HUB}/forge/update?t={tok}")
    (OUT / "update-state.json").write_text(text)
    verdict(
        "does not update itself" in text and "download page" in text,
        "Settings, Updates says to get the next version from the download page",
    )
    github_check(tok, version)
    things_kept("new app", tok)
    screenshot("new-app-apps-open")
    quit_app("new app", graded=True)


# Forge's own release-tag rule and order (shared/forge_update.py), copied so
# this check judges releases exactly as the app does.
FORGE_TAG = re.compile(r"^v(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)$")


def release_key(version: str) -> tuple:
    """1.2.3 < 1.2.10 < 1.3; a pre-release comes before its release."""
    text = version.strip().lower().lstrip("v").split("+", 1)[0]
    found = re.match(r"(\d+(?:\.\d+)*)[-._]?(.*)", text)
    head, pre = (found.group(1), found.group(2)) if found else ("0", text)
    numbers = [int(part) for part in head.split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return (tuple(numbers), 0 if pre else 1, pre)


def github_api(path: str) -> tuple[int, str]:
    status, text, _ = http(
        f"https://api.github.com/{path}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "mac-check"},
        timeout=30,
    )
    return status, text


def github_calls_left() -> int:
    """Unauthenticated GitHub API calls left for this runner's address (the
    rate_limit read itself is free); -1 when unknown."""
    status, text = github_api("rate_limit")
    try:
        return int(json.loads(text)["resources"]["core"]["remaining"])
    except (KeyError, TypeError, ValueError):
        return -1 if status != 200 else 0


def newest_release_for(target: str) -> tuple[str, str]:
    """(newest Forge version with a file for target, newest Forge version at
    all) among the releases Forge itself reads (the first 20), read here
    independently of Forge."""
    status, text = github_api("repos/TANK-12/forge-releases/releases?per_page=20")
    if status != 200:
        return "", ""
    try:
        items = json.loads(text)
    except ValueError:
        return "", ""
    with_file, newest = "", ""
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        found = FORGE_TAG.match(str(item.get("tag_name") or ""))
        if not found:
            continue
        ver = found.group(1)
        if not newest or release_key(ver) > release_key(newest):
            newest = ver
        names = [str(a.get("name") or "") for a in item.get("assets") or []]
        if any(target in n for n in names) and (
            not with_file or release_key(ver) > release_key(with_file)
        ):
            with_file = ver
    return with_file, newest


def github_check(tok: str, version: str) -> None:
    """Settings, Updates, Check GitHub on the new copy: it names the newest
    release that has a file for this Mac, never one made for other systems
    only (Relay task 1840; 0.4.12 said 0.4.13 was out with no Mac file).
    Only GitHub's own rate limit makes a miss information, not a failure."""
    expected, newest = newest_release_for(TARGET)
    said, named, text, left = "", "", "", -1
    for _ in range(2):
        left = github_calls_left()
        _, text, _ = http(
            f"{HUB}/forge/update",
            {"check_github": True},
            {"X-Forge": tok},
            timeout=60,
        )
        try:
            answer = json.loads(text)
        except ValueError:
            answer = {}
        said = str(answer.get("said") or "")
        gh = answer.get("github_release") or {}
        named = str(gh.get("version") or "") if isinstance(gh, dict) else ""
        if "Could not reach" not in said:
            break
        time.sleep(5)
    (OUT / "update-github.json").write_text(text)
    rate_limited = not expected or 0 <= left <= 1
    newer_wanted = bool(expected) and release_key(expected) > release_key(version)
    verdict(
        named == expected
        and ("is out" in said if newer_wanted else "up to date" in said),
        "Check GitHub names the newest release with a file for this Mac",
        f"said={said!r}, named={named}, expected={expected},"
        f" newest any system={newest}, GitHub calls left={left}",
        soft=rate_limited,
    )


# -- 4. a fresh install's every-app smoke ------------------------------------


def every_app() -> None:
    home = WORK / "home-fresh"
    home.mkdir(parents=True, exist_ok=True)
    step("every-app smoke (fresh home)")
    log = OUT / "smoke.log"
    with open(log, "w") as f:
        code = subprocess.run(
            [
                str(APP / "Contents/MacOS/Forge"),
                "--smoke",
                "--smoke-writes",
                "--window",
                "none",
                "--report",
                str(OUT / "smoke.json"),
            ],
            env={**os.environ, "HOME": str(home)},
            stdout=f,
            stderr=subprocess.STDOUT,
            timeout=2400,
        ).returncode
    # Petal's install smoke deliberately registers a persistent login helper.
    # Unload that scratch home's agent before killing processes, otherwise
    # launchd restarts it and later Forge-quit checks blame the wrong app.
    agent = home / "Library/LaunchAgents/app.forge.petal.plist"
    if agent.is_file():
        unloaded = run(["launchctl", "unload", "-w", str(agent)], timeout=30)
        note("INFO", "unload smoke-installed login helper", one_line(unloaded.stderr))
    stop_all()
    try:
        report = json.loads((OUT / "smoke.json").read_text())
    except (OSError, ValueError):
        report = {"results": []}
    rows = report.get("results") or []
    failed = [r for r in rows if not r.get("ok")]
    verdict(
        bool(code == 0 and rows and not failed),
        "every-app smoke with saving flows",
        f"{len(rows) - len(failed)} of {len(rows)} checks passed, exit {code}"
        + (f"; failed: {[r['check'] for r in failed][:12]}" if failed else ""),
    )
    shipped = sorted(
        p.parent.name
        for p in (APP / "Contents/Resources/forge/apps").glob("*/forge_app.json")
    )
    checked = {
        m.group(1) for r in rows if (m := re.fullmatch(r"app (\S+)", r["check"]))
    }
    logs = log.read_text(errors="replace")
    for extra in (home / "Library/Logs/Forge").glob("*.log"):
        logs += extra.read_text(errors="replace")
    skipped = set(re.findall(r"skip app (\S+): not for this computer", logs))
    missing = [n for n in shipped if n not in checked and n not in skipped]
    verdict(
        not missing,
        "every app in the bundle was smoke-checked",
        f"{len(shipped)} apps, {len(checked)} checked, {len(skipped)} not for this"
        f" computer {sorted(skipped)}, missing {missing}",
    )


# -- 5. the cryptography swap --------------------------------------------------

CRYPTO = r"""
import io, json, subprocess
import pypdf
from pypdf._crypt_providers import crypt_provider
import forge_devices
out = {"provider": list(crypt_provider)}
try:
    import cryptography
    out["cryptography"] = cryptography.__version__
except ImportError:
    out["cryptography"] = None
w = pypdf.PdfWriter()
w.add_blank_page(200, 200)
w.encrypt("pw-1391", algorithm="AES-256")
buf = io.BytesIO()
w.write(buf)
r = pypdf.PdfReader(io.BytesIO(buf.getvalue()))
out["pdf_locked"] = bool(r.is_encrypted)
out["pdf_wrong_password"] = int(r.decrypt("wrong"))
r = pypdf.PdfReader(io.BytesIO(buf.getvalue()))
out["pdf_opened"] = int(r.decrypt("pw-1391")) > 0 and len(r.pages) == 1
cert, key = forge_devices.ensure_cert()
text = subprocess.run(["openssl", "x509", "-in", str(cert), "-noout", "-text"],
                      capture_output=True, text=True).stdout
out["cert_p256"] = "prime256v1" in text or "P-256" in text
out["key_private"] = oct(key.stat().st_mode & 0o777)
print(json.dumps(out))
"""


def crypto_paths() -> None:
    forge = APP / "Contents/Resources/forge"
    folder = WORK / "devices-check"
    shutil.rmtree(folder, ignore_errors=True)
    done = run(
        [str(forge / "runtime/bin/python3"), "-c", CRYPTO],
        timeout=120,
        env={
            **os.environ,
            "PYTHONPATH": f"{forge / 'shared'}:{forge}",
            "FORGE_DEVICES_DIR": str(folder),
        },
    )
    try:
        got = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {}
    (OUT / "crypto.json").write_text(json.dumps(got, indent=2) + one_line(done.stderr))
    want = "48.0.1" if TARGET == "macos-x64" else "50.0.2"
    verdict(
        got.get("cryptography") == want,
        "the cryptography this Mac's download pins",
        f"{got.get('cryptography')} (pinned {want})",
    )
    verdict(
        bool(
            got.get("provider", [""])[0] == "cryptography"
            and got.get("pdf_locked")
            and got.get("pdf_wrong_password") == 0
            and got.get("pdf_opened")
        ),
        "password PDFs lock and open",
        json.dumps(got),
    )
    verdict(
        bool(got.get("cert_p256")) and got.get("key_private") == "0o600",
        "Devices makes its P-256 certificate",
        one_line(done.stderr, 200),
    )


# -- 6. for information --------------------------------------------------------


def quarantined_open(app: Path) -> None:
    """What a person who skips the README's step sees: the downloaded,
    still-flagged app double-clicked."""
    step("quarantined open")
    copy = WORK / "q/Forge.app"
    run(["ditto", str(app), str(copy)], timeout=900)
    quarantine(copy)
    done = run(["open", str(copy)], timeout=60)
    time.sleep(15)
    screenshot("quarantined-open")
    note(
        "INFO",
        "quarantined app opened directly",
        f"open exit {done.returncode}; Forge "
        + ("started (Gatekeeper let it)" if hub_up() else "did not start")
        + " (quarantined-open.png)",
    )
    stop_all()
    close_gatekeeper_alerts()


ENTITLEMENTS = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>com.apple.security.cs.allow-unsigned-executable-memory</key><true/>
<key>com.apple.security.cs.disable-library-validation</key><true/>
</dict></plist>
"""


def hardened_signature() -> None:
    step("ad hoc hardened signature")
    signed = WORK / "signed/Forge.app"
    run(["ditto", str(APP), str(signed)], timeout=900)
    ent = WORK / "ent.plist"
    ent.write_text(ENTITLEMENTS)
    sign = ["codesign", "--force", "-s", "-", "--options", "runtime"]
    for path in signed.rglob("*"):
        if path.is_file() and not path.is_symlink():
            with open(path, "rb") as f:
                if f.read(4) in MACHO:
                    run([*sign, "--entitlements", str(ent), str(path)], timeout=60)
    run([*sign, "--entitlements", str(ent), str(signed)], timeout=300)
    strict = run(
        ["codesign", "--verify", "--deep", "--strict", str(signed)], timeout=600
    )
    home = WORK / "home-signed"
    home.mkdir(parents=True, exist_ok=True)
    smoke = run(
        [
            str(signed / "Contents/MacOS/Forge"),
            "--smoke",
            "--window",
            "none",
            "--apps",
            "notes,office,files,pdf,devices",
            "--report",
            str(OUT / "smoke-hardened.json"),
        ],
        timeout=900,
        env={**os.environ, "HOME": str(home)},
    )
    stop_all()
    note(
        "INFO",
        "ad hoc hardened-runtime signature (Developer ID's shape)",
        f"verify exit {strict.returncode}, smoke of 5 apps exit {smoke.returncode}",
    )


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    plan = json.loads((HERE / "expected.json").read_text())[TARGET]
    product = run(["sw_vers"], timeout=20).stdout
    note(
        "INFO",
        "runner",
        f"{TARGET} on {one_line(product)}, {ARCH},"
        f" Gatekeeper {one_line(run(['spctl', '--status'], timeout=20).stdout)}",
    )
    new = fetch(plan["new"], WORK / "new")
    old = fetch(plan["old"], WORK / "old")
    run(["tar", "-xzf", str(old), "-C", str(old.parent)], timeout=900)
    app = unpack_like_finder(new)
    file_checks(app)
    stop_all()
    first_run_and_error_checks(
        old.parent / "Forge/Forge.app", app, plan["new"]["version"]
    )
    stop_all()
    update_path(old.parent / "Forge/Forge.app", app, plan["new"]["version"])
    stop_all()
    install(app)
    crypto_paths()
    every_app()
    quarantined_open(app)
    hardened_signature()
    for log in (Path.home() / "Library/Logs/Forge").glob("*.log"):
        shutil.copy(log, OUT / f"user-{log.name}")
    lines = (OUT / "results.txt").read_text().splitlines()
    fails = [line for line in lines if line.startswith("FAIL")]
    note("INFO", "done", f"{len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

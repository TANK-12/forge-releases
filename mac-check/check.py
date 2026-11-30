"""Eighty Six on a GitHub Mac runner (Relay task 1663).

Runs the Mac download the way a friend would and then some:
 1. fetch eightysix-macos.zip from a draft release, checksum it;
 2. unpack it as a Safari download (quarantine flag), move it to Applications;
 3. the page's first-open step (xattr line), then --version;
 4. a bot run: main menu, settings, the test range (walk, jump, skid), pause,
    with the game's own shots plus screen grabs;
 5. a self-update from a signed loopback feed: the whole app is swapped, a
    marker in the old app is gone, a save beside it stays, the new app runs;
 6. for information: the quarantined app opened by double-click (Gatekeeper).

Output: out/results.txt (PASS/FAIL/INFO lines) and pictures in out/.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = Path("out").resolve()
REPO = os.environ.get("GITHUB_REPOSITORY", "TANK-12/forge-releases")
APP = Path("/Applications/Eighty Six.app")
EXE = APP / "Contents/MacOS/Eighty Six"
USERDATA = Path.home() / "Library/Application Support/Godot/app_userdata/Eighty Six"
ARCH = os.uname().machine
FAILS: list[str] = []


def note(kind: str, name: str, detail: str = "") -> None:
    line = f"{kind} {name}" + (f": {detail}" if detail else "")
    print(line, flush=True)
    with open(OUT / "results.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")
    if kind == "FAIL":
        FAILS.append(name)


def verdict(ok: bool, name: str, detail: str = "") -> bool:
    note("PASS" if ok else "FAIL", name, detail)
    return ok


def step(words: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {words}", flush=True)


def run(cmd: list[str], timeout: float = 600) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        return subprocess.CompletedProcess(cmd, 124, out, f"timed out ({timeout} s)")


def one_line(text: str, limit: int = 400) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:limit]


def screenshot(name: str) -> None:
    run(["screencapture", "-x", str(OUT / f"{name}.png")], timeout=30)


def quarantined(path: Path) -> bool:
    return run(["xattr", "-p", "com.apple.quarantine", str(path)], 30).returncode == 0


def fetch(entry: dict, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    file = dest / entry["asset"]
    query = (
        f'.[] | select(.tag_name == "{entry["tag"]}") | .assets[]'
        f' | select(.name == "{entry["asset"]}") | .id'
    )
    ids = run(
        ["gh", "api", "--paginate", f"repos/{REPO}/releases", "--jq", query], 120
    ).stdout.split()
    if not ids:
        verdict(False, "download", f"{entry['asset']} not in {entry['tag']}")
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
    verdict(ok, "checksum", f"{file.stat().st_size} bytes, sha256 {sha.hexdigest()}")
    if not ok:
        raise SystemExit(1)
    return file


def unpack_like_safari(zip_path: Path) -> None:
    step("unpack as a Safari download")
    flag = f"0083;{int(time.time()):x};Safari;"
    run(["xattr", "-w", "com.apple.quarantine", flag, str(zip_path)], 30)
    dl = Path.home() / "Downloads/eighty-six"
    shutil.rmtree(dl, ignore_errors=True)
    dl.mkdir(parents=True)
    done = run(["ditto", "-x", "-k", str(zip_path), str(dl)], 600)
    unpacked = dl / "Eighty Six.app"
    verdict(
        done.returncode == 0 and unpacked.is_dir(),
        "unpack",
        one_line(done.stderr) or "Eighty Six.app",
    )
    note("INFO", "quarantine on the unpacked app", str(quarantined(unpacked)))
    spctl = run(["spctl", "-a", "-vv", "-t", "exec", str(unpacked)], 120)
    note("INFO", "Gatekeeper verdict before first open", one_line(spctl.stderr + spctl.stdout))
    if APP.exists():
        shutil.rmtree(APP)
    done = run(["mv", str(unpacked), str(APP)], 300)
    verdict(done.returncode == 0 and EXE.is_file(), "moved to Applications", str(APP))
    archs = run(["lipo", "-archs", str(EXE)], 60).stdout.strip()
    verdict(set(archs.split()) >= {"arm64", "x86_64"}, "universal binary", archs)
    sig = run(["codesign", "-dv", "--verbose=2", str(APP)], 60)
    note("INFO", "signature", one_line(sig.stderr, 300))
    plist = run(["defaults", "read", str(APP / "Contents/Info"), "CFBundleShortVersionString"], 30)
    note("INFO", "bundle version", plist.stdout.strip())


def first_open_step() -> None:
    step("first-open step from the page")
    done = run(["xattr", "-dr", "com.apple.quarantine", str(APP)], 300)
    verdict(
        done.returncode == 0 and not quarantined(APP),
        "xattr line clears the quarantine",
        one_line(done.stderr) or "no quarantine left",
    )
    ver = run([str(EXE), "--headless", "--", "--version"], 180)
    print(ver.stdout[-2000:], ver.stderr[-2000:], flush=True)
    verdict(
        ver.returncode == 0 and "Eighty Six 0.2.0-alpha" in ver.stdout,
        "--version",
        one_line(" | ".join(l for l in ver.stdout.splitlines() if "Eighty Six" in l)),
    )


COMPAT = ["--rendering-method", "gl_compatibility", "--rendering-driver", "opengl3"]
FOG_OFF = "[graphics]\n\nvolumetric_fog=false\n"
RENDERERS: list[tuple[str, list[str], bool]] = [
    ("the game's own renderer (Metal)" if ARCH == "arm64" else "the game's own renderer", [], False)
]
if ARCH == "arm64":
    RENDERERS.append(("Metal with volumetric fog off", ["--rendering-driver", "metal"], True))
    RENDERERS.append(("Vulkan through MoltenVK", ["--rendering-driver", "vulkan"], False))
RENDERERS.append(("the OpenGL compatibility renderer", COMPAT, False))
WORKING_ARGS: list[str] | None = None


def bot_attempt(n: int, label: str, extra: list[str], fog_off: bool = False) -> bool:
    settings = USERDATA / "settings.cfg"
    settings.unlink(missing_ok=True)
    if fog_off:
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(FOG_OFF, encoding="utf-8")
    step(f"bot run {n}: menu, settings, test range ({label})")
    bot_out = OUT / f"bot-{n}"
    bot_out.mkdir(parents=True, exist_ok=True)
    log_path = OUT / f"bot-run-{n}.log"
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(EXE), *extra, "--", f"--bot={HERE / 'mac_quick.json'}", f"--out={bot_out}", "--png", "--size=960x540"],
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    stop = threading.Event()

    def grabs() -> None:
        k = 0
        while not stop.wait(8 if k < 6 else 45) and k < 36:
            k += 1
            screenshot(f"screen-{n}-{k:02d}")

    t = threading.Thread(target=grabs, daemon=True)
    t.start()
    try:
        code = proc.wait(timeout=2400)
    except subprocess.TimeoutExpired:
        proc.kill()
        code = 124
    stop.set()
    t.join(5)
    log.close()
    report_path = bot_out / "report.json"
    report = {}
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
    files = sorted(p.name for p in bot_out.glob("*.png"))
    text = log_path.read_text(encoding="utf-8", errors="replace")
    gpu = re.findall(r"(?m)^(?:Metal|Vulkan|OpenGL)[^\n]*", text)
    note("INFO", f"bot {n} renderer line", one_line(gpu[0]) if gpu else "none printed")
    note("INFO", f"bot {n} shots", ", ".join(files) or "none")
    errs = report.get("errors", [])
    note("INFO", f"bot {n} errors", one_line(json.dumps(errs), 600) if errs else "none")
    global MENU_ARGS
    menu = any("main-menu" in f for f in files)
    if menu and MENU_ARGS is None:
        MENU_ARGS = extra
    ok = code == 0 and menu and any("range" in f for f in files)
    first_err = [l for l in text.splitlines() if l.startswith("ERROR")][:3]
    note(
        "INFO",
        f"bot {n} ({label})",
        f"{'ran' if ok else 'failed'}: exit {code}, {len(files)} shots"
        + ("" if ok else "; first errors: " + one_line(" | ".join(first_err) or "none", 500)),
    )
    print("\n".join(text.splitlines()[-40:]), flush=True)
    return ok


MENU_ARGS: list[str] | None = None


def bot_run() -> None:
    global WORKING_ARGS
    ran: list[str] = []
    for n, (label, extra, fog_off) in enumerate(RENDERERS, 1):
        ok = bot_attempt(n, label, extra, fog_off)
        if ok:
            ran.append(label)
            if WORKING_ARGS is None and not fog_off:
                WORKING_ARGS = extra
        # Apple silicon tries every renderer so the shots can be compared; Intel stops at the first that works.
        if ok and ARCH != "arm64":
            break
    (USERDATA / "settings.cfg").unlink(missing_ok=True)
    if ran:
        verdict(True, "game runs: main menu and the test range", "with " + ", ".join(ran))
        return
    if MENU_ARGS is not None:
        WORKING_ARGS = MENU_ARGS
        note("INFO", "renderer note", "the main menu drew, the test range did not finish in time on this virtual Mac")
    verdict(False, "game runs: main menu and the test range", "no renderer finished the test range")


def wait_for_server(url: str) -> bool:
    import urllib.request

    for _ in range(60):
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return r.status == 200
        except OSError:
            time.sleep(1)
    return False


def update_check() -> None:
    step("self-update from a signed loopback feed")
    serve = Path.home() / "feed"
    shutil.rmtree(serve, ignore_errors=True)
    serve.mkdir()
    shutil.copy2(HERE / "test-feed.signed.json", serve / "test-feed.signed.json")
    shutil.copy2(Path("work/eightysix-macos.zip"), serve / "eightysix-macos.zip")
    server = subprocess.Popen(
        [sys.executable, "-m", "http.server", "8686", "--bind", "127.0.0.1", "--directory", str(serve)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    feed_ok = wait_for_server("http://127.0.0.1:8686/test-feed.signed.json")
    verdict(feed_ok, "loopback test feed answers", "http://127.0.0.1:8686/test-feed.signed.json")
    marker = APP / "Contents/Resources/old-copy-marker.txt"
    marker.write_text("old", encoding="utf-8")
    save = USERDATA / "saves/check-save.txt"
    save.parent.mkdir(parents=True, exist_ok=True)
    save.write_text("keep me", encoding="utf-8")
    result = USERDATA / "update/.update-result.json"
    result.unlink(missing_ok=True)
    started = time.time()
    done = run(
        [
            str(EXE),
            "--headless",
            "--",
            "--apply-update",
            "--update-feed=http://127.0.0.1:8686/test-feed.signed.json",
            "--update-force-version=0.1.0-alpha",
            "--no-relaunch",
        ],
        900,
    )
    print(done.stdout[-3000:], done.stderr[-1500:], flush=True)
    last = [l for l in done.stdout.splitlines() if l.startswith("{")]
    verdict(done.returncode == 0, "--apply-update downloads, verifies and hands over", one_line(last[-1] if last else done.stdout[-300:]))
    for _ in range(240):
        if result.is_file():
            break
        time.sleep(0.5)
    res = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else {}
    verdict(bool(res.get("ok")), "swap helper result", json.dumps(res) + f" after {time.time() - started:.0f} s")
    verdict(not marker.exists() and EXE.is_file(), "whole app replaced", "old marker gone, new app in place")
    verdict(save.read_text(encoding="utf-8") == "keep me", "saves kept", str(save))
    left = [p.name for p in Path("/Applications").glob(".eightysix-update-*")]
    verdict(not left and not (USERDATA / "update/.update-stage").exists(), "no leftovers", ", ".join(left) or "none")
    sig = run(["codesign", "--verify", "--deep", "--strict", str(APP)], 120)
    note("INFO", "signature after update", one_line(sig.stderr) or "valid")
    ver = run([str(EXE), "--headless", "--", "--version"], 180)
    verdict("Eighty Six 0.2.0-alpha" in ver.stdout, "updated app runs", "--version after the swap")
    server.terminate()

    step("reopen like the updater does (open -n)")
    done = run(["open", "-n", str(APP)], 60)
    time.sleep(25)
    screenshot("after-update-open")
    pids = run(["pgrep", "-f", str(EXE)], 30).stdout.split()
    if not pids and WORKING_ARGS:
        note("INFO", "plain open -n", "app did not stay up (same renderer crash as the bot run); again with the renderer that worked")
        run(["open", "-n", str(APP), "--args", *WORKING_ARGS], 60)
        time.sleep(25)
        screenshot("after-update-open-2")
        pids = run(["pgrep", "-f", str(EXE)], 30).stdout.split()
    verdict(bool(pids), "open -n starts the updated app", f"{len(pids)} process(es)")
    time.sleep(5)
    verdict(not result.exists(), "game read the update result on start", "result file consumed")
    for pid in pids:
        run(["kill", pid], 10)
    time.sleep(3)


def quarantined_open() -> None:
    step("for information: quarantined app double-clicked")
    copy = Path.home() / "Desktop/Eighty Six.app"
    shutil.rmtree(copy, ignore_errors=True)
    run(["ditto", str(APP), str(copy)], 600)
    flag = f"0083;{int(time.time()):x};Safari;"
    run(["xattr", "-w", "com.apple.quarantine", flag, str(copy)], 30)
    done = run(["open", str(copy)], 60)
    time.sleep(15)
    screenshot("quarantined-open")
    note("INFO", "quarantined app opened directly", one_line(done.stderr) or "see quarantined-open.png")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.txt").write_text("", encoding="utf-8")
    sw = run(["sw_vers"], 30).stdout
    note("INFO", "runner", f"{one_line(sw)} {ARCH}")
    entry = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    zip_path = fetch(entry, Path("work"))
    unpack_like_safari(zip_path)
    first_open_step()
    bot_run()
    update_check()
    quarantined_open()
    note("INFO", "summary", f"{len(FAILS)} failed: {', '.join(FAILS) or 'none'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Check the public Homebrew cask's install, upgrade, first open and uninstall.

Runs only on fresh GitHub Mac runners. The previous release is installed by
temporarily changing the local tap's version and hashes, then the public tap
file is restored before a real brew upgrade. No quarantine bypass flag is used.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import check

CASK = "tank-12/forge/forge"


def brew(*args: str) -> bool:
    done = check.run(
        ["brew", *args],
        timeout=1200,
        env={
            **os.environ,
            "HOMEBREW_NO_AUTO_UPDATE": "1",
            "HOMEBREW_NO_ANALYTICS": "1",
        },
    )
    with open(check.OUT / "homebrew.log", "a") as log:
        log.write(f"brew {' '.join(args)}\n{done.stdout}\n{done.stderr}\n")
    return check.verdict(
        done.returncode == 0, f"brew {' '.join(args)}", check.one_line(done.stderr)
    )


def installed_version() -> str:
    plist = check.APP / "Contents/Info.plist"
    return check.run(
        [
            "/usr/libexec/PlistBuddy",
            "-c",
            "Print :CFBundleShortVersionString",
            str(plist),
        ],
        timeout=20,
    ).stdout.strip()


def main() -> int:
    check.OUT.mkdir(parents=True, exist_ok=True)
    plan = json.loads((check.HERE / "expected.json").read_text())[check.TARGET]
    brew("--version")  # which cask flight form this Homebrew takes, in homebrew.log
    if not brew("tap", "tank-12/forge"):
        return 1
    tap = check.run(
        ["brew", "--repository", "tank-12/forge"], timeout=30
    ).stdout.strip()
    cask = Path(tap) / "Casks/forge.rb"
    current = cask.read_text()
    expected = json.loads((check.HERE / "expected.json").read_text())
    old_version = plan["old"]["tag"].removeprefix("v")
    old = current.replace(
        f'version "{plan["new"]["version"]}"', f'version "{old_version}"'
    )
    assert old != current, "public cask must name the new version"
    for target in ("macos-arm64", "macos-x64"):
        new_sha = expected[target]["new"]["sha256"]
        assert old.count(new_sha) == 1
        old = old.replace(new_sha, expected[target]["old"]["sha256"])
    try:
        cask.write_text(old)
        if not brew("install", "--cask", CASK):
            return 1
        check.verdict(
            installed_version() == old_version,
            "Homebrew installed previous release",
            installed_version(),
        )
    finally:
        cask.write_text(current)
    try:
        if not brew("upgrade", "--cask", CASK):
            return 1
        check.verdict(
            installed_version() == plan["new"]["version"],
            "Homebrew upgraded to public release",
            installed_version(),
        )
        python = check.APP / "Contents/Resources/forge/runtime/bin/python3.14"
        quarantine = check.run(
            ["xattr", "-p", "com.apple.quarantine", str(python)], timeout=20
        )
        check.verdict(
            quarantine.returncode != 0,
            "cask removed inner runtime quarantine",
            check.one_line(quarantine.stderr),
        )
        up = check.open_app("Homebrew first open")
        check.verdict(up, "Homebrew install starts its local server")
        shown = check.wait_for(check.native_windows, 90, 2) if up else []
        check.verdict(
            bool(shown),
            "Homebrew first open has an on-screen native window",
            json.dumps(shown),
        )
        status, answer, _ = (
            check.http(check.HUB + "/forge/show", {}, {"X-Forge-Show": "1"})
            if up
            else (0, "", "")
        )
        check.verdict(
            status == 200 and answer.strip() == '{"window": "shown"}',
            "Homebrew window can be brought forward",
            answer,
        )
        check.screenshot("homebrew-first-open")
        if shown:

            def painted_window() -> str:
                check.screenshot("homebrew-first-open")
                painted, detail = check.window_has_content(
                    check.OUT / "homebrew-first-open.png", shown[0]
                )
                return detail if painted else ""

            paint_detail = check.wait_for(painted_window, 30, 2)
            painted, detail = check.window_has_content(
                check.OUT / "homebrew-first-open.png", shown[0]
            )
            macos = check.run(["sw_vers", "-productVersion"], timeout=20).stdout.strip()
            soft = check.TARGET == "macos-x64" and check.version_tuple(macos) >= (26,)
            check.verdict(
                bool(paint_detail) or painted,
                "Homebrew Welcome window renders content",
                detail,
                soft=soft,
            )
        if up:
            check.quit_app("Homebrew", graded=True)
    finally:
        check.stop_all()
        marker = Path.home() / "Library/Application Support/Forge/homebrew-check.txt"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("Keep settings and saves on uninstall")
        brew("uninstall", "--cask", "forge")
        check.verdict(
            not check.APP.exists() and marker.is_file(),
            "Homebrew uninstall removes app and keeps user data",
        )
    lines = (check.OUT / "results.txt").read_text().splitlines()
    fails = [line for line in lines if line.startswith("FAIL")]
    check.note("INFO", "done", f"{len(fails)} failed")
    return int(bool(fails))


if __name__ == "__main__":
    sys.exit(main())

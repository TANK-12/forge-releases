"""Exercise the shipped Mac guide, Gemini native installer and Google login link.

Uses only dummy API key data. Stops at Google's sign-in link: authenticating
an actual account and asking a paid model are outside this unattended check.
Run with the bundled Python, which already includes websockets.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

import check as mac


class Browser:
    """One disposable headless Chrome page for the real bundled guide."""

    def __init__(self, url: str) -> None:
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        last_error: Exception | None = None
        for _ in range(3):
            try:
                self._open_once(chrome, url)
                return
            except Exception as exc:  # noqa: BLE001  # retry disposable Chrome startup
                last_error = exc
                mac.note("INFO", "headless Chrome restarted", str(exc))
                self.close()
        assert last_error is not None
        raise last_error

    def _open_once(self, chrome: str, url: str) -> None:
        self.profile = tempfile.TemporaryDirectory(
            prefix="forge-ai-ui-", ignore_cleanup_errors=True
        )
        self.process = subprocess.Popen(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--disable-dev-shm-usage",
                "--disable-extensions",
                "--disable-background-networking",
                "--no-first-run",
                "--no-default-browser-check",
                "--remote-debugging-port=0",
                f"--user-data-dir={self.profile.name}",
                "--window-size=1280,1000",
                url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        endpoint = Path(self.profile.name) / "DevToolsActivePort"
        port = mac.wait_for(
            lambda: (
                endpoint.read_text().splitlines()[0].strip()
                if endpoint.is_file() and endpoint.read_text().splitlines()
                else ""
            ),
            45,
            0.2,
        )
        if not port:
            raise RuntimeError("Headless Chrome did not publish DevToolsActivePort")

        def find_page() -> dict | None:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/json/list", timeout=5
                ) as response:
                    pages = json.load(response)
            except (OSError, ValueError):
                return None
            return next(
                (
                    item
                    for item in pages
                    if item.get("type") == "page" and item.get("webSocketDebuggerUrl")
                ),
                None,
            )

        page = mac.wait_for(find_page, 45, 0.5)
        if not page:
            raise RuntimeError("Headless Chrome page target did not answer")
        self.socket = connect(page["webSocketDebuggerUrl"], open_timeout=30)
        self.number = 0
        self.call("Page.enable")
        # On the Intel macOS 15 runner Chrome's page sometimes never fetches
        # its URL (the guide's log shows no page request) and every later
        # call hangs: a page that has not loaded in 45 s gets a new Chrome.
        if not mac.wait_for(lambda: self.loaded(url), 45, 1):
            raise RuntimeError("Headless Chrome never loaded the guide page")

    def loaded(self, url: str) -> bool:
        try:
            result = self.call(
                "Runtime.evaluate",
                {
                    "expression": "document.readyState + ' ' + location.href",
                    "returnByValue": True,
                },
                timeout=10,
            )
        except (TimeoutError, RuntimeError, OSError):
            return False
        value = str((result.get("result") or {}).get("value") or "")
        state, _, href = value.partition(" ")
        return state == "complete" and href.startswith(url.split("#", 1)[0])

    def call(
        self, method: str, params: dict | None = None, timeout: float = 360
    ) -> dict:
        self.number += 1
        self.socket.send(
            json.dumps({"id": self.number, "method": method, "params": params or {}})
        )
        while True:
            message = json.loads(self.socket.recv(timeout=timeout))
            if message.get("id") == self.number:
                if message.get("error"):
                    raise RuntimeError(str(message["error"]))
                return message.get("result") or {}

    def js(self, expression: str):
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
        )
        if result.get("exceptionDetails"):
            raise RuntimeError(str(result["exceptionDetails"]))
        return (result.get("result") or {}).get("value")

    def shot(self, name: str) -> None:
        image = self.call("Page.captureScreenshot", {"format": "png"})
        (mac.OUT / name).write_bytes(base64.b64decode(image["data"]))

    def close(self) -> None:
        if hasattr(self, "socket"):
            try:
                self.socket.close()
            except OSError:
                pass
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
        shutil.rmtree(self.profile.name, ignore_errors=True)
        self.profile.cleanup()


def why_not_started(tok: str, name: str, port: int) -> None:
    """What the hub says about an app that never answered, and who holds
    its port, kept beside the logs for the next look."""
    _, status, _ = mac.http(f"{mac.HUB}/hub/status.js?t={tok}")
    found = re.search(r"window\.FORGE_STATUS = (.*?);\n", status)
    try:
        entry = json.loads(found.group(1)).get(name) if found else None
    except ValueError:
        entry = None
    held = mac.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], timeout=20)
    url = mac.app_url(tok, name)
    probe = mac.http(url + "/api/guide", timeout=10) if url else (0, "", "")
    (mac.OUT / f"ai-{name}-not-started.txt").write_text(
        f"bridge answers: {mac.STARTS}\napp url: {url!r}\n"
        f"probe: {probe[0]} {probe[1][:500]}\n\nlsof :{port}\n{held.stdout}"
        f"{held.stderr}\n\nstatus of {name}:\n{json.dumps(entry, indent=1)}\n"
    )


def main() -> int:
    mac.stop_all()
    if not mac.verdict(mac.open_app("AI setup"), "AI setup native Forge starts"):
        return 1
    browser: Browser | None = None
    try:
        token = mac.token()
        guide = mac.started(token, "guide", "/api/guide")
        if not mac.verdict(bool(guide), "Setup guide backend starts on Mac"):
            why_not_started(token, "guide", 8423)
            return 1
        status, text, _ = mac.http(guide + "/api/guide")
        steps = {step["id"] for step in json.loads(text).get("steps", [])}
        mac.verdict(
            status == 200 and {"ai-keys", "ai-plans", "local-ai"} <= steps,
            "Mac first-run guide offers keys, plans and local AI",
        )
        browser = Browser(guide + "/#step=ai-plans")
        tile = "[...document.querySelectorAll('.tile')].find(tile => /Google/.test(tile.querySelector('h3')?.textContent || ''))"
        visible = mac.wait_for(lambda: browser.js(f"!!({tile})"), 30, 0.5)
        mac.verdict(bool(visible), "Gemini plan has a visible sign-in button")
        # a fresh Mac has no Claude sign-in, so its card must offer one
        # (Relay task 1826: it said "Signed in" and hid the button)
        claude = "[...document.querySelectorAll('.tile')].find(tile => (tile.querySelector('h3')?.textContent || '').trim() === 'Claude')"
        offer = browser.js(
            f"(t => !!t && /Not signed in/.test(t.textContent) && [...t.querySelectorAll('button')].some(b => b.textContent.trim() === 'Sign in'))({claude})"
        )
        mac.verdict(
            bool(offer), "Fresh Mac: Claude plan says not signed in and offers Sign in"
        )
        browser.shot("ai-plans-before.png")
        browser.js(f"({tile}).querySelector('button').click()")

        def gemini_state() -> str:
            assert browser is not None
            href = browser.js(
                f"({tile})?.querySelector('a[href^=\"https://accounts.google.com/\"]')?.getAttribute('href') || ''"
            )
            if href:
                return str(href)
            failed = browser.js(
                f"[...(({tile})?.querySelectorAll('button') || [])].some(b => b.textContent.trim() === 'Try again')"
            )
            return "FAILED" if failed else ""

        outcome = mac.wait_for(gemini_state, 300, 1)
        got = bool(outcome and outcome != "FAILED")
        detail = (
            "Google link shown, without using any account or paid model"
            if got
            else str(
                browser.js(
                    f"({tile})?.querySelector('[role=\"status\"]')?.textContent || ''"
                )
                or "No Google link shown"
            )
        )
        mac.verdict(
            got,
            "Gemini installs and reaches Google's real sign-in link",
            detail,
        )
        browser.shot("ai-gemini-signin.png")
        status, _, _ = mac.http(
            guide + "/api/ai/plan",
            {"account": "gemini", "action": "cancel"},
            {"X-Forge": "1"},
        )
        mac.verdict(status == 200, "Gemini sign-in can be cancelled")
        executable = Path.home() / ".local/bin/agy"
        binary = mac.run(["file", "-L", str(executable)], timeout=20)
        expected = "arm64" if mac.TARGET == "macos-arm64" else "x86_64"
        mac.verdict(
            "Mach-O" in binary.stdout and expected in binary.stdout,
            "Gemini helper is native for this Mac",
            mac.one_line(binary.stdout),
        )
        browser.js("location.hash = 'step=ai-keys'")
        ready = mac.wait_for(
            lambda: browser.js("!!document.querySelector('#key-text')"), 30, 0.5
        )
        mac.verdict(bool(ready), "Gemini API key setup is visible on Mac")
        browser.shot("ai-key-before.png")
        fake_key = "AIza" + "0" * 35
        browser.js(
            "document.querySelector('#key-service').value = 'gemini'; document.querySelector('#key-service').dispatchEvent(new Event('change')); document.querySelector('#key-text').value = "
            + json.dumps(fake_key)
            + "; document.querySelector('form.key input[required][type=checkbox]').checked = true; document.querySelector('form.key').requestSubmit();"
        )
        saved = mac.wait_for(
            lambda: browser.js(
                "[...document.querySelectorAll('.tile.ok')].some(tile => /Key .*locked on this computer/.test(tile.textContent))"
            ),
            30,
            0.5,
        )
        mac.verdict(
            bool(saved),
            "Gemini API key saves through the real Mac guide",
            "Dummy test value only; no request sent to Google",
        )
        body = browser.js("document.body.innerText") or ""
        mac.verdict(fake_key not in body, "Saved API key is not echoed in the guide")
        browser.shot("ai-key-saved.png")
    finally:
        if browser is not None:
            browser.close()
        mac.quit_app("AI setup", graded=True)
        for log in (Path.home() / "Library/Logs/Forge").glob("*.log"):
            shutil.copy(log, mac.OUT / f"ai-user-{log.name}")
    return (
        1
        if any(
            line.startswith("FAIL")
            for line in (mac.OUT / "results.txt").read_text().splitlines()
        )
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())

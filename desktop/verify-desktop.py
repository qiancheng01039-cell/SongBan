import socket
import subprocess
import time
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
APP = (
    Path(sys.argv[1])
    if len(sys.argv) > 1
    else ROOT / "dist" / "win-unpacked" / "Guardian of Your Health.exe"
)
SCREENSHOT = ROOT / ("qa-installed.png" if len(sys.argv) > 1 else "qa-desktop.png")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> None:
    if not APP.exists():
        raise SystemExit(f"Windows application not found: {APP}")

    port = free_port()
    process = subprocess.Popen(
        [
            str(APP),
            f"--remote-debugging-port={port}",
            "--remote-allow-origins=*",
        ],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )

    try:
        with sync_playwright() as playwright:
            browser = None
            last_error = None
            for _ in range(40):
                try:
                    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                    break
                except Exception as error:
                    last_error = error
                    time.sleep(0.25)
            if browser is None:
                raise RuntimeError(f"Could not connect to Electron CDP: {last_error}")

            page = next(
                page
                for context in browser.contexts
                for page in context.pages
                if page.url.startswith("file://") or page.url.startswith("http://127.0.0.1")
            )
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_selector("iframe.legacy-prototype")
            frame = page.frame_locator("iframe.legacy-prototype")
            frame.locator("body").wait_for(state="visible")
            body_text = frame.locator("body").text_content() or ""
            for expected in ["今日总览", "健康记录", "趋势分析", "健康管家", "我的设置"]:
                assert expected in body_text, expected

            status = page.evaluate("window.healthDesktop.getStatus()")
            assert status["schemaVersion"] == 1
            assert status["databasePath"].endswith("guardian-health.sqlite3")
            assert status["secureStorageAvailable"] is True

            snapshot = page.evaluate("window.healthDesktop.loadSnapshot()")
            assert snapshot["schemaVersion"] == 1
            assert isinstance(snapshot["records"]["body"], list)

            page.screenshot(path=str(SCREENSHOT), full_page=True)
            browser.close()
            print(f"PASS: Windows app, IPC, SQLite, prototype UI ({SCREENSHOT.name})")
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


if __name__ == "__main__":
    main()

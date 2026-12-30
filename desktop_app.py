#!/usr/bin/env python3
"""
TailorFlow Desktop App Wrapper (Fixed: single native window + health wait)
"""
import threading
import time
import urllib.request
import webbrowser

import server as tf_server

URL = f"http://127.0.0.1:{tf_server.PORT}"


def wait_for_server(timeout_s: float = 8.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(URL + "/api/health", timeout=1.0) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def run_backend():
    tf_server.main(open_browser=False)


def main():
    t = threading.Thread(target=run_backend, daemon=True)
    t.start()
    wait_for_server(8.0)
    try:
        import webview  # type: ignore
        webview.create_window(
            "TailorFlow — Tailor Shop & Inventory Desktop",
            URL,
            width=1280,
            height=820,
            min_size=(960, 620),
        )
        webview.start()
    except Exception:
        webbrowser.open(URL)
        try:
            while t.is_alive():
                time.sleep(1.0)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

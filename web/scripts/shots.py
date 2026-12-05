"""웹 화면 스크린샷: Chrome 헤드리스를 DevTools 프로토콜로 조종해 로그인 상태·다크 모드·아이폰·큰 글씨를 재현한다.

사용 (저장소 루트에서, 백엔드 api가 web/dist를 서빙 중일 때):
  backend/.venv/bin/python web/scripts/shots.py --origin http://127.0.0.1:8765 --token-file <토큰 파일> --out design/screenshots
필요: Google Chrome, websocket-client (backend/requirements-dev.txt)
토큰은 텔레그램 /link 코드로 받은 액세스 토큰. 파일로만 넘기고 출력하지 않는다.
"""
from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import websocket

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
IPHONE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")
PORT = 9333


class Page:
    def __init__(self, ws_url: str):
        self.ws = websocket.create_connection(ws_url, timeout=30)
        self.n = 0

    def cmd(self, method: str, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr: str):
        return self.cmd("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True).get("result", {}).get("value")

    def go(self, url: str, settle: float = 1.6):
        self.cmd("Page.navigate", url=url)
        time.sleep(settle)


def shoot(page: Page, origin: str, token: str | None, path: str, out: Path, *, w: int, h: int, dpr: float, mobile: bool,
          dark: bool, big_text: bool = False, full: bool = False, before=None):
    page.cmd("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=dpr, mobile=mobile)
    page.cmd("Emulation.setUserAgentOverride", userAgent=IPHONE_UA if mobile else "")
    page.cmd("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark" if dark else "light"},
                                                      {"name": "prefers-reduced-motion", "value": "reduce"}])
    page.go(origin + "/login", settle=0.6)
    page.js("sessionStorage.clear()")  # 쓰던 규칙 초안이 다음 장면에 섞이지 않게
    page.js(f"localStorage.setItem('cgvw.token', {json.dumps(token)})" if token else "localStorage.clear()")
    page.go(origin + path)
    if big_text:
        page.js("document.documentElement.style.fontSize = '200%'")
        time.sleep(0.4)
    if before:
        before(page)
    if full:
        hgt = page.js("Math.ceil(document.documentElement.scrollHeight)")
        page.cmd("Emulation.setDeviceMetricsOverride", width=w, height=max(h, int(hgt)), deviceScaleFactor=dpr, mobile=mobile)
        time.sleep(0.3)
    data = page.cmd("Page.captureScreenshot", format="png")["data"]
    out.write_bytes(base64.b64decode(data))
    print("저장:", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--origin", default="http://127.0.0.1:8765")
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--out", default="design/screenshots")
    ap.add_argument("--only", default="", help="쉼표로 구분한 이름만 찍기")
    a = ap.parse_args()
    token = Path(a.token_file).read_text().strip()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    prof = tempfile.mkdtemp(prefix="cgvw-shots-")
    chrome = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={prof}",
                               "--no-first-run", "--hide-scrollbars", "--force-color-profile=srgb", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json").read())
                ws = next(t["webSocketDebuggerUrl"] for t in targets if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        page = Page(ws)
        page.cmd("Page.enable")
        page.cmd("Runtime.enable")

        def pick_movie_then(step_clicks: int):
            """단계마다 목록의 첫 항목을 고르고 '다음'을 눌러 step_clicks번째 단계까지 간다."""
            def f(p: Page):
                for _ in range(step_clicks):
                    p.js("""(() => { const lists = [...document.querySelectorAll('.editor__body .checklist')];
                             const box = lists.at(-1); const input = box && box.querySelector('input:not(:checked)');
                             if (box && !box.querySelector('input:checked')) input && input.click(); })()""")
                    time.sleep(0.4)
                    p.js("document.querySelector('.actionbar .btn--primary').click()")
                    time.sleep(1.0)
            return f

        M = dict(w=390, h=844, dpr=2, mobile=True)
        D = dict(w=1280, h=900, dpr=1, mobile=False)
        shots = [
            ("login-light", None, "/login", M, False, {}),
            ("login-dark", None, "/login", M, True, {}),
            ("rules-light", token, "/", M, False, {}),
            ("rules-dark", token, "/", M, True, {}),
            ("rules-full-light", token, "/", M, False, {"full": True}),
            ("rules-bigtext-light", token, "/", M, False, {"big_text": True}),
            # 이번 주(지난 날 취소선·오늘 동그라미·대기 칸)를 보여 주는 장면
            ("rules-thisweek-light", token, "/", M, False,
             {"before": lambda p: (p.js("document.querySelector('.strip__week').click()"), time.sleep(0.8))}),
            ("open-light", token, "/open", M, False, {}),
            ("open-dark", token, "/open", M, True, {}),
            ("editor-movie-light", token, "/rules/new", M, False, {}),
            ("editor-theater-light", token, "/rules/new", M, False, {"before": pick_movie_then(1)}),
            ("editor-date-dark", token, "/rules/new", M, True, {"before": pick_movie_then(3)}),
            ("editor-summary-light", token, "/rules/1", M, False, {}),
            ("history-light", token, "/history", M, False, {}),
            ("history-dark", token, "/history", M, True, {}),
            ("settings-light", token, "/settings", M, False, {}),
            ("settings-dark", token, "/settings", M, True, {}),
            # 관리자 운영 지표(토큰 주인이 관리자일 때만 보임)
            ("admin-light", token, "/admin", M, False, {"full": True}),
            ("admin-dark", token, "/admin", M, True, {}),
            ("rules-desktop-light", token, "/", D, False, {}),
            ("open-desktop-dark", token, "/open", D, True, {}),
        ]
        only = {x for x in a.only.split(",") if x}
        for name, tok, path, size, dark, extra in shots:
            if only and name not in only:
                continue
            shoot(page, a.origin, tok, path, out / f"{name}.png", dark=dark, **size, **extra)
    finally:
        chrome.terminate()
        shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    main()

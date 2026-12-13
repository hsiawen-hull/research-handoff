#!/usr/bin/env python3
"""Render a local HTML page at several widths, screenshot each, and check the layout.

    python3 -I shoot_widths.py OUTDIR PAGE.html [--widths 1440,1024,768,390]
                               [--click SELECTOR ...] [--height 900] [--motion]

For each width it saves a full-page screenshot (OUTDIR/<slug>-<width>.png) and checks:
  * horizontal overflow: the page scrolls sideways (lists the elements that stick out)
  * broken images: an <img> that finished loading with no pixels
  * script errors: uncaught exceptions and console errors
  * external requests: anything fetched over http(s) (the series rule is zero external
    requests). Such requests are blocked, so the check also runs offline.

--click SELECTOR (repeatable) reloads the page, clicks the first match, waits, and saves a
viewport screenshot (OUTDIR/<slug>-<width>-clickN.png) - use it to look at a dialog or pop-up,
e.g. --click 'button.details'. A selector that matches nothing is a FAIL.

Reduced motion is emulated by default so screenshots are not caught mid-animation; --motion
turns that off.

Needs Chromium (chromium, chromium-browser or google-chrome on PATH, or CHROME_PATH) and the
websocket-client Python package. OUTDIR must be new or empty.
Exit status: 0 PASS, 1 FAIL (a check failed), 2 usage or browser error.
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

try:
    import websocket  # websocket-client
except ImportError:
    sys.exit("shoot_widths: needs the websocket-client package (python3-websocket)")

MAX_SHOT_HEIGHT = 16000  # Chromium's capture limit is about 16384 px

OVERFLOW_JS = r"""
(() => {
  const vw = document.documentElement.clientWidth;
  const sw = document.documentElement.scrollWidth;
  const clipped = el => {
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const o = getComputedStyle(a).overflowX;
      if (o !== 'visible') return true;
    }
    return false;
  };
  const name = el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
    (typeof el.className === 'string' && el.className.trim()
      ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '');
  const out = [];
  if (sw > vw + 1) {
    for (const el of document.body.querySelectorAll('*')) {
      const r = el.getBoundingClientRect();
      if (r.width && r.right > vw + 1 && !clipped(el)) {
        if (!out.some(o => el.contains(o.el))) {
          for (let i = out.length - 1; i >= 0; i--) if (out[i].el.contains(el)) out.splice(i, 1);
          out.push({el, right: Math.round(r.right)});
        }
      }
    }
  }
  const imgs = [...document.images].filter(i => i.complete && i.naturalWidth === 0)
    .map(i => i.getAttribute('src'));
  return JSON.stringify({vw, sw, offenders: out.slice(0, 6).map(o => name(o.el) + ' right=' + o.right),
                         broken: imgs});
})()
"""


def find_chrome():
    if os.environ.get("CHROME_PATH"):
        return os.environ["CHROME_PATH"]
    for b in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        p = shutil.which(b)
        if p:
            return p
    sys.exit("shoot_widths: no Chromium found (set CHROME_PATH)")


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=60, suppress_origin=True)
        self.n = 0
        self.events = []

    def send(self, method, **params):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result", {})
            self._event(msg)

    def _event(self, msg):
        if msg.get("method") == "Fetch.requestPaused":
            p = msg["params"]
            self.events.append(("external", p["request"]["url"]))
            self.ws.send(json.dumps({"id": 0, "method": "Fetch.failRequest",
                                     "params": {"requestId": p["requestId"],
                                                "errorReason": "BlockedByClient"}}))
        elif msg.get("method"):
            self.events.append((msg["method"], msg.get("params", {})))

    def wait_for(self, method, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            for i, (m, _) in enumerate(self.events):
                if m == method:
                    del self.events[i]
                    return True
            self.ws.settimeout(max(0.1, end - time.time()))
            try:
                msg = json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                break
            if msg.get("id") is None or msg.get("id") == 0:
                self._event(msg) if msg.get("method") else None
        self.ws.settimeout(60)
        return False

    def drain(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.ws.settimeout(max(0.05, end - time.time()))
            try:
                msg = json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                break
            if msg.get("method"):
                self._event(msg)
        self.ws.settimeout(60)

    def eval(self, expr):
        r = self.send("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")


def load(cdp, url, width, height, reduce_motion):
    cdp.send("Emulation.setDeviceMetricsOverride", width=width, height=height,
             deviceScaleFactor=1, mobile=width <= 480)
    cdp.send("Emulation.setEmulatedMedia", features=[
        {"name": "prefers-reduced-motion", "value": "reduce" if reduce_motion else "no-preference"}])
    cdp.events.clear()
    cdp.send("Page.navigate", url=url)
    if not cdp.wait_for("Page.loadEventFired"):
        raise RuntimeError(f"page did not finish loading at {width}px")
    cdp.drain(0.8)  # let late layout, fonts and scripts settle


def shoot(cdp, path, full):
    if full:
        m = cdp.send("Page.getLayoutMetrics")["cssContentSize"]
        h = min(int(m["height"]), MAX_SHOT_HEIGHT)
        r = cdp.send("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                     clip={"x": 0, "y": 0, "width": int(m["width"]), "height": h, "scale": 1})
        truncated = int(m["height"]) > MAX_SHOT_HEIGHT
    else:
        r = cdp.send("Page.captureScreenshot", format="png")
        truncated = False
    Path(path).write_bytes(base64.b64decode(r["data"]))
    return truncated


def problems_from_events(cdp):
    out = []
    for m, p in cdp.events:
        if m == "external":
            out.append(f"external request blocked: {p}")
        elif m == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            out.append("script error: " + (d.get("exception", {}).get("description")
                                           or d.get("text", "?")).splitlines()[0])
        elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
            out.append("console error: " + " ".join(str(a.get("value", a.get("description", "")))
                                                    for a in p.get("args", []))[:200])
    cdp.events.clear()
    return sorted(set(out))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("outdir")
    ap.add_argument("page")
    ap.add_argument("--widths", default="1440,1024,768,390")
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--click", action="append", default=[], metavar="SELECTOR")
    ap.add_argument("--motion", action="store_true", help="do not emulate reduced motion")
    a = ap.parse_args()

    page = Path(a.page).resolve()
    if not page.is_file():
        print(f"shoot_widths: no such page: {a.page}", file=sys.stderr)
        return 2
    out = Path(a.outdir)
    if out.exists() and any(out.iterdir()):
        print(f"shoot_widths: OUTDIR must be new or empty: {out}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    widths = [int(w) for w in a.widths.split(",") if w.strip()]
    url = page.as_uri()
    slug = page.stem

    profile = tempfile.mkdtemp(prefix="shoot-widths-")
    proc = subprocess.Popen(
        [find_chrome(), "--headless=new", "--no-sandbox", "--disable-gpu", "--mute-audio",
         "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
         "--remote-debugging-port=0", "--remote-allow-origins=*",
         f"--user-data-dir={profile}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    failures = 0
    try:
        port_file = Path(profile, "DevToolsActivePort")
        for _ in range(100):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.1)
        else:
            print("shoot_widths: Chromium did not start", file=sys.stderr)
            return 2
        port = port_file.read_text().split()[0]
        targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list"))
        ws_url = next(t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page")
        cdp = CDP(ws_url)
        cdp.send("Page.enable")
        cdp.send("Runtime.enable")
        cdp.send("Fetch.enable", patterns=[{"urlPattern": "http*"}])

        print(f"page: {page}")
        for w in widths:
            load(cdp, url, w, a.height, not a.motion)
            info = json.loads(cdp.eval(OVERFLOW_JS))
            shot = out / f"{slug}-{w}.png"
            truncated = shoot(cdp, shot, full=True)
            probs = problems_from_events(cdp)
            if info["sw"] > info["vw"] + 1:
                probs.insert(0, f"horizontal overflow: page is {info['sw']}px wide in a "
                                f"{info['vw']}px viewport; sticking out: "
                                + ("; ".join(info["offenders"]) or "(not found)"))
            for src in info["broken"]:
                probs.append(f"broken image: {src}")
            status = "FAIL" if probs else "ok"
            failures += bool(probs)
            print(f"{w:>5}px  {status:4}  {shot}" + ("  (cut at 16000px)" if truncated else ""))
            for p in probs:
                print(f"          - {p}")

            for i, sel in enumerate(a.click, 1):
                load(cdp, url, w, a.height, not a.motion)
                hit = cdp.eval(f"(() => {{ const e = document.querySelector({json.dumps(sel)});"
                               " if (!e) return false; e.scrollIntoView({block:'center'});"
                               " e.click(); return true; })()")
                cdp.drain(1.0)
                shot = out / f"{slug}-{w}-click{i}.png"
                if not hit:
                    failures += 1
                    print(f"{w:>5}px  FAIL  click {i}: nothing matches {sel!r}")
                    continue
                info = json.loads(cdp.eval(OVERFLOW_JS))
                shoot(cdp, shot, full=False)
                probs = problems_from_events(cdp)
                if info["sw"] > info["vw"] + 1:
                    probs.insert(0, f"horizontal overflow after click: {info['sw']}px in "
                                    f"{info['vw']}px; " + "; ".join(info["offenders"]))
                failures += bool(probs)
                print(f"{w:>5}px  {'FAIL' if probs else 'ok':4}  {shot}  (after click {sel!r})")
                for p in probs:
                    print(f"          - {p}")
    except Exception as e:  # browser/protocol trouble is not a page verdict
        print(f"shoot_widths: browser error: {e}", file=sys.stderr)
        return 2
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)

    print("VERDICT: " + ("FAIL" if failures else "PASS")
          + " - now LOOK at the screenshots; the checks cannot judge how it reads.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

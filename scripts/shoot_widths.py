#!/usr/bin/env python3
"""Render a local HTML page at several widths, screenshot each, and check the layout.

    python3 -I shoot_widths.py OUTDIR PAGE.html [--widths 1440,1024,768,390]
                               [--click SELECTOR ...] [--allow-host HOST ...]
                               [--height 900] [--motion]

For each width it saves a full-page screenshot (OUTDIR/<slug>-<width>.png) and checks:
  * horizontal overflow: the page scrolls sideways (lists the elements that stick out)
  * broken images: an <img> that finished loading with no pixels
  * script errors: uncaught exceptions and console errors
  * external requests: anything fetched over http(s) is blocked and is a FAIL, so the check
    also runs offline. --allow-host HOST (repeatable; covers its subdomains) lets one host
    through, e.g. a font service the page is allowed to use; each allowed request is listed.
  * web fonts: an @font-face the page declared that failed to load, so the text silently
    fell back to another font
  * text contrast: visible text below WCAG AA against its background (4.5:1, or 3:1 for
    large text). Text over a background image or gradient cannot be measured and is counted
    as unchecked - look at those in the screenshots.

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
from urllib.parse import urlparse
from pathlib import Path

try:
    import websocket  # websocket-client
except ImportError:
    sys.exit("shoot_widths: needs the websocket-client package (python3-websocket)")

MAX_SHOT_HEIGHT = 16000  # Chromium's capture limit is about 16384 px

OVERFLOW_JS = r"""
(async () => {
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

  // Web fonts: wait for loading to settle, then report any face that failed.
  await Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 4000))]);
  const fontFails = [...new Set([...document.fonts].filter(f => f.status === 'error')
    .map(f => f.family.replace(/["']/g, '')))];

  // Text contrast (WCAG 2 AA): own text nodes only, background resolved up the ancestor chain.
  const parse = c => {
    const m = /^rgba?\(([^)]+)\)$/.exec(c || '');
    if (!m) return null;
    const v = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    return v.length >= 3 && v.every(n => !isNaN(n)) ? [v[0], v[1], v[2], v.length > 3 ? v[3] : 1] : null;
  };
  const over = (top, under) => [0, 1, 2].map(i => top[i] * top[3] + under[i] * (1 - top[3])).concat(1);
  const lum = c => {
    const ch = c.slice(0, 3).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
  };
  const background = el => {
    const layers = [];
    for (let a = el; a; a = a.parentElement) {
      const cs = getComputedStyle(a);
      const bg = parse(cs.backgroundColor);
      if (bg === null) return null;
      if (bg[3] > 0) layers.push(bg);
      if (bg[3] >= 1) break;
      if (cs.backgroundImage !== 'none') return null;
    }
    let col = [255, 255, 255, 1];
    for (let i = layers.length - 1; i >= 0; i--) col = over(layers[i], col);
    return col;
  };
  const lowContrast = [];
  let checked = 0, unchecked = 0;
  for (const el of document.body.querySelectorAll('*')) {
    const own = [...el.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim());
    if (!own.length) continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) continue;
    if (el.checkVisibility && !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) continue;
    const cs = getComputedStyle(el);
    const bg = background(el), fg0 = parse(cs.color);
    if (!bg || !fg0) { unchecked++; continue; }
    checked++;
    const fg = over(fg0, bg);
    const [hi, lo] = [lum(fg), lum(bg)].sort((x, y) => y - x);
    const ratio = (hi + 0.05) / (lo + 0.05);
    const size = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight, 10) >= 700;
    const need = size >= 24 || (size >= 18.66 && bold) ? 3 : 4.5;
    if (ratio < need) {
      const text = own.map(n => n.textContent.trim()).join(' ').slice(0, 40);
      lowContrast.push(`${name(el)} ${ratio.toFixed(2)}:1, needs ${need}:1 "${text}"`);
    }
  }
  return JSON.stringify({vw, sw, offenders: out.slice(0, 6).map(o => name(o.el) + ' right=' + o.right),
                         broken: imgs, fontFails, lowContrast, checked, unchecked});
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
    def __init__(self, ws_url, allow_hosts=()):
        self.allow = [h.lower().lstrip(".") for h in allow_hosts]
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
            url = p["request"]["url"]
            host = (urlparse(url).hostname or "").lower()
            if any(host == h or host.endswith("." + h) for h in self.allow):
                self.events.append(("allowed", url))
                self.ws.send(json.dumps({"id": 0, "method": "Fetch.continueRequest",
                                         "params": {"requestId": p["requestId"]}}))
                return
            self.events.append(("external", url))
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


def problems_from_events(cdp, notes=None):
    out = []
    for m, p in cdp.events:
        if m == "allowed":
            if notes is not None:
                notes.add(p)
        elif m == "external":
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
    ap.add_argument("--allow-host", action="append", default=[], metavar="HOST",
                    help="let requests to this host (and its subdomains) through")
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
        cdp = CDP(ws_url, a.allow_host)
        cdp.send("Page.enable")
        cdp.send("Runtime.enable")
        cdp.send("Fetch.enable", patterns=[{"urlPattern": "http*"}])

        print(f"page: {page}")
        allowed = set()
        for w in widths:
            load(cdp, url, w, a.height, not a.motion)
            info = json.loads(cdp.eval(OVERFLOW_JS))
            shot = out / f"{slug}-{w}.png"
            truncated = shoot(cdp, shot, full=True)
            probs = problems_from_events(cdp, allowed)
            if info["sw"] > info["vw"] + 1:
                probs.insert(0, f"horizontal overflow: page is {info['sw']}px wide in a "
                                f"{info['vw']}px viewport; sticking out: "
                                + ("; ".join(info["offenders"]) or "(not found)"))
            for src in info["broken"]:
                probs.append(f"broken image: {src}")
            for fam in info["fontFails"]:
                probs.append(f"web font failed to load, text fell back: {fam}")
            if info["lowContrast"]:
                probs.append(f"low text contrast ({len(info['lowContrast'])}): "
                             + "; ".join(info["lowContrast"][:6]))
            status = "FAIL" if probs else "ok"
            failures += bool(probs)
            print(f"{w:>5}px  {status:4}  {shot}" + ("  (cut at 16000px)" if truncated else "")
                  + f"  [contrast: {info['checked']} checked, {info['unchecked']} over images]")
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
                probs = problems_from_events(cdp, allowed)
                if info["lowContrast"]:
                    probs.append(f"low text contrast ({len(info['lowContrast'])}): "
                                 + "; ".join(info["lowContrast"][:6]))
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

    for u in sorted(allowed):
        print(f"allowed external request: {u}")
    print("VERDICT: " + ("FAIL" if failures else "PASS")
          + " - now LOOK at the screenshots; the checks cannot judge how it reads.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

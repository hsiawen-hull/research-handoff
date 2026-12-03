#!/usr/bin/env python3
"""List Tier 2 feed items (plus the CISA advisories feed) published inside a date window.

usage: python3 -I feed_window.py OUTDIR FROM TO [KEYWORD ...]   (dates YYYY-MM-DD, inclusive, Pacific)

With KEYWORDs, only items whose title or link contains at least one of them (case-insensitive)
are printed. Coverage (stderr counts, COVERAGE line, exit status) is always computed on ALL items.

OUTDIR should be a fresh empty directory outside the repo (e.g. `mktemp -d`): the
saved feeds are untrusted data. Each feed is fetched with a full browser User-Agent
(a bare UA gets a soft-blocked, item-free 200 from BleepingComputer and SecurityWeek).
Per feed, stderr shows bytes, items parsed and items in the window, so a soft block
or a format change shows up as "0 items" instead of silently looking like a quiet week.
Matching items print to stdout as "date | feed | title | link".
Exit status:
  0 = every feed has dated items AND each feed's oldest dated item is on or before the window
      start (an oldest-item check: it cannot see gaps inside a feed)
  1 = at least one feed gave no dated items (fetch failed, soft block, or format change)
  2 = usage error, or OUTDIR exists and is not empty
  3 = every feed parsed, but at least one does not reach back to the window start (partial coverage)
A final "COVERAGE:" line on stderr repeats the verdict in words.

Item dates are converted to America/Los_Angeles before the window test, so a late-
evening Pacific story is not filed under the next day because its feed says UTC.
Feeds only carry their most recent items (often 10-50): a window more than a few
days back will be incomplete for the busier outlets - the stderr counts show it.

Keep FEEDS in step with the Tier 2 list in sources.md (or your own source list).
Needs: Python 3.9+ (zoneinfo + tz data) and curl.
"""
import html
import os
import re
import subprocess
import sys
from datetime import date
from email.utils import parsedate_to_datetime

# Print UTF-8 everywhere: on Windows the console default (cp1252) crashes on emoji in headlines.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    from zoneinfo import ZoneInfo
    PT = ZoneInfo("America/Los_Angeles")
except Exception:  # no tz database: fall back to each feed's own offset, and say so
    PT = None

FEEDS = {
    "therecord": "https://therecord.media/feed",
    "bleepingcomputer": "https://www.bleepingcomputer.com/feed/",
    "thehackernews": "https://feeds.feedburner.com/TheHackersNews",
    "securityweek": "https://www.securityweek.com/feed/",
    "krebs": "https://krebsonsecurity.com/feed/",
    "darkreading": "https://www.darkreading.com/rss.xml",
    "ars": "https://arstechnica.com/security/feed/",
    "cisa-advisories": "https://www.cisa.gov/cybersecurity-advisories/all.xml",
}
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")


def clean(s):
    return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", s)).strip()


def main():
    if len(sys.argv) < 4:
        print(__doc__, file=sys.stderr)
        return 2
    outdir, lo, hi = sys.argv[1:4]
    keywords = [k.lower() for k in sys.argv[4:] if k.strip()]
    try:
        if date.fromisoformat(lo) > date.fromisoformat(hi):
            raise ValueError("FROM is after TO")
    except ValueError as e:
        print(f"bad dates ({e}); use YYYY-MM-DD FROM <= TO", file=sys.stderr)
        return 2
    if PT is None:
        print("# WARNING: no tz database; dates use each feed's own offset", file=sys.stderr)
    if os.path.exists(outdir) and (not os.path.isdir(outdir) or os.listdir(outdir)):
        print(f"OUTDIR must be a new or empty directory: {outdir}", file=sys.stderr)
        return 2
    os.makedirs(outdir, exist_ok=True)
    rows, failed, partial, oldest = [], [], [], {}
    for name, url in FEEDS.items():
        path = os.path.join(outdir, name + ".xml")
        rc = subprocess.run(["curl", "-s", "-L", "--max-time", "30", "-A", UA,
                             "-o", path, "--", url]).returncode
        size = os.path.getsize(path) if os.path.exists(path) else 0
        text = open(path, encoding="utf-8", errors="ignore").read() if size else ""
        items = re.findall(r"(?s)<item[\s>](.*?)</item>", text)
        hits = 0
        for it in items:
            t = re.search(r"(?s)<title>(.*?)</title>", it)
            p = re.search(r"(?s)<pubDate>(.*?)</pubDate>", it)
            l = re.search(r"(?s)<link>(.*?)</link>", it)
            if not (t and p):
                continue
            try:
                dt = parsedate_to_datetime(p.group(1).strip())
                if PT is not None and dt.tzinfo is not None:
                    dt = dt.astimezone(PT)
                d = dt.strftime("%Y-%m-%d")
            except Exception:
                continue
            oldest[name] = min(oldest.get(name, d), d)
            if lo <= d <= hi:
                hits += 1
                rows.append((d, name, clean(t.group(1)), clean(l.group(1)) if l else ""))
        note = f", oldest item {oldest[name]}" if name in oldest else ""
        if name in oldest and oldest[name] > lo and rc == 0:
            note += " (AFTER window start - this outlet's start of window is NOT covered)"
            partial.append(name)
        print(f"# {name}: curl rc={rc}, {size} bytes, {len(items)} items, {hits} in window{note}",
              file=sys.stderr)
        if rc != 0 or name not in oldest:  # no items, or items with no parseable date
            failed.append(name)
    shown = [r for r in sorted(rows)
             if not keywords or any(k in (r[2] + " " + r[3]).lower() for k in keywords)]
    for r in shown:
        print(" | ".join(r))
    if keywords:
        print(f"# showing {len(shown)} of {len(rows)} in-window items matching {sys.argv[4:]}",
              file=sys.stderr)
    if failed:
        late = f"; also not reaching back to {lo}: {', '.join(partial)}" if partial else ""
        print(f"# COVERAGE: INCOMPLETE - no dated items from {', '.join(failed)} (fetch failed, soft "
              f"block, or format change){late}; cover those outlets another way", file=sys.stderr)
        return 1
    if partial:
        print(f"# COVERAGE: PARTIAL - {', '.join(partial)} do not reach back to {lo}; browse those "
              "outlets' archive pages or search for the missing days", file=sys.stderr)
        return 3
    print(f"# COVERAGE: COMPLETE - every feed's oldest item is on or before {lo}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

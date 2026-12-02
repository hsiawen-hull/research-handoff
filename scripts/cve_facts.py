#!/usr/bin/env python3
"""Print the Tier 1 facts for one CVE: the NVD record and its CISA KEV status.

usage: python3 -I cve_facts.py CVE-YYYY-NNNN [OUTDIR]

Fetches the NVD API record and the CISA KEV catalog with curl into OUTDIR (default: a new
temporary directory, whose path is printed) and prints:
  - NVD: published / last-modified dates, status, English description, every CVSS score with
    the scoring source, CWE IDs, and the first 15 references with their NVD tags;
  - KEV: whether the CVE is listed, with dateAdded, dueDate, requiredAction and
    knownRansomwareCampaignUse, plus the catalog version you checked.

The responses are untrusted data; this only parses them as JSON. "NOT listed in KEV" is a
statement about that catalog version only - say which version on the page, and never treat
absence from KEV as evidence that a flaw is not being exploited.
Exit status: 0 = NVD record found, 1 = no NVD record or a fetch failed, 2 = usage.
Needs: Python 3.9+ and curl.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

# Print UTF-8 everywhere: on Windows the console default (cp1252) crashes on emoji in headlines.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

NVD = "https://services.nvd.nist.gov/rest/json/cves/2.0?cveId={}"
KEV = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")


def fetch(url, path):
    rc = subprocess.run(["curl", "-s", "-L", "--max-time", "60", "-A", UA,
                         "-o", path, "--", url]).returncode
    if rc != 0 or not os.path.exists(path) or os.path.getsize(path) == 0:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except ValueError:
        return None


def main():
    if len(sys.argv) not in (2, 3) or not re.fullmatch(r"CVE-\d{4}-\d{4,}", sys.argv[1], re.I):
        print(__doc__, file=sys.stderr)
        return 2
    cve = sys.argv[1].upper()
    outdir = sys.argv[2] if len(sys.argv) == 3 else tempfile.mkdtemp(prefix="cve_facts-")
    os.makedirs(outdir, exist_ok=True)
    print(f"# saved responses in {outdir}")
    rc = 0

    nvd = fetch(NVD.format(cve), os.path.join(outdir, f"nvd-{cve}.json"))
    if nvd is None:
        print("NVD: fetch failed or response was not JSON (rate limit? retry in 30s)")
        rc = 1
    elif not nvd.get("totalResults"):
        print(f"NVD: no record for {cve}")
        rc = 1
    else:
        c = nvd["vulnerabilities"][0].get("cve", {})
        print(f"NVD {c.get('id')}: published {c.get('published', '')[:10]}, "
              f"last modified {c.get('lastModified', '')[:10]}, status {c.get('vulnStatus', '?')}")
        desc = next((d.get("value", "") for d in c.get("descriptions", []) if d.get("lang") == "en"), "")
        print(f"  description: {desc}")
        for kind, entries in sorted(c.get("metrics", {}).items()):
            if not kind.startswith("cvssMetric"):
                print(f"  {kind}: present (not a CVSS score; see the saved JSON)")
                continue
            for m in entries:
                data = m.get("cvssData", {})
                score = data.get("baseScore", m.get("baseScore", "?"))
                sev = data.get("baseSeverity", m.get("baseSeverity", ""))
                print(f"  {kind}: {score} {sev} (source: {m.get('source', '?')}, {m.get('type', '?')})")
        cwes = sorted({d.get("value") for w in c.get("weaknesses", []) for d in w.get("description", [])
                       if d.get("value")})
        if cwes:
            print(f"  weaknesses: {', '.join(cwes)}")
        refs = c.get("references", [])
        for ref in refs[:15]:
            tags = ", ".join(ref.get("tags", [])) or "untagged"
            print(f"  ref [{tags}]: {ref.get('url')}")
        if len(refs) > 15:
            print(f"  ... {len(refs) - 15} more references in the saved JSON")

    kev = fetch(KEV, os.path.join(outdir, "kev.json"))
    if kev is None:
        print("KEV: fetch failed or response was not JSON")
        rc = 1
    else:
        hit = [v for v in kev.get("vulnerabilities", []) if v.get("cveID", "").upper() == cve]
        ver = kev.get("catalogVersion", "?")
        if hit:
            v = hit[0]
            print(f"KEV (catalog {ver}): LISTED - added {v.get('dateAdded')}, due {v.get('dueDate')}, "
                  f"ransomware use: {v.get('knownRansomwareCampaignUse', '?')}")
            print(f"  required action: {v.get('requiredAction', '')}")
        else:
            print(f"KEV (catalog {ver}): NOT listed in this catalog version")
    return rc


if __name__ == "__main__":
    sys.exit(main())

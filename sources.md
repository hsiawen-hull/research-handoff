# Source policy

The default source policy for `research-handoff`. If your team already has a ranked source list, use it
instead and keep `FEEDS` in `scripts/feed_window.py` in step with your Tier 2.

## Rules

1. **CVE facts come from Tier 1 only:** CVE ID, CVSS score, affected and fixed versions, patch status,
   and whether it is on the CISA Known Exploited Vulnerabilities (KEV) list. Tier 2 or 3 may surface
   a story first; it does not settle a vulnerability fact.
2. **Exploitation claims name their source.** "Exploited in the wild per <vendor/researcher>" unless
   Tier 1 (KEV, a CERT advisory) says so. A single security company's telemetry is one source.
3. **A claim found at only one Tier 2/3 outlet is labelled** "Single-source, unconfirmed." in the item
   text itself. A first-party statement (an organisation's own notice, a vendor advisory) is
   attributed to its publisher instead: "Osaic says...", not labelled unconfirmed.
4. **Search results and AI search summaries are leads, not sources.** Open and read the page at a real
   outlet before using it.
5. **Restricted material is never a source for a shared page** (hard rule 1 in `SKILL.md`). Everything
   listed below is published openly; still check each document for a restrictive marking.

## Tier 1: authoritative

| Source | Where |
|---|---|
| CISA Known Exploited Vulnerabilities catalog | https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json (read with `scripts/cve_facts.py`) |
| NVD (National Vulnerability Database) | https://nvd.nist.gov/ (API: `https://services.nvd.nist.gov/rest/json/cves/2.0?cveId=<CVE>`, read with `scripts/cve_facts.py`) |
| The vendor's own security advisory | the vendor's advisory page or PSIRT |
| CISA advisories (incl. joint advisories with NSA/FBI and partners) | https://www.cisa.gov/cybersecurity-advisories/all.xml |
| The affected organisation's own notice or statement (for incidents) | its website, or the copy filed with a regulator |
| Regulator filings (for incidents) | state attorney-general breach registers (e.g. California, Oregon, Texas, Maine), securities filings (SEC 8-K Item 1.05), data-protection authority notices. Often an HTML table or a PDF: read them in a browser (`SKILL.md` step 3). |
| Your national or state CERT / cyber centre: their **public** advisories only | e.g. NCSC (UK), CCCS (Canada), ACSC (Australia). Products sent to members by email or portal are not public (hard rule 1). |

## Tier 2: trusted cyber press (the feeds `feed_window.py` reads)

| Outlet | Feed |
|---|---|
| BleepingComputer | https://www.bleepingcomputer.com/feed/ |
| The Hacker News | https://feeds.feedburner.com/TheHackersNews |
| SecurityWeek | https://www.securityweek.com/feed/ |
| Krebs on Security | https://krebsonsecurity.com/feed/ |
| Dark Reading | https://www.darkreading.com/rss.xml |
| The Record (Recorded Future News) | https://therecord.media/feed |
| Ars Technica Security | https://arstechnica.com/security/feed/ |

Several of these serve an empty "soft-blocked" feed to bare user agents; `feed_window.py` sends a full
browser User-Agent for that reason. Feeds only hold their newest items (often one to a few days for
the busy outlets), so older windows need the outlet's archive pages or a search.

## Tier 3: general media (corroboration and real-world impact)

Reuters, AP, BBC and national newspapers. Use them to corroborate major stories, catch incidents that
reach general news before trade press, and gauge impact (outages, victim statements, government response).

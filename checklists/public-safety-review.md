# Public-safety review (manual)

Use this when you have no automated sensitivity gate, and **in addition to** one when you do: a
scanner catches known identifiers and markings, not paraphrased restricted content. Work through it
on the final file(s), then save a copy next to the page as `<slug>-safety-review.md` with every box
answered and your name or agent ID and the date. A page is not public-safe until every answer is
"no" (or "yes, and fixed") and the record exists.

## Restricted material

- [ ] Does any item come from a document marked TLP:AMBER, TLP:AMBER+STRICT, TLP:RED, For Official
      Use Only, CONFIDENTIAL, or any other handling marking above TLP:CLEAR?
- [ ] Does any item come from a government, ISAC or partner product that reached you through a
      **non-public channel** (email list, member portal, partner sharing, a forward) whose marking
      you did **not** read in the document itself? (No marking found counts as restricted.)
      Material its publisher posts openly on a public website (a public advisory, a state breach
      register, a company's posted notice) is public unless the document itself is marked; the
      first question covers that case.
- [ ] Does any sentence restate content from such a document in other words?

## Your organisation and its members

- [ ] Does the page name an organisation you protect or serve, unless the page is internal-only
      and stays internal?
- [ ] Does it contain a hostname, IP address, internal URL, file path, account name, ticket number,
      asset tag or inventory term from your own environment?
- [ ] Does any detail let a reader infer which of your systems run an affected product or version?

## People

- [ ] Does it name a private individual (a victim, an employee, a student) who is not already named
      in the cited public source?
- [ ] Does it contain contact details beyond official reporting channels?

## Sources and claims

- [ ] Is any statement presented as fact that rests only on a search snippet, an AI summary, a leak
      site or an attacker's claim?
- [ ] Is any CVE fact (ID, score, versions, patch, KEV status) not backed by a Tier 1 source?
- [ ] Is any claim found at only one Tier 2/3 outlet missing its "Single-source, unconfirmed."
      label? (First-party statements are attributed to their publisher instead.)

## Mechanics

- [ ] Does the page load anything from the network (external images, fonts, scripts, stylesheets),
      other than the font service your `FONTS` setting names? (`shoot_widths.py` lists every request.)
- [ ] Do the hidden parts of the file (HTML comments, `alt`/`title` text, metadata) contain any of
      the above?

Search aids: `grep -niE 'tlp|fouo|official use|confidential|internal|\.local|\.corp|10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.' <slug>.html`
and a search for each of your own organisation's names and domains.

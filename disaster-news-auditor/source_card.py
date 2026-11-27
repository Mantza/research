#!/usr/bin/env python3
"""
source_card.py -- the "determining event" card and the GDACS identity check.

Every candidate notification, automatic start and event file carries the same four lines, so the person
can see at a glance what the capture is about and open the source:
  Source: GDACS alert | news, <outlet>
  Event:  the event as the source names it (GDACS: name, hazard, basin, affected countries; news: headline)
  Time:   when the source published it (UTC and the Mac's local time) + when the detector filed it
  Link:   GDACS report page, or the first article's own URL

identity_ok(): a GDACS candidate may only be confirmed as the event the alert names (PDD 1.3 point 1, "the
detector has not merged two stories"): an East Pacific storm alert must not be confirmed as a
Gulf of Mexico storm found in the news feeds.
"""
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


def _fmt(t):
    if not t:
        return "time unknown"
    loc = t.astimezone()
    return f"{t.astimezone(timezone.utc):%d %b %H:%M} UTC ({loc:%H:%M} local)"


def _parse(s):
    if not s:
        return None
    for f in (lambda x: datetime.fromisoformat(x.replace("Z", "+00:00")),
              parsedate_to_datetime,
              lambda x: datetime.strptime(x, "%Y-%m-%dT%H%MZ").replace(tzinfo=timezone.utc)):
        try:
            t = f(s)
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        except Exception:
            continue
    return None


def gdacs_countries(c):
    """Countries named by the alert. GDACS often leaves <gdacs:country> empty; the description lists them."""
    g = c.get("gdacs") or {}
    out = [x.strip() for x in re.split(r"[,;]", g.get("country") or "") if x.strip()]
    m = re.search(r"affects these countries:\s*(.+?)\.\s", (g.get("description") or "") + " ")
    if m:
        out += [re.sub(r"\s*\(.*?\)", "", x).strip() for x in m.group(1).split(",")]
    out = [x for x in out if x and "unknown" not in x.lower()]
    seen = []
    for x in out:
        if x and x.lower() not in [s.lower() for s in seen]:
            seen.append(x)
    return seen


def gdacs_basin(c):
    m = re.search(r"was active in ([A-Za-z]+)", (c.get("gdacs") or {}).get("description") or "")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m.group(1)) if m else ""


# PDD 1.2 a GDACS alert qualifies only if English or Italian is widely spoken in an
# affected country: an official language there, or spoken by most of the population. The second group below is added.
LOCALE_COUNTRIES = {
    "united states", "united states of america", "usa", "united kingdom", "uk", "ireland", "canada", "australia",
    "new zealand", "italy", "san marino", "vatican", "holy see", "malta", "switzerland",
    "jamaica", "bahamas", "the bahamas", "barbados", "trinidad and tobago", "belize", "guyana", "antigua and barbuda",
    "saint kitts and nevis", "saint lucia", "saint vincent and the grenadines", "grenada", "dominica", "bermuda",
    "cayman islands", "turks and caicos islands", "british virgin islands", "united states virgin islands",
    "us virgin islands", "puerto rico", "guam", "northern mariana islands", "american samoa", "anguilla", "montserrat",
    # English official or co-official 
    "india", "pakistan", "sri lanka", "philippines", "singapore", "hong kong", "nigeria", "ghana", "kenya", "uganda",
    "tanzania", "united republic of tanzania", "rwanda", "burundi", "south africa", "zimbabwe", "zambia", "malawi",
    "botswana", "namibia", "lesotho", "eswatini", "swaziland", "sierra leone", "liberia", "gambia", "the gambia",
    "cameroon", "south sudan", "sudan", "mauritius", "seychelles", "fiji", "papua new guinea", "solomon islands",
    "vanuatu", "samoa", "tonga", "kiribati", "tuvalu", "nauru", "marshall islands", "micronesia",
    "federated states of micronesia", "palau", "cook islands", "niue", "gibraltar", "falkland islands",
    "saint helena", "british indian ocean territory"}


def in_locale(c):
    """(ok, countries) for a GDACS candidate under the PDD 1.2 language rule."""
    cs = gdacs_countries(c)
    if not cs:   # GDACS names no country (e.g. "[unknown]"): keep it; the review and identity_ok() decide
        return True, []
    return any(x.lower() in LOCALE_COUNTRIES for x in cs), cs


def card(c):
    detected = _parse(c.get("candidate_ts_utc"))
    if c.get("source") == "gdacs" or c.get("gdacs"):
        g = c.get("gdacs") or {}
        bits = [g.get("eventname") or "unnamed", g.get("hazard") or c.get("hazard") or ""]
        if gdacs_basin(c):
            bits.append(gdacs_basin(c))
        cs = gdacs_countries(c)
        bits.append("affects " + ", ".join(cs) if cs else "countries not stated")
        return {"source": f"GDACS alert ({(g.get('alertlevel') or '').lower() or 'level?'})",
                "event": ", ".join(b for b in bits if b),
                "published": (f"event started {_fmt(_parse(g.get('fromdate')))}, alert updated {_fmt(_parse(g.get('datemodified')))}"
                              if g.get("fromdate") else _fmt(_parse(g.get("datemodified")))),     # start, not last update
                "detected": _fmt(detected), "link": g.get("link") or ""}
    ages = c.get("story_age_checks") or []
    links = c.get("article_links") or []
    first = ages[0] if ages else {}
    outlet = first.get("source") or (links[0].get("source") if links else "") or "outlet?"
    url = first.get("final_url") or (links[0].get("url") if links else "") or ""
    title = (links[0].get("title") if links else "") or c.get("headline") or c.get("event_name") or ""
    return {"source": f"news, {outlet}", "event": title,
            "published": _fmt(_parse(first.get("published"))), "detected": _fmt(detected), "link": url}


def card_text(c, one_line=False):
    k = card(c)
    lines = [f"Source:  {k['source']}", f"Event:   {k['event']}",
             f"Time:    {'' if k['published'].startswith('event started') else 'published '}{k['published']}; filed {k['detected']}", f"Link:    {k['link'] or '(none)'}"]
    return " | ".join(lines) if one_line else "\n".join(lines)


def _name_tokens(eventname):
    """'TWENTY-E-26' -> ['twenty-e', 'twenty e']; 'SIMON-26' -> ['simon']."""
    base = re.sub(r"-\d{2}$", "", (eventname or "").strip()).lower()
    return [t for t in {base, base.replace("-", " ")} if len(t) >= 3]


def identity_ok(c, proposal):
    """For GDACS candidates: the accepted event must name the alert's storm/event or one of its countries.
    Returns (ok, reason). Non-GDACS candidates always pass (the news detector already names its own story)."""
    if not (c.get("source") == "gdacs" or c.get("gdacs")):
        return True, ""
    g = c.get("gdacs") or {}
    text = " ".join(str(proposal.get(k) or "") for k in ("event_name", "phrase_en", "slug")).lower()
    tokens = _name_tokens(g.get("eventname"))
    countries = [x.lower() for x in gdacs_countries(c)]
    if any(t in text for t in tokens) or any(x in text for x in countries):
        return True, ""
    return False, (f"Reviewed event does not match the alert: GDACS named {g.get('eventname')} "
                   f"({', '.join(gdacs_countries(c)) or 'no country'}); the review proposed "
                   f"\"{proposal.get('event_name')}\" / \"{proposal.get('phrase_en')}\".")


if __name__ == "__main__":
    import json, sys
    for f in sys.argv[1:]:
        c = json.load(open(f))
        print(f, "\n" + card_text(c), "\n")

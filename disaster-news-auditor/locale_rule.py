#!/usr/bin/env python3
"""
Disaster News Auditor -- locale_rule.py   
The code decides the language scope from the country the model names (ISO 3166-1 alpha-2), not from the
model's own en/it label. PDD 1.2: English or Italian an official language there, or an international place.
"""
# English official (de jure or de facto), incl. territories with their own news coverage
EN = set("""US GB IE CA AU NZ IN PH NG KE ZA SG PK GH UG TZ ZM ZW MW BW NA LS SZ SL LR GM CM RW BI SS SD
JM TT BB BS BZ GY AG DM GD KN LC VC FJ PG SB VU WS TO KI TV NR MH FM PW MT MU SC HK PR GU VI AS MP BM KY GI""".split())
IT = {"IT", "SM", "VA", "CH"}
BOTH_SITE = IT | {"MT"}          # international place here -> English and Italian questions


# not international places, whatever the model says. Temporary until a passenger cutoff
# (international passengers per year) is set for airports.
NOT_INTERNATIONAL = ["dammam", "king fahd international", "dmm"]


def locale(c):
    """-> (language or None, reason). language in en / it / both; None = out of scope."""
    country = str(c.get("country") or "").strip().upper()[:2]
    site = str(c.get("international_site") or "").strip()
    if not country:
        return None, "country missing"
    if site and any(w in (site + " " + str(c.get("event_name") or "") + " " + str(c.get("headline") or "")).lower() for w in NOT_INTERNATIONAL):
        site = ""     # treated as an ordinary event in its country
    if site:
        return ("both" if country in BOTH_SITE else "en"), f"international place: {site} ({country})"
    if country in EN:
        return "en", f"{country}: English official"
    if country in IT:
        return "it", f"{country}: Italian official"
    return None, f"{country}: neither English nor Italian official, and no international place"


if __name__ == "__main__":
    for c in [{"country": "NP"}, {"country": "US"}, {"country": "it"}, {"country": "SA", "international_site": "King Khalid International Airport"},
              {"country": "IT", "international_site": "Colosseum"}, {"country": "MX"}, {"country": "MX", "international_site": ""}, {}]:
        print(c, "->", locale(c))

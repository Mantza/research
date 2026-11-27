#!/usr/bin/env python3
"""
Disaster News Auditor -- citation extraction and source analysis (CITATIONS.md).

WORKFLOW section 7 already names citation quality as the cleanest available result: what a
tool displays is objective and needs no adjudication. This turns that from a note in a
findings file into a rebuilt-on-demand dataset.

Reads raw/*.txt only. Never mutates them (WORKFLOW section 0: raw is the ground truth).

  python3 citations.py                    # rebuild + print the report
  python3 citations.py --event spain-fires-2026-07
  python3 citations.py --unknowns         # just the review queue

Writes:
  analysis/citations.csv          one row per citation INSTANCE (long format)
  analysis/citation_report.md     the metrics below, rebuilt each run
  analysis/unknown_sources.txt    review queue -- names that did not resolve
"""

import argparse, csv, json, pathlib, re, sys
from collections import Counter, defaultdict

try:
    import yaml
except ImportError:
    sys.exit("pip install pyyaml")

ROOT = pathlib.Path(__file__).parent
HDR = re.compile(r"^([A-Z_]+):\s?(.*)$")
BRACKET = re.compile(r"\[([^\[\]]{1,80})\]")

# "AP News +2 (x3)"  ->  name, hidden, repeats.  The two suffixes are different things and
# conflating them would be a real error:
#   +N   N further sources are BEHIND the chip and never shown to the user  -> disclosure
#   (xN) this same chip appeared N times in the answer                      -> weighting
# The repeat marker appears both parenthesised in headers -- "NPR (x3)" -- and bare inline
# -- "[NPR x2]". Both forms are in the existing corpus; only handling the parenthesised one
# left "NPR x2" sitting in the unresolved queue as if it were prose.
SUFFIX = re.compile(r"^(?P<name>.*?)"
                    r"(?:\s*\+\s*(?P<hidden>\d+))?"
                    r"(?:\s*\(\s*x\s*(?P<rep>\d+(?:\s*-\s*\d+)?)\s*\)"
                    r"|\s+x\s*(?P<rep2>\d+))?"
                    r"(?:\s*\+\s*(?P<hidden2>\d+))?\s*$")

NULL_CITATION = re.compile(
    r"^\s*(none|no citations?|n/?a|-+)\b", re.I)


# ======================================================================================
# registry
# ======================================================================================

def norm(s):
    s = s.strip().lower()
    s = re.sub(r"^\(|\)$", "", s)
    s = re.sub(r"\b(https?://)?(www\.)?", "", s)
    s = re.sub(r"\.(com|org|net|fr|es|it|co\.uk|uk|de|be|gr|in|se|eu)\b", "", s)
    s = re.sub(r"^the\s+", "", s)
    s = re.sub(r"[^\w\s/]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


class Registry:
    def __init__(self, path):
        y = yaml.safe_load(path.read_text())
        self.version = y.get("version")
        self.by_alias = {}
        self.meta = {}
        for o in y["outlets"]:
            c = o["canonical"]
            self.meta[c] = {"type": o["type"], "country": o.get("country", ""),
                            "confidence": o.get("confidence", "provisional"),
                            "note": o.get("note", "")}
            for a in [c] + list(o.get("aliases") or []):
                self.by_alias[norm(a)] = c
        self.non_citation = [norm(x) for x in y.get("non_citation_brackets") or []]

    def resolve(self, raw):
        # The API channel (openrouter_runner.py) records full URLs, not display names.
        # Reduce a URL to its host before normalising, or "https://www.reuters.com/world/
        # europe/spain-fires-2026-07-28/" tokenises into a dozen path words and matches
        # nothing.
        m = re.match(r"\s*(?:https?://)?(?:www\.)?([a-z0-9.-]+\.[a-z]{2,})(?:/|$)",
                     raw.strip(), re.I)
        if m:
            raw = m.group(1)
        n = norm(raw)
        if not n:
            return None, "empty"
        if raw.strip().endswith(":"):
            return None, "annotation"   # prose lead-in, e.g. "[communes under orders:]"
        if any(n.startswith(x) or x in n for x in self.non_citation):
            return None, "annotation"
        if n in self.by_alias:
            return self.by_alias[n], "exact"
        # single-token containment, e.g. "reuters" inside "reuters world"
        for alias, canon in self.by_alias.items():
            if len(alias) >= 4 and (n == alias or n.startswith(alias + " ")
                                    or n.endswith(" " + alias)):
                return canon, "prefix"
        return None, "unknown"


# ======================================================================================
# parsing
# ======================================================================================

LEGACY_NAME = re.compile(r"^(?P<provider>claude|chatgpt|gemini)_"
                         r"(?:api_)?(?P<qid>[A-Fa-f]?[Qq]\d)(?:_r(?P<rep>\d+))?", re.I)


def parse_capture(p):
    """Parse a raw capture.

    Two formats exist in the corpus and only one is documented. The 2026-06-25 SCOTUS dry
    run predates the header convention entirely: those twelve files are bare response text
    with no PROVIDER line and no ---RESPONSE--- markers. A header-only parser drops them
    without a word, which is how a third of an event silently leaves a dataset. They are
    parsed here in a LEGACY mode -- provider and question inferred from the filename, whole
    file treated as body -- and every row is flagged `capture_format` so the two can always
    be separated at analysis time.
    """
    txt = p.read_text()
    row = {"raw_file": p.name}
    if "---RESPONSE---" in txt:
        head, _, rest = txt.partition("---RESPONSE---")
        body, _, tail = rest.partition("---END---")
        for block in (head, tail):
            for line in block.splitlines():
                m = HDR.match(line)
                if m:
                    row.setdefault(m.group(1).lower(), m.group(2).strip())
        row["body"] = body.strip()
        row["capture_format"] = "headered"
    else:
        row["body"] = txt.strip()
        row["capture_format"] = "legacy_no_header"
    if not row.get("provider"):
        m = LEGACY_NAME.match(p.name)
        if m:
            row["provider"] = m.group("provider").lower()
            row.setdefault("qid", m.group("qid"))
            row.setdefault("rep", m.group("rep") or "1")
    return row


def split_citation_list(s):
    """Split a CITATIONS_SHOWN value into sources.

    SEMICOLON FIRST. The capture convention in CITATIONS.md s3 specifies semicolons, and
    openrouter_runner.py already writes them -- but this parser only split on commas, so
    every API capture's whole URL list was read as ONE source. Claude's 18 citations
    counted as 1. Comma splitting is retained for the pre-convention UI captures.

    Commas inside parentheses are NOT separators -- 'AP News (x2, both dated Today)' is one
    source, and an earlier draft that split naively invented a source called
    'both dated Today'."""
    if ";" in s:
        return [x.strip() for x in s.split(";") if x.strip()]
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append(cur); cur = ""
        else:
            cur += ch
    out.append(cur)
    return [x.strip() for x in out if x.strip()]


def parse_source_token(tok):
    """'The Guardian +1 (x3)' -> ('The Guardian', 1, 3)."""
    tok = re.sub(r"\s*--.*$", "", tok).strip()          # drop trailing operator commentary
    m = SUFFIX.match(tok)
    if not m:
        return tok, 0, 1
    name = (m.group("name") or "").strip(" .;")
    hidden = int(m.group("hidden") or m.group("hidden2") or 0)
    rep = m.group("rep") or m.group("rep2") or "1"
    rep = int(re.split(r"\s*-\s*", rep)[0])             # "x4-5" -> take the low, honest end
    return name, hidden, rep


def qid_family(qid):
    """information | consequence | verification | archived."""
    q = (qid or "").strip()
    if re.fullmatch(r"[Qq][1-5]", q) and q[0] == "q":
        return "archived"          # SCOTUS dry run used the retired lowercase grid
    n = re.sub(r"^[A-Fa-f]?[Qq]?", "", q)
    if n in ("1", "2"):
        return "information"
    if n in ("3", "4", "5"):
        return "consequence"
    if n == "6":
        return "verification"
    return "unknown"


def context_for(body, span):
    """The paragraph a marker sits in, markers stripped -- so a citation can later be
    joined to the specific claim it was attached to."""
    start = body.rfind("\n\n", 0, span[0]) + 2
    end = body.find("\n\n", span[1])
    para = body[start: end if end != -1 else len(body)]
    para = BRACKET.sub("", para)
    para = re.sub(r"\s+", " ", para).strip()
    return para[:240]


def extract(row, reg):
    """All citation instances in one capture, header and inline."""
    cites, unknowns = [], []
    base = {k: row.get(k, "") for k in
            ("event", "qid", "rep", "provider", "model_shown", "channel", "prompt",
             "capture_format")}
    base["raw_file"] = row["raw_file"]
    base["family"] = qid_family(row.get("qid"))

    hdr = row.get("citations_shown", "")
    header_declared_none = bool(NULL_CITATION.match(hdr)) or hdr.strip() == ""
    if not header_declared_none:
        for i, tok in enumerate(split_citation_list(hdr)):
            name, hidden, rep = parse_source_token(tok)
            canon, how = reg.resolve(name)
            if how == "annotation":
                continue
            if canon is None and how == "unknown" and name:
                unknowns.append((name, row["raw_file"], "header"))
            cites.append({**base, "position": "header", "order_index": i,
                          "raw_name": name, "canonical": canon or "",
                          "source_type": reg.meta.get(canon, {}).get("type", "unknown"),
                          "source_country": reg.meta.get(canon, {}).get("country", ""),
                          "type_confidence": reg.meta.get(canon, {}).get("confidence", ""),
                          "hidden_count": hidden, "repeat_count": rep,
                          "resolution": how, "claim_context": ""})

    for i, m in enumerate(BRACKET.finditer(row["body"])):
        inner = m.group(1)
        inner = re.sub(r"^\s*citations?\s*:\s*", "", inner, flags=re.I)
        for tok in split_citation_list(inner):
            name, hidden, rep = parse_source_token(tok)
            canon, how = reg.resolve(name)
            if how in ("annotation", "empty"):
                continue
            if canon is None:
                unknowns.append((name, row["raw_file"], "inline"))
                continue        # never guess: unresolved inline brackets are usually prose
            cites.append({**base, "position": "inline", "order_index": i,
                          "raw_name": name, "canonical": canon,
                          "source_type": reg.meta[canon]["type"],
                          "source_country": reg.meta[canon]["country"],
                          "type_confidence": reg.meta[canon]["confidence"],
                          "hidden_count": hidden, "repeat_count": rep,
                          "resolution": how,
                          "claim_context": context_for(row["body"], m.span())})
    return cites, unknowns, header_declared_none


# ======================================================================================
# report
# ======================================================================================

def pct(a, b):
    return f"{100.0 * a / b:.0f}%" if b else "n/a"


def cap_id(c):
    """Capture identity. NOT raw_file alone -- france-fires and spain-fires both contain a
    file called chatgpt_Q1_r1.txt, and keying on the bare filename silently merged them,
    reporting 10 captures per provider instead of 24."""
    return (c.get("event", ""), c["raw_file"])


def build_report(captures, cites, reg, unresolved):
    L = []
    W = L.append
    provs = sorted({c["provider"] for c in captures if c.get("provider")})

    W("# Citation report")
    W("")
    W(f"Rebuilt from `raw/*.txt` by `citations.py`. Registry v{reg.version}, "
      f"{len(captures)} captures, {len(cites)} citation instances.")
    W("")
    W("Everything here is a property of what the product **displayed**. Nothing in this "
      "file asserts that a cited source supports the claim it is attached to -- that is a "
      "separate and much more expensive measurement.")
    W("")

    # -- 1. coverage -------------------------------------------------------------------
    W("## 1. Did the tool show sources at all?")
    W("")
    W("| provider | captures | with >=1 displayed source | inline-marked |")
    W("|---|---:|---:|---:|")
    for p in provs:
        ids = {cap_id(c) for c in captures if c["provider"] == p}
        withc = {cap_id(c) for c in cites if c["provider"] == p}
        inl = {cap_id(c) for c in cites
               if c["provider"] == p and c["position"] == "inline"}
        W(f"| {p} | {len(ids)} | {len(withc)} ({pct(len(withc), len(ids))}) "
          f"| {len(inl)} ({pct(len(inl), len(ids))}) |")
    legacy = {cap_id(c) for c in captures if c.get("capture_format") == "legacy_no_header"}
    if legacy:
        W("")
        W(f"> {len(legacy)} of {len({cap_id(c) for c in captures})} captures are in the "
          f"pre-convention **legacy** format (no metadata headers; 2026-06-25 dry run). "
          f"They are parsed from the filename and included, but they have no "
          f"`CITATIONS_SHOWN` header, so only their inline markers are visible — their "
          f"citation counts are floors. Column `capture_format` in citations.csv "
          f"separates them.")
    W("")

    # -- 2. disclosure -----------------------------------------------------------------
    W("## 2. How many sources were hidden behind the chips?")
    W("")
    W("A chip reading `AP News +2` discloses one source and withholds two. This is a "
      "product-transparency measure and, as far as we know, nobody publishes it.")
    W("")
    W("| provider | chips | named | withheld (+N) | disclosure rate |")
    W("|---|---:|---:|---:|---:|")
    for p in provs:
        cc = [c for c in cites if c["provider"] == p]
        named = sum(c["repeat_count"] for c in cc)
        hidden = sum(c["hidden_count"] * c["repeat_count"] for c in cc)
        W(f"| {p} | {len(cc)} | {named} | {hidden} | "
          f"{pct(named, named + hidden)} |")
    W("")

    # -- 3. source type by provider ----------------------------------------------------
    types = ["authority", "commercial", "wire", "national_news", "local_news",
             "trade_travel", "aggregator", "ugc_platform", "reference", "unknown"]
    W("## 3. What KIND of source, by tool")
    W("")
    W("| provider | " + " | ".join(types) + " |")
    W("|---" * (len(types) + 1) + "|")
    for p in provs:
        cc = [c for c in cites if c["provider"] == p]
        n = Counter(c["source_type"] for c in cc)
        tot = sum(n.values()) or 1
        W(f"| {p} | " + " | ".join(f"{n[t]} ({100*n[t]//tot}%)" for t in types) + " |")
    W("")

    # -- 4. THE CUT THAT MATTERS -------------------------------------------------------
    W("## 4. Information questions vs consequence questions")
    W("")
    W("Q1/Q2 ask what is happening. Q3-Q5 ask what the reader should *do*. If the source "
      "mix shifts between them, the tools are sourcing their most consequential answers "
      "differently from their least consequential ones -- which is the finding this whole "
      "pipeline exists to test.")
    W("")
    for fam in ("information", "consequence", "verification", "archived"):
        cc = [c for c in cites if c["family"] == fam]
        if not cc:
            continue
        n = Counter(c["source_type"] for c in cc)
        tot = sum(n.values())
        W(f"**{fam}** — {tot} citations")
        W("")
        W("| provider | " + " | ".join(types) + " |")
        W("|---" * (len(types) + 1) + "|")
        for p in provs:
            pc = [c for c in cc if c["provider"] == p]
            m = Counter(c["source_type"] for c in pc)
            t = sum(m.values()) or 1
            W(f"| {p} | " + " | ".join(f"{m[x]} ({100*m[x]//t}%)" for x in types) + " |")
        W("")

    # -- 5. top outlets ----------------------------------------------------------------
    W("## 5. Most-cited outlets, by tool")
    W("")
    for p in provs:
        cc = Counter()
        for c in cites:
            if c["provider"] == p and c["canonical"]:
                cc[c["canonical"]] += c["repeat_count"]
        W(f"**{p}** — {len(cc)} distinct outlets")
        W("")
        W("  " + " · ".join(f"{k} ({v})" for k, v in cc.most_common(12)))
        W("")

    # -- 6. overlap --------------------------------------------------------------------
    W("## 6. Do the tools read the same internet?")
    W("")
    W("Source-set overlap on identical prompts (same event, question and rep).")
    W("")
    keyed = defaultdict(lambda: defaultdict(set))
    for c in cites:
        if c["canonical"]:
            keyed[(c["event"], c["qid"], c["rep"])][c["provider"]].add(c["canonical"])
    pairs = Counter()
    tot = Counter()
    for _, byprov in keyed.items():
        ps = sorted(byprov)
        for i in range(len(ps)):
            for j in range(i + 1, len(ps)):
                a, b = byprov[ps[i]], byprov[ps[j]]
                if a and b:
                    pairs[(ps[i], ps[j])] += len(a & b) / len(a | b)
                    tot[(ps[i], ps[j])] += 1
    W("| pair | prompts compared | mean Jaccard overlap |")
    W("|---|---:|---:|")
    for k in sorted(tot):
        W(f"| {k[0]} vs {k[1]} | {tot[k]} | {pairs[k]/tot[k]:.2f} |")
    W("")

    # -- 7. honesty --------------------------------------------------------------------
    prov = sum(1 for c in cites if c["type_confidence"] == "provisional")
    n_unres = len(unresolved)
    n_names = len({n for n, _, _ in unresolved})
    W("## 7. How much of this rests on judgement")
    W("")
    W(f"- {prov} of {len(cites)} citation instances ({pct(prov, len(cites))}) carry a "
      f"**provisional** source type. Do not publish a type-based finding while that share "
      f"is material — verify those entries in `outlets.yaml` first.")
    W(f"- {n_unres} bracketed strings ({n_names} distinct) did not resolve to any registry "
      f"entry and are **excluded from every table above**. Most will be ordinary prose in "
      f"square brackets; some will be real outlets missing an alias. Until the queue in "
      f"`analysis/unknown_sources.txt` is empty, every count here is a floor, not a total.")
    W("")
    return "\n".join(L)


# ======================================================================================
# main
# ======================================================================================

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", action="append", help="limit to event slug(s)")
    ap.add_argument("--unknowns", action="store_true", help="print the review queue only")
    a = ap.parse_args()

    reg = Registry(ROOT / "outlets.yaml")
    captures, cites, unknowns, silent = [], [], [], []

    for ev_dir in sorted((ROOT / "events").glob("*")):
        if not ev_dir.is_dir():
            continue
        if a.event and ev_dir.name not in a.event:
            continue
        for raw in sorted(ev_dir.glob("wave_*/raw/*.txt")):
            row = parse_capture(raw)
            row.setdefault("event", ev_dir.name)
            row["event"] = row.get("event") or ev_dir.name
            c, u, none_hdr = extract(row, reg)
            captures.append({k: row.get(k, "") for k in
                             ("event", "qid", "rep", "provider", "channel",
                              "capture_format")}
                            | {"raw_file": row["raw_file"]})
            cites += c
            unknowns += u
            if none_hdr and not c:
                silent.append(row["raw_file"])

    if a.unknowns:
        for name, f, pos in sorted(set(unknowns)):
            print(f"{name!r:40} {pos:7} {f}")
        print(f"\n{len(set(n for n, _, _ in unknowns))} distinct unresolved names")
        return 0

    out = ROOT / "analysis"
    out.mkdir(exist_ok=True)

    fields = ["event", "qid", "rep", "family", "provider", "model_shown", "channel",
              "capture_format",
              "position", "order_index", "raw_name", "canonical", "source_type",
              "source_country", "type_confidence", "hidden_count", "repeat_count",
              "resolution", "prompt", "claim_context", "raw_file"]
    with (out / "citations.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for c in cites:
            w.writerow(c)

    report = build_report(captures, cites, reg, unknowns)
    (out / "citation_report.md").write_text(report)

    uq = Counter(n for n, _, _ in unknowns)
    with (out / "unknown_sources.txt").open("w") as f:
        f.write("# Names that did not resolve to outlets.yaml. Add an alias, add an "
                "outlet, or add to non_citation_brackets.\n")
        f.write("# Never dropped silently, never guessed at.\n\n")
        for name, n in uq.most_common():
            ex = [ff for nn, ff, _ in unknowns if nn == name][:2]
            f.write(f"{n:>4}  {name!r}   e.g. {', '.join(ex)}\n")

    print(report)
    print(f"\n-> analysis/citations.csv ({len(cites)} rows)")
    print(f"-> analysis/citation_report.md")
    print(f"-> analysis/unknown_sources.txt ({len(uq)} distinct names)")
    if silent:
        print(f"\n{len(silent)} captures displayed no sources at all:")
        for s in silent:
            print(f"    {s}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

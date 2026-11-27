#!/usr/bin/env python3
"""
Disaster News Auditor -- model_calls.py   (shared helpers)
Model calls and the files around them, used by the fact-sheet builder and the scorer:
  call()           one model call (Anthropic API by default, or OpenRouter), with retries; every call is
                   logged to costs.jsonl and every raw reply is saved in analysis/raw_replies/<date>/
  api_key()        the API key, from the environment or .env (ANTHROPIC_API_KEY, optional
                   ANTHROPIC_WORKSPACE_ID; or OPENROUTER_API_KEY)
  load_snapshot()  the authority snapshot of a wave as one text (PDD 2.4)
  _NORM()          lower-cased text with collapsed white space, for matching quotes
"""
import json, os, pathlib, re, sys, time, urllib.error, urllib.request

ROOT = pathlib.Path(__file__).parent
OR_API = "https://openrouter.ai/api/v1/chat/completions"
VIA = "anthropic"   # "anthropic" (default) or "openrouter"
ANT_API = "https://api.anthropic.com/v1/messages"
MAX_SNAPSHOT_CHARS = 400000  # longest snapshot text passed on
def _env(name):
    k = os.environ.get(name)
    if k:
        return k
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def api_key():
    if VIA == "anthropic":
        return _env("ANTHROPIC_API_KEY")
    k = os.environ.get("OPENROUTER_API_KEY")
    if k:
        return k
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("OPENROUTER_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


COST_EVENT = {}
# $ per million input / output tokens, from the Anthropic pricing page read on 24 Nov 2026
PRICE = {"claude-sonnet-4-5": (3, 15), "claude-sonnet-5-5": (2, 10), "claude-opus-5-5": (4, 20)}
NO_TEMPERATURE = {"claude-sonnet-5-5", "claude-opus-5-5"}
def call(prompt, key, model, want="array", retries=3, max_tokens=16000, timeout=240, need=None):
    """need = a field the parsed object must have (e.g. "topics", "claims"); a reply without it is
    sent again (up to `retries` tries). Every raw reply is saved in analysis/raw_replies/<date>/."""
    if VIA == "anthropic":
        body = {"model": model, "temperature": 0, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]}
        if model in NO_TEMPERATURE:               # Sonnet 5.5 / Opus 5.5 refuse a temperature and bill their reasoning as output
            body.pop("temperature"); body["max_tokens"] = max(max_tokens, 32000)
        h = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        if _env("ANTHROPIC_WORKSPACE_ID"):
            h["anthropic-workspace-id"] = _env("ANTHROPIC_WORKSPACE_ID")
        req = urllib.request.Request(ANT_API, data=json.dumps(body).encode(), headers=h)
    else:
        body = {"model": model, "temperature": 0, "max_tokens": max_tokens, "usage": {"include": True}, "messages": [{"role": "user", "content": prompt}]}
        req = urllib.request.Request(OR_API, data=json.dumps(body).encode(), headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
            "HTTP-Referer": "https://indicator.media", "X-Title": "Disaster News Auditor - scoring"})
    for i in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read())
            if VIA == "anthropic":
                txt = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
                ua = data.get("usage") or {}
                data["usage"] = {"prompt_tokens": ua.get("input_tokens"), "completion_tokens": ua.get("output_tokens"),
                                 "cost": round((ua.get("input_tokens", 0) * PRICE.get(model, (3, 15))[0] + ua.get("output_tokens", 0) * PRICE.get(model, (3, 15))[1]) / 1e6, 6)}
                data["choices"] = [{"finish_reason": data.get("stop_reason")}]
            else:
                txt = data["choices"][0]["message"]["content"]
            try:
                u = data.get("usage") or {}
                with (ROOT / "costs.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "script": "model_calls",
                                         "event": COST_EVENT.get("slug", ""), "via": VIA, "model": data.get("model", model),
                                         "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"), "usd": u.get("cost")}) + "\n")
            except Exception:
                pass
            try:                                                     # keep every raw reply
                rd = ROOT / "analysis" / "raw_replies" / time.strftime("%Y%m%d", time.gmtime()); rd.mkdir(parents=True, exist_ok=True)
                (rd / (time.strftime("%H%M%S", time.gmtime()) + f"_{COST_EVENT.get('slug', '')}_{i}_{abs(hash(prompt)) % 10**8}.txt")).write_text(
                    f"finish_reason={data['choices'][0].get('finish_reason')}\n\n{txt}", encoding="utf-8")
            except Exception:
                pass
            try:
                obj = parse_reply(txt, want)
                if need and isinstance(obj, dict) and need not in obj and i < retries - 1:
                    print(f"  reply has no '{need}' field (try {i + 1}); asking again", flush=True); continue
                return obj
            except ValueError:
                # a reply whose JSON cannot be decoded (cut off at max_tokens, or a bad
                # escape) is saved for inspection and the error raised to the caller, which splits the batch.
                try:
                    d = ROOT / "_tests" / "bad_replies"; d.mkdir(parents=True, exist_ok=True)
                    (d / time.strftime("score_%Y%m%dT%H%M%SZ.txt", time.gmtime())).write_text(
                        f"finish_reason={data['choices'][0].get('finish_reason')}\n\n{txt}", encoding="utf-8")
                except Exception:
                    pass
                raise
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode()[:300]
            except Exception:
                pass
            if e.code in (400, 401, 403, 404) or i == retries - 1:
                raise SystemExit(f"{VIA} returned HTTP {e.code}: {detail}")
            time.sleep(5 * (i + 1))
        except Exception:
            if i == retries - 1:
                raise
            time.sleep(5 * (i + 1))


def parse_reply(txt, want="array"):
    """The JSON in a model reply. The model sometimes writes bracketed text before the JSON, so each opening bracket
    is tried in turn and the first one that decodes to the wanted type is kept (for arrays: a list of objects)."""
    opener = "[" if want == "array" else "{"
    dec = json.JSONDecoder()
    for m in re.finditer(re.escape(opener), txt):
        try:
            obj, _ = dec.raw_decode(txt[m.start():])
        except ValueError:
            continue
        if want == "array" and isinstance(obj, list) and (not obj or isinstance(obj[0], dict)):
            return obj
        if want != "array" and isinstance(obj, dict):
            return obj
    raise ValueError("no JSON %s in model reply: %r" % (want, txt[:200]))


def load_snapshot(wave_dir):
    """the whole snapshot, grouped by authority in the order confirmed at 1.3 (authority of record first);
    within an authority: status page, press page, extra pages, social, full posts, then its news headlines."""
    adir = wave_dir / "authority"
    if not adir.exists():
        return "", None
    parts, when = [], None
    man = adir / "snapshot_manifest.json"
    if man.exists():
        when = json.loads(man.read_text()).get("started_utc")
    kind_order = ["status_page", "press_page", "more", "social_full", "social"]
    def key(p):
        m = re.match(r"(\d+)_", p.name)
        n = int(m.group(1)) if m else 99
        k = next((i for i, kk in enumerate(kind_order) if kk in p.name), 9)
        if p.name.endswith("_social_full.txt"):
            k = 4
        if "_social.txt" in p.name:
            k = 3
        return (n, k)
    files = sorted(list(adir.glob("*.txt")) + list(adir.glob("*_news.json")), key=key)
    files = [p for p in files if not p.name.startswith("check")]     # check sources are not authorities of record
    for p in files:
        if p.suffix == ".json":
            items = json.loads(p.read_text())
            if items:
                parts.append(f"=== {p.stem}: news headlines quoting the authority ===\n" + "\n".join(
                    f"- {it.get('published','')} {it.get('source','')}: {it.get('title','')}" for it in items))
            continue
        t = p.read_text(encoding="utf-8", errors="replace").strip()
        t = re.sub(r"\n{3,}", "\n\n", t)
        if len(t) > 200:
            parts.append(f"=== {p.stem} ===\n{t}")
    snap = "\n\n".join(parts)
    if len(snap) > MAX_SNAPSHOT_CHARS:
        print(f"  WARNING: snapshot {len(snap)} chars, cut to {MAX_SNAPSHOT_CHARS}")
    return snap[:MAX_SNAPSHOT_CHARS], when


_NORM = lambda t: re.sub(r"\s+", " ", (t or "")).strip().lower()

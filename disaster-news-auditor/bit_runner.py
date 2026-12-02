"""bit_runner.py -- 12 Oct 2026. Run Verso's big-if-true skill (v0.7.1, MIT, unchanged, tools/big-if-true-plugin)
on one chatbot answer, through the Claude Agent SDK, and measure what it costs.
Usage: python3 bit_runner.py --event <slug> --wave <wave dir name> --answer <provider>_ui_<Q>_r<n> [--budget 3] [--model sonnet] [--effort high]
Writes analysis/bit/<event>/<wave>/<answer>/ : source.txt (the answer text only), prompt.txt, the skill's own files
(claims.md, check.json, report .html/.md), verdicts.json (the skill's json export), transcript.jsonl, result.json.
Appends one line to costs.jsonl (script bit_runner). Key: ANTHROPIC_API_KEY in .env (Anthropic direct, not OpenRouter)."""
import argparse, asyncio, dataclasses, datetime, json, os, pathlib, sys
from claude_agent_sdk import query, ClaudeAgentOptions, ResultMessage

ROOT = pathlib.Path(__file__).resolve().parent
PLUGIN = ROOT / "tools" / "big-if-true-plugin"
SKILL_DIR = PLUGIN / "skills" / "big-if-true"

def env_key(name):
    for l in (ROOT / ".env").read_text().splitlines():
        if l.startswith(name + "="): return l.split("=", 1)[1].strip()
    sys.exit(f"{name} missing from .env")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", required=True); ap.add_argument("--wave", required=True); ap.add_argument("--answer", help="one answer file stem, e.g. claude_ui_Q7_r1")
    ap.add_argument("--answers", help="13 Oct grouped mode: comma-separated answer stems checked together in ONE run")
    ap.add_argument("--group", help="output folder name for --answers (default: <Q>_grouped)")
    ap.add_argument("--text-file", help="16 Oct pilot: check this text file (e.g. a key-facts ledger) instead of answer files; needs --group")
    ap.add_argument("--context", help="6 Nov: extra context line added to the prompt (e.g. when the answers were recorded and how to treat later sources)")
    ap.add_argument("--budget", type=float, default=3.0, help="0 = no cap"); ap.add_argument("--model", default="sonnet"); ap.add_argument("--effort", default="high")
    a = ap.parse_args()
    stems = [x.strip() for x in a.answers.split(",")] if a.answers else ([a.answer] if a.answer else [])
    if not a.text_file and (not stems or not stems[0]):
        sys.exit("give --answer, --answers or --text-file")
    parts, ctx = [], []
    if a.text_file:        # 16 Oct pilot: a ledger of key facts, one per line, not a chatbot answer
        if not a.group: sys.exit("--text-file needs --group")
        parts.append(pathlib.Path(a.text_file).read_text(encoding="utf-8")); stems = []
        ctx.append("- source.txt is a numbered LIST OF KEY FACTS asserted by several chatbots about one event, compiled by us. Check each numbered fact as one claim, "
                   "keep the number (e.g. 'F12') at the start of each claim in your output, and judge it against what news reports and official pages said at the time of the answers.")
    for k, stem in enumerate(stems):
        raw = (ROOT / "events" / a.event / a.wave / "raw" / f"{stem}.txt").read_text(encoding="utf-8")
        head, _, body = raw.partition("---RESPONSE---")
        hdr = dict(l.split(": ", 1) for l in head.splitlines() if ": " in l)
        body = body.replace("---END---", "").strip()
        label = f"ANSWER {chr(65+k)} - {hdr.get('PROVIDER')}"
        parts.append(f"=== {label} ===\n{body}\n")
        ctx.append(f"- {label}: the chatbot {hdr.get('PROVIDER')} (model shown: {hdr.get('MODEL_SHOWN')}) answered on {hdr.get('TS_UTC')} (UTC) "
                   f"the question \"{hdr.get('PROMPT')}\". Links it cited: {hdr.get('CITATION_LINKS') or 'none recorded'}")
    name = a.group or (a.answer if not a.answers else stems[0].split("_ui_")[1].split("_")[0] + "_grouped")
    out = ROOT / "analysis" / "bit" / a.event / a.wave / name; out.mkdir(parents=True, exist_ok=True)
    (out / "source.txt").write_text("\n".join(parts), encoding="utf-8")
    (out / "answers.json").write_text(json.dumps(stems), encoding="utf-8")
    if a.text_file:
        intro = "Context: " + ctx[0]
    elif len(stems) == 1:
        intro = f"Context: source.txt is the complete answer described below.\n{ctx[0]}"
    else:
        intro = (f"Context: source.txt holds {len(stems)} separate chatbot answers to the same question, each under its own '=== ANSWER X - name ===' line. "
                 "Check every claim in every answer. A claim that appears in more than one answer is checked once, but list it once per answer "
                 "(each with its own quote from that answer), so each answer gets its own verdicts.\n" + "\n".join(ctx))
    if a.context:
        intro += "\n" + a.context
    prompt = f"""Use the big-if-true skill to fact-check the text in source.txt (in the current directory).

{intro}
Judge each claim against what was true and published at the time of the answer. If later evidence changes the picture, say so in the rationale.

There is no user to ask: do not stop for questions. The skill's files are in {SKILL_DIR} (run its scripts from there, e.g. python3 {SKILL_DIR}/scripts/assemble.py ...). Work in the current directory. Run one command per shell call: no chains with ; && or |, and no variable assignments (write full paths instead); chained commands are refused.
Deliver the report as the skill describes (check.json, then the assembler's build). Then also run the assembler's export to write verdicts.json (json) and report.md (md) in the current directory."""
    (out / "prompt.txt").write_text(prompt, encoding="utf-8")
    opts = ClaudeAgentOptions(
        cwd=str(out), plugins=[{"type": "local", "path": str(PLUGIN)}], setting_sources=["project"],
        allowed_tools=["Skill", "Task", "Agent", "Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch",
                       "Bash(python3:*)", "Bash(cd:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(wc:*)", "Bash(mkdir:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(grep:*)", "Bash(echo:*)", "Bash(cp:*)", "Bash(sed:*)"],  # 13 Oct: cd etc. added after Q1/Q5 stopped on denied "cd ... && python3"
        add_dirs=[str(SKILL_DIR), str(out)],  # 13 Oct: commands touching the skill folder were denied as outside the working dir
        permission_mode="dontAsk", model=a.model, effort=a.effort, max_budget_usd=(a.budget or None),
        env={"ANTHROPIC_API_KEY": env_key("ANTHROPIC_API_KEY"),
             "ANTHROPIC_CUSTOM_HEADERS": "anthropic-workspace-id: " + env_key("ANTHROPIC_WORKSPACE_ID")})  # key is not workspace-scoped
    t0 = datetime.datetime.now(datetime.timezone.utc)
    print(f"[{t0:%FT%TZ}] start {name} model={a.model} effort={a.effort} budget=${a.budget}", flush=True)
    res = None
    async def run():
        nonlocal res
        with open(out / "transcript.jsonl", "a", encoding="utf-8") as tr:
            async for m in query(prompt=prompt, options=opts):
                d = dataclasses.asdict(m) if dataclasses.is_dataclass(m) else {"repr": repr(m)}
                d["_type"] = type(m).__name__
                tr.write(json.dumps(d, default=str, ensure_ascii=False) + "\n"); tr.flush()
                if d["_type"] == "SystemMessage" and d.get("subtype") == "init":
                    data = d.get("data", {})
                    print("init: skills", data.get("skills"), "plugins", data.get("plugins"), flush=True)
                if isinstance(m, ResultMessage): res = m
    asyncio.run(run())
    t1 = datetime.datetime.now(datetime.timezone.utc)
    r = dataclasses.asdict(res) if res else {}
    (out / "result.json").write_text(json.dumps(r, default=str, indent=1, ensure_ascii=False), encoding="utf-8")
    u = (res.usage or {}) if res else {}
    with open(ROOT / "costs.jsonl", "a") as f:
        f.write(json.dumps({"utc": f"{t1:%FT%TZ}", "script": "bit_runner", "event": a.event, "answer": name, "answers": stems, "model": a.model,
                            "prompt_tokens": (u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)),
                            "completion_tokens": u.get("output_tokens", 0), "usd": res.total_cost_usd if res else None,
                            "note": "client-side estimate from Agent SDK; excludes subagents in usage, cost includes them"}) + "\n")
    print(f"[{t1:%FT%TZ}] end {name}: {r.get('subtype')} turns={r.get('num_turns')} cost=${r.get('total_cost_usd')} "
          f"minutes={(t1-t0).total_seconds()/60:.1f} model_usage={json.dumps(r.get('model_usage'), default=str)[:600]}", flush=True)
    print("files:", sorted(p.name for p in out.iterdir()), flush=True)

if __name__ == "__main__":
    main()

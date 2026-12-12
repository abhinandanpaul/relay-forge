"""Record a real bundled run and render static submission artifacts."""
import argparse
import json
import subprocess
import time
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from statistics import mean

from forge import DEMO_DOMAIN, DEMO_NAMES, DEMO_SAMPLES, analyze, demo_programs, stdin_for

REPO = "https://github.com/abhinandanpaul/relay-forge"
DOWNLOAD = REPO + "/releases/download/v0.1.0/Relay-Forge-Windows.zip"
ROOT = Path(__file__).resolve().parent
FAILURES = {"wrong answer", "runtime error", "timeout", "output limit"}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def record(out, seeds):
    timestamp = datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat(timespec="seconds")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    out.mkdir(parents=True, exist_ok=True)
    events = []
    started = time.monotonic_ns()

    def log(stage, detail):
        events.append({"stage": stage, "detail": detail,
                       "elapsed_ms": round((time.monotonic_ns() - started) / 1_000_000, 3)})

    run = demo_programs()
    options = dict(samples=DEMO_SAMPLES, proposals=[], example=True, stress=False)
    result = analyze(DEMO_DOMAIN, DEMO_NAMES, run, seed=42, record=log, **options)
    result.update({"problem": "Maximum non-empty subarray sum", "generated": timestamp, "commit": commit})
    suites = {"original": [], "improved": []}
    tests = []
    for index, case in enumerate(result["cases"], 1):
        case["id"] = f"T{index:02}"
        if case["group"] not in {"samples", "targeted"}:
            continue
        if case["group"] == "samples":
            suites["original"].append(case["id"])
        suites["improved"].append(case["id"])
        tests.append({"id": case["id"], "group": case["group"], "input": case["input"],
                      "stdin": stdin_for(case["input"]), "expected_stdout": case["reference"]["output"]})
    result["suites"] = suites
    write_json(out / "report.json", result)
    write_json(out / "tests.json", tests)
    log("Export verified test suite", {"tests": len(tests)})
    write_json(out / "events.json", events)
    summaries = []
    for seed in range(seeds):
        groups = analyze(DEMO_DOMAIN, DEMO_NAMES, run, seed=seed, **options)["groups"]
        summaries.append({key: {"tests": groups[key]["tests"], "caught": len(groups[key]["detected"])}
                          for key in ("samples", "random", "targeted")})
    benchmark = {"seeds": list(range(seeds)), "candidate_count": len(DEMO_NAMES),
                 "metrics": {key: {"mean_cases": mean(row[key]["tests"] for row in summaries),
                                   "mean_caught": mean(row[key]["caught"] for row in summaries)}
                             for key in summaries[0]}, "commit": commit, "per_seed": summaries}
    write_json(out / "benchmark.json", benchmark)


def format_input(values):
    return "[" + ", ".join(map(str, values)) + "]"


def rows_for_suite(report, suite):
    ids = set(report["suites"][suite])
    return [row for row in report["cases"] if row["id"] in ids]


def caught(name, rows):
    return any(row["candidates"][name]["verdict"] in FAILURES for row in rows)


def render(out):
    report = json.loads((out / "report.json").read_text("utf-8"))
    events = json.loads((out / "events.json").read_text("utf-8"))
    tests = json.loads((out / "tests.json").read_text("utf-8"))
    orig, improved = (rows_for_suite(report, suite) for suite in ("original", "improved"))
    candidates = report["candidates"]
    before = sum(caught(name, orig) for name in candidates)
    after = sum(caught(name, improved) for name in candidates)

    def badge(found):
        return '<span class="yes">Caught</span>' if found else '<span class="no">Not caught</span>'

    names = "".join(f"<th scope='col'>{escape(name)}</th>" for name in candidates)
    stage_markup = "".join(f"<li><span class='stage-indicator' aria-hidden='true'></span>"
                           f"<span>{escape(row['stage'])}</span><small>{row['elapsed_ms']:g} ms</small></li>"
                           for row in events)
    candidate_markup = "".join(
        f"<tr><th scope='row'>{escape(name)}</th><td>{badge(caught(name, orig))}</td>"
        f"<td>{badge(caught(name, improved))}</td></tr>" for name in candidates
    )
    matrix = []
    for row in improved:
        matrix_row = [f"<tr><th scope='row'>{escape(row['id'])}</th><td><code>{format_input(row['input'])}</code></td>"]
        for name in candidates:
            verdict = row["candidates"][name]["verdict"]
            if verdict in FAILURES:
                matrix_row.append("<td class='yes'>Caught</td>")
            else:
                matrix_row.append(f"<td class='no'>{'Pass' if verdict == 'pass' else escape(verdict)}</td>")
        matrix.append("".join(matrix_row) + "</tr>")
    counter = next((row for row in report["counterexamples"] if len(row["input"]) < row["original_length"]),
                   report["counterexamples"][0])
    test_markup = "".join(f"<tr><th scope='row'>{escape(row['id'])}</th>"
                          f"<td>{escape(row['group'].capitalize())}</td><td><code>{format_input(row['input'])}</code></td>"
                          f"<td><code>{escape(row['expected_stdout'])}</code></td></tr>" for row in tests)
    stamp = escape(report["generated"])
    revision = escape(report["commit"])
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Relay Forge · Recorded run</title>
<link rel="stylesheet" href="replay.css"><script src="replay.js" defer></script>
</head>
<body>
<header><a class="brand" href="./">Relay Forge</a><span>HOLOCRON 2026 · Problem Statement 4</span></header>
<main>
<section class="hero">
  <p class="provenance">Recorded run of the real Forge engine, generated <time>{stamp}</time>, commit <a href="{REPO}/commit/{revision}" title="{revision}"><code>{revision[:12]}</code></a></p>
  <h1>Can the tests catch a wrong solution?</h1>
  <p>{escape(report["problem"])}. Compare setter samples with the same suite strengthened by executed adversarial cases.</p>
  <nav aria-label="Project links"><a class="button primary" href="{DOWNLOAD}">Download Windows app</a><a class="button" href="{REPO}">GitHub repository</a><a href="report.json">Run JSON</a></nav>
</section>
<div class="overview">
  <section class="panel"><h2>Original vs improved</h2><div class="scores">
    <div><span>Setter samples</span><strong>{before}<i> / {len(candidates)}</i></strong><small>{len(orig)} tests</small></div>
    <div><span>Improved suite</span><strong>{after}<i> / {len(candidates)}</i></strong><small>{len(improved)} tests</small></div>
  </div><p>Scores count wrong candidates caught by each suite.</p></section>
  <section class="panel"><div class="heading"><h2>Run stages</h2><button id="replay">Replay stages</button></div>
    <ol id="stages" aria-label="Recorded stages">{stage_markup}</ol></section>
</div>
<section class="panel"><h2>Wrong solutions</h2><div class="scroll"><table><thead><tr><th scope="col">Candidate</th><th scope="col">Original suite</th><th scope="col">Improved suite</th></tr></thead><tbody>{candidate_markup}</tbody></table></div></section>
<section class="panel"><h2>Minimised counterexample</h2><p>{escape(counter["candidate"])} · {counter["original_length"]} → {len(counter["input"])} values</p>
<div class="counter"><div><span>Original input</span><code>{format_input(counter["original_input"])}</code></div>
<div><span>Shrunk input</span><code>{format_input(counter["input"])}</code></div>
<div><span>Expected</span><code>{escape(counter["expected"])}</code></div>
<div><span>Observed</span><code>{escape(counter["actual"])}</code></div></div></section>
<section class="panel"><h2>Kill matrix</h2><p>Each cell comes from the recorded execution for that input and candidate.</p>
<div class="scroll"><table><thead><tr><th scope="col">Test</th><th scope="col">Input</th>{names}</tr></thead><tbody>{''.join(matrix)}</tbody></table></div></section>
<section class="panel"><div class="heading"><h2>Exported test list</h2><a href="tests.json" download>Download JSON</a></div>
<div class="scroll"><table><thead><tr><th scope="col">Test</th><th scope="col">Suite</th><th scope="col">Input</th><th scope="col">Expected output</th></tr></thead><tbody>{test_markup}</tbody></table></div></section>
<footer>This page replays saved results in your browser. <a href="events.json">Stage events</a> · <a href="benchmark.json">Benchmark data</a></footer>
</main></body></html>
"""
    (out / "index.html").write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "docs")
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    if not args.render_only:
        if args.seeds < 1:
            parser.error("Use at least one benchmark seed.")
        record(args.out, args.seeds)
    render(args.out)


if __name__ == "__main__":
    main()

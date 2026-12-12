"""Generate adversarial ideas with Relay and verify them in the Forge judge."""
import argparse
import asyncio
import hashlib
import json
import os
from itertools import product
from pathlib import Path

import httpx

from forge import DEMO_DOMAIN, DEMO_SAMPLES, max_subarray
from forge_routes import DEMO_ALGORITHM, DEMO_PROBLEM
from forge_runner import IMAGE, DockerRunner
from forge_relay import RelayLink, json_source

CATEGORIES = {
    "empty": "Incorrectly allows an empty subarray.",
    "contiguity": "Combines separated positive values without respecting contiguity.",
    "prefix": "Considers only prefixes beginning at index zero.",
    "length": "Only considers subarrays of length at most three, including shorter subarrays.",
}
SMALL_DOMAIN = {"min_n": 1, "max_n": 4, "values": [-2, -1, 0, 1, 2]}
DRAFT_SCHEMA = "forge-discovery-draft/1"
CACHE_SCHEMA = "forge-discovery/1"
MAX_SOURCE = 1400


async def ask(relay, role, system, data, tier, max_tokens):
    text, route = await relay.complete(system, tier, data, max_tokens)
    answer = json.loads(json_source(text))
    if not isinstance(answer, dict):
        raise ValueError(f"{role} must return a JSON object.")
    return answer, {"role": role, **route}


async def generate(client, relay_url, relay_local):
    relay = RelayLink(relay_url, client, local_only=relay_local)
    reference = (
        "def solve(a):\n"
        "    run = best = a[0]\n"
        "    for x in a[1:]:\n"
        "        run = max(x, run + x)\n"
        "        best = max(best, run)\n"
        "    return best"
    )
    data = {"problem": DEMO_PROBLEM, "reference_algorithm": DEMO_ALGORITHM, "reference_source": reference,
            "samples": [{"input": a, "expected": max_subarray(a)} for a in DEMO_SAMPLES],
            "misconceptions": CATEGORIES}
    candidates, generator = await ask(
        relay, "Candidate generation",
        "Write four deliberately wrong variants of the provided reference, one per category. "
        "Each must implement def solve(a) returning one int and naturally pass the supplied sample cases. "
        "Use these implementation guides to isolate the misconceptions. For empty, modify only the return "
        "line of the reference so negative best becomes zero. For contiguity, sum positive values only if the "
        "array contains a positive value, otherwise return the largest element. For prefix, keep the largest "
        "prefix sum seen while accumulating from index zero. For length, enumerate each start index and all "
        "end indexes from start+1 through min(n,start+3) inclusive, preserving non-empty subarrays. "
        "Read through each source and correct syntax, undefined names, and failures on supplied samples. "
        "Do not special-case inputs or use imports or I/O. Output only a JSON object with these exact keys "
        "empty, contiguity, prefix, length, each mapping to a Python source string.",
        data, "heavy", 1250,
    )
    sources = {category: source for category, source in candidates.items()
               if category in CATEGORIES and isinstance(source, str) and 0 < len(source) <= MAX_SOURCE}
    targeted, tester = await ask(
        relay, "Targeted test generation",
        "Find valid integer arrays that expose each supplied flawed solve(a) versus the reference. "
        "Mentally evaluate the supplied Python on each proposed input and discard matching results. "
        "Return only one JSON object keyed by the exact candidate IDs (empty, contiguity, prefix, length). "
        "Each key maps to at most three {input: integer array, purpose: short explanation} objects. "
        "Use 1 to 8 values within -1000..1000 and avoid the supplied samples.",
        {**data, "candidates": sources}, "light", 800,
    )
    items = [{"category": category, "source": sources.get(category), "tests": targeted.get(category, [])}
             for category in CATEGORIES]
    return {"format": DRAFT_SCHEMA, "models": [generator, tester], "candidates": items}


def brute_force(a):
    return max(sum(a[i:j]) for i in range(len(a)) for j in range(i + 1, len(a) + 1))


def targeted_tests(tests):
    if not isinstance(tests, list):
        return []
    selected = set()
    for test in tests[:3]:
        if not isinstance(test, dict):
            continue
        a, purpose = test.get("input"), test.get("purpose")
        if (DEMO_DOMAIN.accepts(a) and len(a) <= 8 and list(a) not in DEMO_SAMPLES
                and isinstance(purpose, str) and 0 < len(purpose.strip()) <= 240):
            selected.add(tuple(a))
    return sorted(selected)


def candidate_batch(source):
    return f"""import json, sys
compiled = compile({source!r}, "candidate.py", "exec")
answers = []
for case in json.load(sys.stdin):
    namespace = {{}}
    exec(compiled, namespace)
    result = namespace["solve"](case)
    if type(result) is not int:
        raise ValueError("solve(a) must return int")
    answers.append(result)
print(json.dumps(answers))
"""


def verify(draft, runner):
    if draft.get("format") != DRAFT_SCHEMA:
        raise ValueError("Expected an AI discovery draft.")
    small = [list(a) for n in range(SMALL_DOMAIN["min_n"], SMALL_DOMAIN["max_n"] + 1)
             for a in product(SMALL_DOMAIN["values"], repeat=n)]
    stable_cases = DEMO_SAMPLES + small
    expected = [brute_force(a) for a in stable_cases]
    if expected != [max_subarray(a) for a in stable_cases]:
        raise ValueError("Reference disagrees with the exhaustive oracle.")
    records = {record["category"]: record for record in draft["candidates"]}
    accepted, discarded = [], []
    for category in CATEGORIES:
        record = records.get(category, {})
        source = record.get("source")
        if not isinstance(source, str) or not 0 < len(source) <= MAX_SOURCE:
            discarded.append({"category": category, "reason": "No usable source from model"})
            continue
        tests = targeted_tests(record.get("tests"))
        inputs = stable_cases + [list(a) for a in tests]
        outcome = runner.run_source(candidate_batch(source), json.dumps(inputs))
        if outcome.status != "ok":
            reason = "Compile error" if "SyntaxError:" in outcome.output else outcome.status
            discarded.append({"category": category, "reason": reason})
            continue
        try:
            actual = json.loads(outcome.output)
        except ValueError:
            actual = None
        if (not isinstance(actual, list) or len(actual) != len(inputs)
                or any(type(value) is not int for value in actual)):
            discarded.append({"category": category, "reason": "Malformed execution results"})
            continue
        sample_count = len(DEMO_SAMPLES)
        if actual[:sample_count] != expected[:sample_count]:
            discarded.append({"category": category, "reason": "Failed a setter sample"})
            continue
        witness = next((i for i in range(sample_count, len(stable_cases)) if actual[i] != expected[i]), None)
        if witness is None:
            discarded.append({"category": category, "reason": "No mismatch in exhaustive small domain"})
            continue
        observed = []
        for a, result in zip(tests, actual[len(stable_cases):]):
            correct = brute_force(a)
            if correct != max_subarray(a):
                raise ValueError("Reference disagrees with a targeted-case oracle result.")
            if correct != result:
                observed.append({"input": list(a), "expected": correct, "actual": result})
        accepted.append({
            "category": category, "misconception": CATEGORIES[category], "source": source,
            "samples_passed": sample_count, "small_inputs_checked": len(small),
            "witness": {"input": stable_cases[witness], "expected": expected[witness], "actual": actual[witness]},
            "tests_checked": len(tests), "tests": observed,
        })
    return {"format": CACHE_SCHEMA, "problem": DEMO_PROBLEM, "oracle_domain": SMALL_DOMAIN,
            "models": draft["models"], "accepted": accepted, "discarded": discarded,
            "judge": {"image": IMAGE, "run_id": os.environ.get("FORGE_PUBLIC_RUN_ID"),
                      "draft_sha256": hashlib.sha256(json.dumps(draft, sort_keys=True).encode()).hexdigest()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["generate", "verify"])
    parser.add_argument("path", type=Path, help="Path to the AI draft JSON file.")
    parser.add_argument("--relay-url")
    parser.add_argument("--relay-local", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "generate":
        if not args.relay_url:
            parser.error("Pass --relay-url to a separately running Relay router.")

        async def request_draft():
            async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=120) as client:
                return await generate(client, args.relay_url, args.relay_local)

        output = asyncio.run(request_draft())
        path = args.path
    else:
        if not args.output:
            parser.error("Pass --output to save the verified evidence.")
        output = verify(json.loads(args.path.read_text("utf-8")), DockerRunner({}))
        path = args.output
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

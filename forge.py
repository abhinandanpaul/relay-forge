"""Offline differential testing for a single length-prefixed integer array."""
import random
import time
from dataclasses import asdict, dataclass

MAX_SIZE = 100_000
MAX_VALUE = 10**12
TEST_BUDGET = 6


@dataclass(frozen=True)
class Domain:
    min_n: int
    max_n: int
    min_value: int
    max_value: int

    @classmethod
    def parse(cls, raw):
        keys = ("min_n", "max_n", "min_value", "max_value")
        if not isinstance(raw, dict) or any(type(raw.get(k)) is not int for k in keys):
            raise ValueError("Enter integer limits for the array length and values.")
        domain = cls(*(raw[k] for k in keys))
        if not (1 <= domain.min_n <= domain.max_n <= MAX_SIZE and
                -MAX_VALUE <= domain.min_value <= domain.max_value <= MAX_VALUE):
            raise ValueError("Use ordered length limits within 1–100,000 and value limits within ±10¹².")
        return domain

    def accepts(self, values):
        return (isinstance(values, (tuple, list)) and self.min_n <= len(values) <= self.max_n
                and all(type(n) is int and self.min_value <= n <= self.max_value for n in values))

    def clamp(self, value):
        return max(self.min_value, min(self.max_value, value))


@dataclass(frozen=True)
class Outcome:
    status: str
    output: str = ""


def stdin_for(values):
    return f"{len(values)}\n{' '.join(map(str, values))}\n"


def max_subarray(values):
    running = best = values[0]
    for x in values[1:]:
        running = max(x, running + x)
        best = max(best, running)
    return best


def demo_programs():
    def positive_sum(a):
        return sum(x for x in a if x > 0) if max(a) > 0 else max(a)

    def prefix_only(a):
        current, best = 0, a[0]
        for x in a:
            current += x
            best = max(best, current)
        return best

    def run(name, a):
        methods = {
            "Reference": max_subarray,
            "Empty allowed": lambda a: max(0, max_subarray(a)),
            "Sum of positives": positive_sum,
            "Ignores final element": lambda a: max_subarray(a[:-1] or a),
            "Prefixes only": prefix_only,
        }
        return Outcome("ok", str(methods[name](a)))

    return run


DEMO_DOMAIN = Domain(1, 10_000, -1000, 1000)
DEMO_NAMES = ["Empty allowed", "Sum of positives", "Ignores final element", "Prefixes only"]
DEMO_SAMPLES = [[1, 2, 3], [3, -2, -1], [0], [4], [1, 0, 1], [5, 1]]
DEMO_CASES = [
    ([-4, -2, -9], "All values are negative, so an empty answer is invalid."),
    ([3, -7, 4], "Positive values separated by a costly valley cannot be added together."),
    ([-2, 5], "The best subarray starts after index zero and includes the final element."),
]


def boundary_inputs(domain):
    lo, hi = domain.min_value, domain.max_value
    n = domain.min_n
    yield [lo] * n, "Minimum length with minimum values."
    yield [hi] * n, "Minimum length with maximum values."
    yield [domain.clamp(0)] * n, "Values nearest zero."
    n = min(domain.max_n, max(5, domain.min_n))
    yield [(lo, hi)[i % 2] for i in range(n)], "Alternating numeric extremes."
    yield [lo] * (n - 1) + [hi], "A maximum value at the final position."
    yield [hi] + [lo] * (n - 1), "A maximum value at the first position."
    yield [hi] * n, "Repeated maximum values."
    yield [lo] * n, "Repeated minimum values."


def random_inputs(domain, seed):
    rng = random.Random(seed)
    for _ in range(TEST_BUDGET * 2):
        n = rng.randint(domain.min_n, min(max(12, domain.min_n), domain.max_n))
        yield [rng.randint(domain.min_value, domain.max_value) for _ in range(n)]


def minimize(values, domain, fails, budget=8):
    """Keep the same verdict while trying bounded deletions and simpler values."""
    best = values
    probes = 0
    for divisor in (1, 2, 4, 8):
        width = min(len(best) - domain.min_n, max(1, len(best) // divisor))
        if width <= 0:
            break
        for start in (0, len(best) - width):
            candidate = best[:start] + best[start + width:]
            if candidate != best and domain.accepts(candidate):
                probes += 1
                if fails(candidate):
                    best = candidate
                    break
                if probes >= budget:
                    return best, probes
        if probes >= budget:
            return best, probes
    for simpler in (domain.clamp(0), domain.clamp(-1), domain.clamp(1)):
        if probes >= budget:
            break
        candidate = (simpler,) * len(best)
        if best != candidate and max(map(abs, candidate)) < max(map(abs, best)):
            probes += 1
            if fails(candidate):
                best = candidate
    return best, probes


def analyze(domain, names, run, *, samples, proposals, example, seed, stress, record=None):
    def event(stage, detail):
        if record is not None:
            record(stage, detail)

    started = time.monotonic()
    cache = {}
    stop_at = started + 150

    def outcome(name, values):
        if time.monotonic() >= stop_at:
            raise ValueError("Forge reached its run limit. Reduce the candidate count or start with a smaller project.")
        key = name, values
        if key not in cache:
            cache[key] = run(name, values)
        return cache[key]

    def verdict(reference, candidate):
        if reference.status != "ok":
            return "unverified"
        if candidate.status != "ok":
            return candidate.status
        return "pass" if reference.output.split() == candidate.output.split() else "wrong answer"

    def evaluate(group, values, intent):
        ref = outcome("Reference", values)
        row = {"group": group, "input": list(values), "intent": intent, "reference": asdict(ref), "candidates": {}}
        for name in names:
            result = outcome(name, values)
            row["candidates"][name] = {**asdict(result), "verdict": verdict(ref, result)}
        return row

    targeted = [(item["input"], item["intent"]) for item in proposals]
    if example:
        targeted.extend(DEMO_CASES)
    targeted.extend(boundary_inputs(domain))
    generators = {
        "samples": ((a, "Existing test.") for a in samples),
        "targeted": iter(targeted),
        "random": ((a, f"Uniform random baseline, seed {seed}.") for a in random_inputs(domain, seed)),
        "stress": iter([
            ([(domain.min_value, domain.max_value)[i % 2] for i in range(domain.max_n)],
             "Maximum length with alternating extreme values."),
        ] if stress else []),
    }
    groups = {}
    used = set()
    for group, generator in generators.items():
        cases = {}
        for values, intent in generator:
            arr = tuple(values)
            if group in ("targeted", "random") and arr in used:
                continue
            cases.setdefault(arr, intent)
            if len(cases) >= TEST_BUDGET:
                break
        groups[group] = cases
        if group == "samples":
            used.update(cases)
    budget = min(len(groups["targeted"]), len(groups["random"]))
    for group in ("targeted", "random"):
        groups[group] = dict(list(groups[group].items())[:budget])
    rows = []
    event("Prepare problem", {"candidates": len(names)})
    for group, cases in groups.items():
        if not cases:
            continue
        rows.extend(evaluate(group, values, intent) for values, intent in cases.items())
        event({"samples": "Run setter samples", "targeted": "Run targeted tests",
               "random": "Run seeded random baseline", "stress": "Run stress case"}[group],
              {"cases": len(cases), "candidate_evaluations": len(cases) * len(names)})
    summaries = {}
    counterexamples = []
    for group in groups:
        found = [name for name in names if any(row["group"] == group and
                 row["candidates"][name]["verdict"] in {"wrong answer", "runtime error", "timeout", "output limit"}
                 for row in rows)]
        summaries[group] = {"tests": len(groups[group]), "detected": found, "candidates": len(names)}
    for name in names:
        failure = next((row for group in ("targeted", "samples", "random", "stress") for row in rows
                        if row["group"] == group and row["candidates"][name]["verdict"] == "wrong answer"), None)
        if failure is None:
            continue
        original = tuple(failure["input"])

        def fails(values):
            return verdict(outcome("Reference", values), outcome(name, values)) == "wrong answer"

        reduced, probes = minimize(original, domain, fails, budget=8 if example else 4)
        counterexamples.append({
            "candidate": name, "group": failure["group"], "intent": failure["intent"],
            "original_length": len(original), "original_input": list(original), "input": list(reduced), "probes": probes,
            "expected": outcome("Reference", reduced).output, "actual": outcome(name, reduced).output,
        })
    event("Reduce counterexamples", {"cases": len(counterexamples),
                                     "reduction_probes": sum(row["probes"] for row in counterexamples)})
    seen = set().union(*(summary["detected"] for summary in summaries.values()))
    return {
        "format": "relay-forge/1", "domain": asdict(domain), "seed": seed, "groups": summaries,
        "candidates": names, "cases": rows, "counterexamples": counterexamples,
        "unverified_cases": sum(row["reference"]["status"] != "ok" for row in rows),
        "survivors": [name for name in names if name not in seen],
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }

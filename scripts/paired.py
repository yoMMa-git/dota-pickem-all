"""Ищем сравнения, в которых до пересмотра опубликованы одни и те же события."""

import json
from pathlib import Path
from collections import defaultdict, Counter
from statistics import mean
from scripts.experiment import distribution


def initial_events(entry):
    return [m for m in entry["events"] if m["kind"] in {"PROPOSAL", "OBJECTION"}]


def proposals(entry, agent, kind):
    return [
        m["choice"]["hero"]
        for m in entry["events"]
        if m["kind"] == kind and m["sender"] == agent
    ]


def paired(root):
    stats = Counter()
    examples = []
    for p in sorted((root / "checkpoints").glob("multi_agent--*.json")):
        q = p.with_name(p.name.replace("agent--", "agent-revision-"))
        if not q.exists():
            continue
        full, base = [json.loads(path.read_text()) for path in (p, q)]
        a, b = full["row"], base["row"]
        stats["pairs"] += 1
        if a["fallback"] or b["fallback"] or a["errors"] or b["errors"]:
            continue
        stats["without_errors"] += 1
        if not a["revised"]:
            continue
        stats["with_revision"] += 1
        if initial_events(full) != initial_events(base):
            continue
        stats["same_prefix"] += 1
        authors = {m["recipient"] for m in full["events"] if m["kind"] == "OBJECTION"}
        changed = [
            name
            for name in sorted(authors)
            if proposals(full, name, "REVISION")
            and set(proposals(full, name, "PROPOSAL"))
            != set(proposals(full, name, "REVISION"))
        ]
        if not changed:
            continue
        stats["proposal_changed"] += 1
        if set(a["picks"].split()) == set(b["picks"].split()):
            continue
        stats["trio_changed"] += 1
        examples.append(
            dict(
                case=a["case"],
                repeat=a["repeat"],
                agents=changed,
                with_revision=a["picks"],
                without_revision=b["picks"],
            )
        )
    return dict(counts=dict(stats), examples=examples)


def diagnostics(root):
    metrics = defaultdict(list)
    checked = 0
    for p in sorted((root / "checkpoints").glob("*.json")):
        entry = json.loads(p.read_text())
        r = entry["row"]
        for m in entry["events"]:
            for ref in m["choice"]["references"]:
                f = entry["facts"][ref]
                if (
                    not f["available"]
                    or f["hero"] != m["choice"]["hero"]
                    or not f["source"]
                ):
                    raise ValueError(f"{p} — {ref}")
                checked += 1
        metrics[r["method"] + " " + r["disabled"]].append(r)
    result = {}
    for label, rows in metrics.items():
        usable = [r for r in rows if not r["fallback"]]
        cases = defaultdict(list)
        for row in usable:
            cases[row["case"]].append(int(row["hit3"]))
        ci = (
            distribution([mean(values) for values in cases.values()])["mean_ci95"]
            if cases
            else None
        )
        result[label.strip()] = dict(
            total=len(rows),
            successful=len(usable),
            valid=sum(r["valid"] for r in rows),
            agent_errors=sum(r["errors"] for r in rows),
            hit3_case_ci95=ci,
            over45s=sum(r["ms"] > 45000 for r in rows),
        )
    return dict(groups=result, references=checked, comparison=paired(root))


if __name__ == "__main__":
    root = Path("reports/live")
    results = diagnostics(root)
    (root / "diagnostics.json").write_text(json.dumps(results, indent=2))
    print(results["comparison"])

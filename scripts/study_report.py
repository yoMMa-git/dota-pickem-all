"""Анализ сохранённых ответов. Незавершённые пары и резерв исключаются из сравнений."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
from scripts.experiment import distribution

criteria = ("role", "synergy", "counter", "strategy", "explanation", "items")


def assess(path, root):
    key = json.loads((root / "key.json").read_text())
    rows = json.loads((root / "results.json").read_text())
    scores = defaultdict(lambda: defaultdict(list))
    counts = defaultdict(lambda: [0, 0])
    seen = set()
    with path.open(encoding="utf-8-sig") as file:
        for record in csv.DictReader(file):
            idx = int(record["id"])
            if idx in seen or idx < 0 or idx >= len(key):
                raise ValueError("Повтор или неверный ID")
            seen.add(idx)
            row = rows[key[idx]]
            if row["fallback"]:
                raise ValueError("Резервный ответ в бланке")
            label = row["method"] + " " + row["disabled"]
            for field in criteria:
                v = record[field].strip()
                if v in ("", "Н/П"):
                    continue
                if v not in "1 2 3 4 5".split():
                    raise ValueError(f"{field} вне шкалы")
                scores[label][field].append(int(v))
            n = int(record.get("checked") or 0)
            k = int(record.get("supported") or 0)
            if not 0 <= k <= n:
                raise ValueError("Число подтверждений превышает число утверждений")
            counts[label][0] += k
            counts[label][1] += n
    return {
        name: dict(
            criteria={f: dict(n=len(v), mean=mean(v)) for f, v in scores[name].items()},
            supported=k,
            checked=n,
            share=k / n if n else None,
        )
        for name, (k, n) in counts.items()
        if n or scores[name]
    }


def summarize(root):
    entries = [
        json.loads(path.read_text())
        for path in sorted((root / "checkpoints").glob("*.json"))
    ]
    groups = defaultdict(list)
    full = {}
    compared = defaultdict(list)
    for entry in entries:
        row = entry["row"]
        groups[(row["method"], row["disabled"])].append(row)
        if (
            row["method"] == "multi_agent"
            and not row["disabled"]
            and not row["fallback"]
        ):
            full[(row["case"], row["repeat"])] = entry
    lines = [
        "# Контрольная серия",
        f"\nГотово {len(entries)} из 1350 расчётов, включая 150 локальных. Успешные ответы и резерв разделены.\n",
        "| Метод / отключение | Успех | Резерв | Hit@3 | Recall@10 | P50, с | P95, с | Токены в среднем | Согласие | Изменения |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for (m, disabled), rows in sorted(groups.items()):
        ok = [r for r in rows if not r["fallback"]]
        times = distribution([r["ms"] / 1000 for r in ok]) if ok else {}

        def avg(field):
            vals = [r[field] for r in ok if r[field] is not None]
            return f"{mean(vals):.3f}" if vals else "—"

        lines.append(
            f"|{m} {disabled}|{len(ok)}|{len(rows) - len(ok)}|{avg('hit3')}|{avg('recall10')}|{times.get('p50', 0):.2f}|{times.get('p95', 0):.2f}|{avg('tokens')}|{avg('agreement')}|{avg('changed')}|"
        )
        if disabled:
            for r in ok:
                ref = full.get((r["case"], r["repeat"]))
                if ref:
                    compared[disabled].append((ref["row"], r))
    lines += [
        "",
        "## Парное сравнение с полным советом",
        "",
        "Исключены переходы на правила. Сравнение по одному драфту и номеру повтора. Разность Hit@3 вычислена как полный совет минус вариант с отключением. Совпадение по времени и драфту не устраняет вариативность ответов модели.",
        "",
    ]
    for label, pairs in sorted(compared.items()):
        delta = [int(a["hit3"]) - int(b["hit3"]) for a, b in pairs]
        changes = [
            a["case"]
            for a, b in pairs
            if set(a["picks"].split()) != set(b["picks"].split())
        ]
        lines.append(
            f"- {label}. Пар {len(pairs)}, состав изменился в {len(changes)}, разность Hit@3 {mean(delta):+.3f}."
        )
        if label == "revision":
            for a, b in pairs:
                if a["revised"] and set(a["picks"].split()) != set(b["picks"].split()):
                    lines.append(
                        f"  Драфт {a['case']}, повтор {a['repeat']}. С пересмотром {a['picks']}, без него {b['picks']}."
                    )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--root", type=Path, default=Path("reports/live"))
    cli.add_argument("--expert", type=Path)
    args = cli.parse_args()
    if args.expert:
        print(json.dumps(assess(args.expert, args.root), ensure_ascii=False, indent=2))
    else:
        text = summarize(args.root)
        (args.root / "status.md").write_text(text)
        print(text)

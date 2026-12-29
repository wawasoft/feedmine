"""Cross-check the second reading and draft conservative review proposals."""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow.parquet as pq

from scripts.curate_opml_catalog import write_opml
from scripts.expansion.deep import pending
from scripts.expansion.propose import MANUAL_HOLDS, existing, propose
from scripts.expansion.review import csvrows, history, save

JUNK = {"http", "https"}


def merged(folder, base, followup):
    rows = {r["input_id"]: r for r in csvrows(folder / base)}
    extra = folder / followup
    if extra.exists():
        rows.update({r["input_id"]: r for r in csvrows(extra)})
    return rows


def screened(root, ids):
    out = {}
    for p in sorted((root / "screened").glob("*.parquet")):
        for r in pq.read_table(p).to_pylist():
            if r["input_id"] in ids:
                out[r["input_id"]] = r
    return out


def choose(row, screen, vote, check):
    """Accept only when the centroid, per-item classifier and terms agree."""
    if not row or not screen or not vote or not check:
        return None
    if screen["state"] not in ("topic", "candidate") or screen["media"] != "text":
        return None
    topic = vote["topic"]
    if not topic or topic != check["term_topic"] or screen["subcategory"] != topic:
        return None
    if check["risk"] or check["language"] != "en" or row["language"] != "en":
        return None
    tags = [t for t in check["tags"].split(", ") if t and t not in JUNK]
    if len({t.lower().removesuffix("s") for t in tags}) < 3:
        return None
    return {"subcategory": topic, "tags": ", ".join(tags), "hits": int(check["term_hits"])}


def run(root, report, catalog, out):
    rows = pending(report)
    scr = screened(root, rows)
    deep = root / "deep"
    votes = merged(deep, "votes.csv", "extended-votes.csv")
    checks = merged(deep, "checks.csv", "extended-checks.csv")
    hosts, names = existing(
        [
            catalog / "Feeds",
            root / "corrected/Feeds",
            root / "proposal/preview",
            root / "manual/preview",
        ]
    )
    known = history(catalog) | MANUAL_HOLDS
    db = sqlite3.connect(f"file:{root / 'queue.sqlite'}?mode=ro", uri=True)
    groups = defaultdict(list)
    changes = []
    counts = Counter()
    out.mkdir(parents=True, exist_ok=False)
    for i, row in rows.items():
        signal = choose(row, scr.get(i), votes.get(i), checks.get(i))
        if not signal:
            counts["no-evidence"] += 1
            continue
        if i in known:
            counts["known"] += 1
            continue
        raw, start = db.execute(
            "select result,started from attempts where id=? order by rowid desc limit 1",
            (i,),
        ).fetchone()
        state, source = propose(row, signal, json.loads(raw), start, hosts, names)
        counts[state] += 1
        if not source:
            continue
        groups[source.primary_relative_path].append(source)
        changes.append(
            dict(
                input_id=i,
                final_id=row["final_id"],
                language=row["language"],
                subcategory=source.subcategory,
                tags=signal["tags"],
                description=source.description,
            )
        )
    db.close()
    for name, sources in groups.items():
        write_opml(out / "preview" / name, sources[0].topic_label, sources)
    save(out / "decisions.csv", changes)
    (out / "summary.json").write_text(json.dumps(counts, indent=2, sort_keys=True) + "\n")
    print(len(rows), counts["no-evidence"], len(changes), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("root", "report", "catalog", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    run(
        args.root.resolve(),
        args.report,
        args.catalog,
        args.out,
    )

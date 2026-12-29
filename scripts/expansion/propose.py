"""Build an isolated human-review preview. No mutation of production."""

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from defusedxml import ElementTree as ET

from scripts.curate_opml_catalog import (
    TOPIC_RULES,
    CuratedSource,
    activity_for,
    classify_nature,
    default_enabled_for,
    quality_score,
    write_opml,
)
from scripts.expansion.review import csvrows, date, save
from scripts.expansion.screen import POLICY

RULES = {r.subcategory: r for r in TOPIC_RULES}


MANUAL_HOLDS = {
    r["input_id"] for r in csvrows(Path(__file__).with_name("manual-holds.csv"))
}


def gate(row, signal):
    if row.get("input_id") in MANUAL_HOLDS:
        return "hold"
    if row["state"].startswith("fetch:"):
        return "fetch"
    if row["state"] not in ("topic", "candidate") or row["media"] != "text":
        return "hold"
    if not signal:
        return "insufficient"
    if row["subcategory"] != signal["subcategory"]:
        return "disagree"
    return "review"


def normalized(title):
    return re.sub(r"\W", "", title.casefold())


def existing(roots):
    hosts = set()
    names = set()
    for root in roots:
        for p in root.rglob("*.opml"):
            for x in ET.parse(p).iter("outline"):
                if x.get("xmlUrl"):
                    hosts.add(urlsplit(x.get("xmlUrl")).hostname.removeprefix("www."))
                    names.add(normalized(x.get("title") or x.get("text", "")))
    return hosts, names


def propose(row, signal, a, start, hosts, names):
    url = a["chain"][-1]
    parsed = urlsplit(url)
    title = a["title"]
    host = parsed.hostname.removeprefix("www.")
    name = normalized(title)
    if host in hosts or name in names:
        return "possible-alias", None
    if (
        (
            parsed.query
            or "@" in parsed.path
            or re.search(r"(?i)(token|auth|secret|private|[a-f0-9]{32,})", parsed.path)
        )
        or len(name) < 4
        or len(title) > 110
        or "@" in title
        or title.startswith(("=", "+", "-"))
        or re.search(
            r"\b(?:test feed|untitled|my site|just another|sample blog|home page|feedburner)\b",
            title,
            re.I,
        )
    ):
        return "metadata", None
    texts = " ".join(
        [title, url, a["description"]] + [x[0] + " " + x[3] for x in a["items"]]
    )
    if re.search(
        r"(?i)free (?:medical )?(?:e-?books|downloads)|promote your books|\bepub\b|download (?:pdf|mp3)|(?:buy now|add to cart|shop now|discount code|limited time offer|sponsored post)|warez|libgen|z-library|free streaming|subscribe to (?:read|continue)|\bpatreon exclusive\b",
        texts,
    ):
        return "access-review", None
    if POLICY.search(texts) or re.search(
        r"\b(?:pornhub|xvideos|xhamster|xnxx|togel|sbobet|sex videos|cam girls|bet365|onlyfans|torrent download|nsfw|mod apk|erotic stories)\b",
        texts,
        re.I,
    ):
        return "policy", None
    tags = signal["tags"].split(", ")
    if len({t.lower().removesuffix("s") for t in tags}) < 3:
        return "insufficient", None
    rule = RULES[signal["subcategory"]]
    now = datetime.fromtimestamp(start, timezone.utc)
    dates = [t for x in a["items"] if (t := date(x[2])) and t <= now]
    if not dates:
        return "date", None
    latest = max(dates).isoformat()
    activity, days = activity_for(latest, len(a["items"]), now)
    nature = classify_nature(title, a["description"], [x.lower() for x in tags])
    description = f"{title} covers {', '.join(tags[:-1])} and {tags[-1]}."
    if title.endswith((".", "!", "?")) or len(title) > 60:
        description = f"Posts about {', '.join(tags[:-1])} and {tags[-1]}."
    source = CuratedSource(
        source_id=row["final_id"],
        title=title,
        xml_url=url,
        site_url=None,
        description=description,
        tags=tags,
        language=row["language"],
        status="done",
        articles_fetched=len(a["items"]),
        latest_item_at=latest,
        topic_order=rule.order,
        topic_key=rule.key,
        topic_label=rule.label,
        subcategory=rule.subcategory,
        nature=nature,
        activity=activity,
        quality_score=quality_score(description, tags, len(a["items"]), activity),
        default_enabled=default_enabled_for(nature, days),
        media_kind="text",
        country=None,
        old_files=[],
    )
    hosts.add(host)
    names.add(name)
    return "preview", source


def build(root, catalog, out, batches):
    db = sqlite3.connect(root / "queue.sqlite")
    hosts, names = existing([catalog / "Feeds", root / "corrected/Feeds"])
    groups = defaultdict(list)
    summary = {}
    auditable = []
    out.mkdir(parents=True, exist_ok=False)
    for batch in batches:
        signals = {
            r["input_id"]: r
            for r in csvrows(root / "screened" / (batch + "-evidence.csv"))
        }
        ledger = []
        counts = Counter()
        for row in csvrows(root / "screened" / (batch + ".csv")):
            i = row["input_id"]
            signal = signals.get(i)
            state = gate(row, signal)
            if state == "review":
                raw, start = db.execute(
                    "select result,started from attempts where id=? order by rowid desc limit 1",
                    (i,),
                ).fetchone()
                state, source = propose(
                    row, signal, json.loads(raw), start, hosts, names
                )
                if source:
                    groups[source.primary_relative_path].append(source)
                    if batch != "second":
                        auditable.append(
                            [i, source.subcategory, source.title, source.tags]
                        )
            counts[state] += 1
            ledger.append(
                dict(
                    input_id=i,
                    final_id=row["final_id"],
                    origin=row["origin"],
                    screen=row["state"],
                    decision=state,
                    language=row["language"],
                    proposed_subcategory=signal["subcategory"] if signal else "",
                    matching_items=signal["hits"] if signal else 0,
                )
            )
        save(out / (batch + ".csv"), ledger)
        summary[batch] = counts
    for name, sources in groups.items():
        write_opml(out / "preview" / name, sources[0].topic_label, sources)
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n"
    )
    sample = sorted(
        auditable, key=lambda r: hashlib.sha256(("recheck:" + r[0]).encode()).digest()
    )[:200]
    (root / (out.name + "-audit.json")).write_text(
        json.dumps(sample, ensure_ascii=False)
    )
    print(
        sum(sum(c.values()) for c in summary.values()),
        "screened;",
        sum(map(len, groups.values())),
        "preview",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("directory", "catalog", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--waves", type=int, default=8)
    args = parser.parse_args()
    build(
        args.directory,
        args.catalog,
        args.output,
        ["second"] + ["wave" + str(n) for n in range(1, args.waves + 1)],
    )

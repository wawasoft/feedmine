"""Screen completed waves, retaining local evidence and public-safe decisions."""

import argparse
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from scripts.curate_opml_catalog import (
    TOPIC_RULES,
    activity_for,
    classify_nature,
    default_enabled_for,
)
from scripts.expansion.collect import sid
from scripts.expansion.review import csvrows, date, flags, history, infer, save
from scripts.expansion.topics import Topics, training

TOPICS = {r.subcategory: r.label for r in TOPIC_RULES}
POLICY = re.compile(
    r"comments? (?:on|for)|comentários (?:em|sobre)|hello world!|just another wordpress|casino|porn|viagra|betting|\bxxx\b|online slots|破解|博彩|gambling|sportsbook|erotica|adult content|escort service|slot gacor|iptv|cracked software|paywall|subscribers only|paid subscribers|迁移通知|moved to a new",
    re.I,
)


def document(a):
    if "error" in a:
        return ""
    return " ".join(
        [a["title"]] * 2
        + [a["description"]] * 2
        + [x[0] + " " + x[3][:180] for x in a["items"][:15]]
    )


def screen(a, started, known, prediction):
    row = dict(
        final_id="",
        state="",
        language="",
        media="",
        topic="",
        subcategory="",
        margin=None,
        activity="",
        nature="",
        enabled=None,
        items=0,
        tags="",
        title="",
        links="",
    )
    if "error" in a:
        error = a["error"]
        row["state"] = "fetch:" + (
            error if re.fullmatch("[a-zA-Z0-9_-]{1,60}", error) else "invalid"
        )
        return row
    reasons = flags(a["chain"], known)
    items = a["items"]
    title = a["title"]
    lang = infer([x[0] + " " + x[3] for x in items])
    reported = a["language"].lower().replace("_", "-").split("-")[0].strip()
    if lang == "und" or (reported and reported not in (lang, "und")):
        reasons.append("language")
    if lang != "en":
        reasons.append("translation")
    if len(items) < 3 or not title or len(document(a)) < 140:
        reasons.append("thin")
    if POLICY.search(document(a)):
        reasons.append("policy")
    sub, margin, tags = prediction
    if margin < 0.045 or sub not in TOPICS:
        reasons.append("topic")
    if len(tags) < 3:
        reasons.append("tags")
    now = datetime.fromtimestamp(started, timezone.utc)
    dates = [d for x in items if (d := date(x[2])) and d <= now]
    activity, days = activity_for(
        max(dates).isoformat() if dates else None, len(items), now
    )
    nature = classify_nature(title, a["description"], tags)
    links = set()
    for x in items:
        try:
            if x[1].startswith(("http://", "https://")):
                links.add(sid(x[1])[:24])
        except ValueError:
            pass
    if len(links) < 3:
        reasons.append("links")
    row.update(
        final_id=sid(a["chain"][-1]),
        state="+".join(reasons) or "candidate",
        language=lang,
        media="audio" if a["audio"] else "text",
        topic=TOPICS.get(sub, ""),
        subcategory=sub,
        margin=margin,
        activity=activity,
        nature=nature,
        enabled=default_enabled_for(nature, days),
        items=len(items),
        tags=", ".join(tags),
        title=title,
        links=" ".join(sorted(links)),
    )
    return row


def process(db, dest, batch, model, known):
    rows = []
    query = """select id,origin,result,started from queue join attempts using(id)
    where batch=? and attempts.rowid=(select max(rowid) from attempts a where a.id=queue.id) order by id"""
    cursor = db.execute(query, (batch,))
    while chunk := cursor.fetchmany(250):
        feeds = [json.loads(x[2]) for x in chunk]
        guesses = model.predict([document(a) for a in feeds])
        for (i, origin, _, started), feed, guess in zip(
            chunk, feeds, guesses, strict=True
        ):
            row = screen(feed, started, known, guess)
            rows.append(dict(input_id=i, origin=origin, **row))
    if (
        len(rows)
        != db.execute("select count(*) from queue where batch=?", (batch,)).fetchone()[
            0
        ]
    ):
        raise ValueError("incomplete wave")
    path = dest / (batch + ".parquet")
    pq.write_table(
        pa.Table.from_pylist(rows), path.with_suffix(".tmp"), compression="zstd"
    )
    path.with_suffix(".tmp").replace(path)


def export(dest, batches):
    # Cross-wave identity collisions and shared item URLs can invalidate earlier suggestions.
    from collections import Counter

    ids = Counter()
    links = Counter()
    for batch in batches:
        for row in pq.read_table(
            dest / (batch + ".parquet"), columns=["final_id", "links"]
        ).to_pylist():
            if row["final_id"]:
                ids[row["final_id"]] += 1
            links.update(row["links"].split())
    for batch in batches:
        rows = pq.read_table(dest / (batch + ".parquet")).to_pylist()
        for r in rows:
            items = r.pop("links").split()
            r.pop("title")
            r.pop("tags")
            if ids[r["final_id"]] > 1 or (
                len(items) >= 10
                and sum(links[i] > 1 for i in items) >= 0.8 * len(items)
            ):
                r["state"] = (
                    "duplicate-review"
                    if r["state"] == "candidate"
                    else r["state"] + "+duplicate-review"
                )
        save(dest / (batch + ".csv"), rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    db = sqlite3.connect(args.directory / "queue.sqlite", timeout=30)
    known = history(args.catalog) | {
        r["final_id"] for r in csvrows(args.directory / "pilot.csv") if r["final_id"]
    }
    model = Topics(training(args.catalog))
    dest = args.directory / "screened"
    dest.mkdir(exist_ok=True)
    batches = []
    for batch in ["second"] + ["wave" + str(n) for n in range(1, 9)]:
        while True:
            count, done = db.execute(
                "select count(*),sum(exists(select 1 from attempts where attempts.id=queue.id)) from queue where batch=?",
                (batch,),
            ).fetchone()
            if count and count == done:
                break
            if not args.wait or not count:
                break
            time.sleep(15)
        if count != done:
            break
        if args.refresh or not (dest / (batch + ".parquet")).exists():
            process(db, dest, batch, model, known)
        batches.append(batch)
        print(batch, done, flush=True)
    export(dest, batches)

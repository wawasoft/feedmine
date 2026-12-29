"""Reconcile pilot evidence and triage the second cohort offline."""

import argparse
import csv
import gzip
import json
import re
import sqlite3
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import py3langid
import pyarrow.parquet as pq
from defusedxml import ElementTree as Safe

from scripts.curate_opml_catalog import TOPIC_RULES
from scripts.expansion.collect import clean, read, sid


def infer(texts):
    chunks = [" ".join(texts[i::2])[:1800] for i in (0, 1)]
    if min(map(len, chunks)) < 60:
        return "und"
    votes = [py3langid.classify(x)[0] for x in chunks]
    return votes[0] if votes[0] == votes[1] else "und"


def flags(chain, history):
    result = []
    if any(sid(u) in history for u in chain):
        result.append("history")
    if len({urlsplit(u).hostname.removeprefix("www.") for u in chain}) > 1:
        result.append("redirect")
    return result


def csvrows(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def history(root):
    ids = set()
    for p in (root / "Feeds").rglob("*.opml"):
        ids.update(re.findall(r'feedmineSourceId="([a-f0-9]{64})"', p.read_text()))
    if not ids:
        raise ValueError("missing catalog")
    for p in [
        Path("editorial/feed-curation/policy-exclusions.csv"),
        *root.glob("reviews/*/removed.csv"),
    ]:
        ids.update(r["source_id"] for r in csvrows(p))
    with gzip.open("editorial/feed-curation/source-aliases.csv.gz", "rt") as f:
        ids.update(r["old_source_id"] for r in csv.DictReader(f))
    return ids


def date(s):
    try:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            d = parsedate_to_datetime(s)
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(
            timezone.utc
        )
    except (ValueError, TypeError, OverflowError):
        return None


def save(p, rows):
    with p.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def overrides():
    return {
        x["source_id"]: x["subcategory"]
        for x in csvrows(Path(__file__).with_name("pilot-topics.csv"))
    }


def pilot(args, db, known):
    edits = overrides()
    dest = args.directory
    aliases = {
        r["old_source_id"]: r["canonical_source_id"]
        for r in csvrows(args.survey / "audit/source-aliases.csv")
    }
    articles = defaultdict(list)
    for x in pq.read_table(
        args.survey / "pilot_merged_parts",
        columns=["source_id", "title", "summary", "content_text", "position"],
    ).to_pylist():
        articles[x["source_id"]].append(
            (
                x["position"],
                clean(x["title"]) + " " + clean(x["summary"] or x["content_text"]),
            )
        )
    ledger = []
    groups = defaultdict(list)
    corrections = []
    with zipfile.ZipFile(args.inputs / "FeedMine-Curadoria.zip") as z:
        decisions = {
            x["source_id"]: x for x in read(z, "preview/source-placement-decisions")
        }
        blocked = {x["source_id"] for x in read(z, "exclusions")}
        quarantine = {x["old_source_id"]: x for x in read(z, "audit/quarantine")}
        nodes = {
            x.get("feedmineSourceId"): x
            for n in z.namelist()
            if n.endswith(".opml")
            for x in Safe.fromstring(z.read(n)).iter("outline")
            if x.get("xmlUrl")
        }
    for i, url in db.execute(
        "select id,url from queue where batch in ('pilot','retry') order by id"
    ):
        j = aliases.get(i, i)
        row = dict(
            input_id=i,
            final_id=j,
            state="staged",
            changes="",
            language="",
            media="",
            topic="",
            followup="",
        )
        ledger.append(row)
        if i in quarantine:
            row.update(state=quarantine[i]["reason"], final_id="")
            a = db.execute(
                "select result from attempts where id=? order by started desc limit 1",
                (i,),
            ).fetchone()
            if a:
                row["followup"] = json.loads(a[0]).get("error", "recovered-review")
            continue
        if j in blocked:
            row["state"] = "excluded"
            continue
        d = decisions[j].copy()
        if sid(d["xml_url"]) != j:
            raise ValueError("identity")
        reasons = flags([url, d["xml_url"]], known)
        if reasons:
            row["state"] = "+".join(reasons)
        x = nodes[j]
        changes = []
        host = urlsplit(d["xml_url"]).hostname
        if host == "peter267.github.io":
            row["state"] = "migration-review"
        if j in edits:
            if edits[j] == "commercial-review":
                row["state"] = "commercial-review"
            else:
                rule = next(r for r in TOPIC_RULES if r.subcategory == edits[j])
                key = f"{rule.order:02}_" + rule.label.replace(" ", "_")
                d.update(
                    topic=rule.label,
                    subcategory=rule.subcategory,
                    new_file=f"{key}/{key}.opml",
                )
                x.set("feedmineTopic", rule.label)
                x.set("feedmineSubcategory", rule.subcategory)
                changes.append("topic")
        if not d["language"]:
            lang = infer([s for _, s in sorted(articles[i])])
            if host in ("kekkj123.github.io", "blog.sean.taipei", "peter267.github.io"):
                lang = "zh"
            if host == "aaraalto.com":
                lang = "en"
            if lang != "und":
                d["language"] = lang
                x.set("language", lang)
                changes.append("language")
        if d["media_kind"] == "audio":
            evidence = json.loads((dest / (j + ".json")).read_text())
            if (
                len(evidence["items"]) >= 5
                and not evidence["audio"]
                and sid(evidence["chain"][-1]) == j
            ):
                d["media_kind"] = "text"
                x.set("feedmineMediaKind", "text")
                changes.append("media")
            else:
                row["state"] = "media-review"
        if urlsplit(d["xml_url"]).hostname == "silencionoestudio.com.br":
            d.update(
                topic="Music & Audio",
                subcategory="Music",
                new_file="16_Music_&_Audio/16_Music_&_Audio.opml",
            )
            x.set("feedmineTopic", d["topic"])
            x.set("feedmineSubcategory", d["subcategory"])
            changes.append("topic")
        row.update(
            changes="+".join(changes),
            language=d["language"] or "und",
            media=d["media_kind"],
            topic=d["topic"],
        )
        if row["state"] == "staged":
            corrections.append(d)
            groups[d["new_file"]].append((d, x))
    if len({r["final_id"] for r in ledger if r["final_id"]}) != len(decisions) + len(
        blocked
    ):
        raise ValueError("incomplete mapping")
    save(dest / "pilot.csv", ledger)
    save(dest / "decisions.csv", corrections)
    for name, entries in groups.items():
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("unsafe path")
        root = ET.Element("opml", version="2.0")
        ET.SubElement(ET.SubElement(root, "head"), "title").text = entries[0][0][
            "topic"
        ]
        body = ET.SubElement(root, "body")
        subs = {}
        for d, x in sorted(entries, key=lambda e: (e[0]["subcategory"], e[0]["title"])):
            sub = d["subcategory"]
            if sub not in subs:
                subs[sub] = ET.SubElement(body, "outline", text=sub, title=sub)
            subs[sub].append(x)
        target = dest / "corrected" / "Feeds" / path
        target.parent.mkdir(exist_ok=True, parents=True)
        ET.indent(root)
        ET.ElementTree(root).write(target, encoding="utf-8", xml_declaration=True)


async def check_media(args):
    import asyncio
    import ssl

    import aiohttp
    import certifi

    from scripts.expansion.collect import checked_socket, fetch

    with zipfile.ZipFile(args.inputs / "FeedMine-Curadoria.zip") as z:
        rows = read(z, "preview/source-placement-decisions")
    connector = aiohttp.TCPConnector(
        socket_factory=checked_socket,
        ssl=ssl.create_default_context(cafile=certifi.where()),
    )
    async with aiohttp.ClientSession(
        connector=connector,
        cookie_jar=aiohttp.DummyCookieJar(),
        timeout=aiohttp.ClientTimeout(total=13),
    ) as session:
        for row in rows:
            if row["media_kind"] != "audio":
                continue
            target = args.directory / (row["source_id"] + ".json")
            if not target.exists():
                result = await fetch(session, row["xml_url"], defaultdict(asyncio.Lock))
                target.write_text(json.dumps(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("directory", "survey", "catalog"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--inputs", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--check-media", action="store_true")
    args = parser.parse_args()
    if args.check_media:
        import asyncio

        asyncio.run(check_media(args))
    db = sqlite3.connect(args.directory / "queue.sqlite")
    known = history(args.catalog)
    pilot(args, db, known)

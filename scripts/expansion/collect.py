"""Bounded public RSS/Atom sampling. Run from repo root via python -m."""

import argparse
import asyncio
import csv
import hashlib
import html
import io
import ipaddress
import json
import re
import socket
import sqlite3
import ssl
import time
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import urljoin

import aiohttp
import certifi
from defusedxml import ElementTree as ET
from yarl import URL

from scripts.catalog_identity import compute_source_id as sid
from scripts.catalog_identity import request_url


def sample(groups, n):
    total = sum(map(len, groups.values()))
    if not 0 < n <= total:
        raise ValueError("invalid sample size")
    counts = {k: n * len(v) // total for k, v in groups.items()}
    for k in sorted(groups, key=lambda k: (-(n * len(groups[k]) % total), k))[
        : n - sum(counts.values())
    ]:
        counts[k] += 1
    return [
        i
        for k in sorted(groups)
        for i in sorted(
            groups[k], key=lambda i: hashlib.sha256(("fm1:" + i).encode()).digest()
        )[: counts[k]]
    ]


def public(ip):
    a = ipaddress.ip_address(ip)
    a = getattr(a, "ipv4_mapped", None) or a
    if not a.is_global or a.is_multicast or a.is_reserved:
        raise ValueError("non-public")


def checked_socket(info):
    public(info[4][0])
    return socket.socket(*info[:3])


def clean(s,limit=400):
    return " ".join(html.unescape(re.sub("<[^>]*>", " ", s or "")).split())[:limit]


def parse(data, *, extended=False):
    root = ET.fromstring(data)
    for x in root.iter():
        x.tag = x.tag.split("}")[-1]
    if root.tag not in ("rss", "feed", "RDF"):
        raise ValueError("not-feed")
    channel = root if root.tag == "feed" else root.find("channel")
    if channel is None:
        raise ValueError("missing-channel")
    out = dict(
        title=clean(channel.findtext("title")),
        description=clean(
            channel.findtext("description") or channel.findtext("subtitle")
        ),
        language=channel.findtext("language")
        or channel.get("{http://www.w3.org/XML/1998/namespace}lang", ""),
        items=[],
        audio=0,
    )
    for x in root if root.tag == "RDF" else channel:
        if x.tag not in ("item", "entry"):
            continue
        link = next(
            (
                a.get("href") or a.text
                for a in x.findall("link")
                if a.get("rel", "alternate") == "alternate"
            ),
            "",
        )
        out["audio"] += any(
            a.get("type", "").startswith("audio/")
            and (a.tag == "enclosure" or a.get("rel") == "enclosure")
            for a in x
        )
        out["items"].append(
            [
                clean(x.findtext("title")),
                (link or "")[:1000],
                clean(
                    x.findtext("published")
                    or x.findtext("pubDate")
                    or x.findtext("date")
                    or x.findtext("updated")
                ),
                max((clean(x.findtext(k),1600) for k in ("summary","description","content","encoded")),key=len) if extended else clean(
                    x.findtext("summary")
                    or x.findtext("description")
                    or x.findtext("content")
                    or x.findtext("encoded")
                ),
            ]
        )
        if len(out["items"]) == 30:
            break
    return out


def read(z, name):
    return list(csv.DictReader(io.StringIO(z.read(name + ".csv").decode("utf-8-sig"))))


def inventory(db, folder):
    paths = [folder / ("FeedMine-" + s + ".zip") for s in ("Expansao", "Curadoria")]
    digest = "".join(hashlib.sha256(p.read_bytes()).hexdigest() for p in paths)
    db.executescript("""create table if not exists inputs(digest text);
    create table if not exists queue(id text primary key,url text,origin text,title text,batch text);
    create table if not exists attempts(id text,started real,result text);create index if not exists attempt_id on attempts(id);""")
    if row := db.execute("select digest from inputs").fetchone():
        if row[0] != digest:
            raise ValueError("changed inputs")
        return
    with zipfile.ZipFile(paths[0]) as z:
        rows = read(z, "candidatos")
        pilot = {sid(r["url_feed"]) for r in read(z, "piloto-1000")}
    with zipfile.ZipFile(paths[1]) as z:
        retry = {r["old_source_id"] for r in read(z, "audit/quarantine")}
    groups = defaultdict(list)
    for r in rows:
        i = sid(r["url_feed"])
        if i not in pilot:
            groups[r["origem"]].append(i)
    selected = set(sample(groups, 2000))
    if len(pilot) != 1000 or len(selected) != 2000 or not retry <= pilot:
        raise ValueError("cohort")
    with db:
        for r in rows:
            i = sid(r["url_feed"])
            batch = (
                "retry"
                if i in retry
                else "pilot"
                if i in pilot
                else "second"
                if i in selected
                else "pending"
            )
            db.execute(
                "insert into queue values(?,?,?,?,?)",
                (i, r["url_feed"], r["origem"], r["titulo_informado"], batch),
            )
        if (
            db.execute(
                "select count(*) from queue where batch in ('pilot','retry')"
            ).fetchone()[0]
            != 1000
        ):
            raise ValueError("missing pilot")
        db.execute("insert into inputs values(?)", (digest,))


async def fetch(session, url, locks, parser=parse):
    chain = []
    out = {"chain": chain}
    try:
        for _ in range(6):
            u = URL(url)
            if (
                u.scheme not in ("http", "https")
                or u.user is not None
                or u.port not in (80, 443)
                or not u.host
            ):
                raise ValueError("unsafe URL")
            chain.append(str(u))
            async with locks[u.host], session.get(u, allow_redirects=False) as r:
                if r.status in (301, 302, 303, 307, 308):
                    url = urljoin(str(u), r.headers["Location"])
                    continue
                if r.status != 200:
                    return dict(
                        out,
                        error=str(r.status),
                        retry_after=r.headers.get("Retry-After"),
                    )
                buf = bytearray()
                async for chunk in r.content.iter_chunked(65536):
                    buf.extend(chunk)
                    if len(buf) > 2500000:
                        raise ValueError("oversize")
                out.update(
                    etag=r.headers.get("ETag"), sha=hashlib.sha256(buf).hexdigest()
                )
                out.update(await asyncio.to_thread(parser, bytes(buf)))
                if not out["items"]:
                    out["error"] = "empty"
                return out
        raise ValueError("redirect-limit")
    except Exception as e:
        return dict(out, error=str(e) if type(e) == ValueError else type(e).__name__)


def eligible(result, count, started, now):
    from email.utils import parsedate_to_datetime

    if count >= 3 or result.get("error") not in (
        "TimeoutError",
        "ClientConnectorDNSError",
        "ClientConnectorError",
        "ServerDisconnectedError",
        "429",
        "408",
        "500",
        "502",
        "503",
        "504",
    ):
        return False
    due = started + (21600 if count == 1 else 172800)
    after = result.get("retry_after")
    if after:
        try:
            due = max(
                due,
                started + int(after)
                if after.isdigit()
                else parsedate_to_datetime(after).timestamp(),
            )
        except (ValueError, TypeError, OverflowError):
            return False
    return now >= due


def wave(index):
    return f"wave{1 + (index + 5000) // 10000}"


async def run(db, full=False, workers=16):
    if full:
        with db:
            remaining = db.execute(
                "select id from queue where batch='pending' order by id"
            ).fetchall()
            if len(remaining) not in (0, 70569):
                raise ValueError("unexpected remainder")
            db.executemany(
                "update queue set batch=? where id=?",
                ((wave(n), r[0]) for n, r in enumerate(remaining)),
            )

    locks = defaultdict(asyncio.Lock)
    pending = []
    for i, url in db.execute(
        "select id,url from queue where batch in ('retry','second') or (? and batch like 'wave%') order by batch,id",
        (full,),
    ):
        past = db.execute(
            "select started,result from attempts where id=? order by started desc", (i,)
        ).fetchall()
        if not past or eligible(
            json.loads(past[0][1]), len(past), past[0][0], time.time()
        ):
            pending.append((i, url))
    jobs = iter(pending)
    connector = aiohttp.TCPConnector(
        socket_factory=checked_socket,
        ssl=ssl.create_default_context(cafile=certifi.where()),
    )
    async with aiohttp.ClientSession(
        connector=connector,
        cookie_jar=aiohttp.DummyCookieJar(),
        timeout=aiohttp.ClientTimeout(total=13, connect=6),
        headers={
            "User-Agent": "FeedMine/1.0 RSS catalog review (+https://github.com/wawasoft/feedmine)"
        },
    ) as session:

        async def worker():
            for i, url in jobs:
                start = time.time()
                try:
                    result = await fetch(session, request_url(url), locks)
                except ValueError:
                    result = {"error": "invalid-url", "chain": []}
                with db:
                    db.execute(
                        "insert into attempts values(?,?,?)",
                        (i, start, json.dumps(result, ensure_ascii=False)),
                    )

        await asyncio.gather(*(worker() for _ in range(workers)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--inputs", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--workers", type=int, choices=range(1, 65), default=16)
    args = parser.parse_args()
    args.directory.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(args.directory / "queue.sqlite")
    inventory(db, args.inputs)
    db.execute("pragma journal_mode=WAL")
    db.execute("pragma synchronous=NORMAL")
    asyncio.run(run(db, args.full, args.workers))

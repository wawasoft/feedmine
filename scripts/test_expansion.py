import pytest

from scripts.expansion.collect import parse, public, sample


def test_inventory_sample():
    groups = {"a": list("abc"), "b": list("de")}
    chosen = sample(groups, 3)
    assert chosen == sample(groups, 3)
    assert len(set(chosen) & set("abc")) == 2
    assert len(set(chosen)) == 3


def test_fetch():
    for ip in ("127.0.0.1", "169.254.169.254", "::1", "::ffff:10.0.0.1"):
        with pytest.raises(ValueError):
            public(ip)
    with pytest.raises(ValueError):
        parse(b"<html/>")
    assert not parse(b"<rss><channel/></rss>")["items"]
    assert parse(b"<feed><entry><title>X</title></entry></feed>")["items"][0][0] == "X"
    assert (
        parse(
            b'<rss><channel><item><enclosure type="audio/mp3"/></item></channel></rss>'
        )["audio"]
        == 1
    )


def test_resume():
    from scripts.expansion.collect import eligible

    assert not eligible({}, 1, 0, 10**6)
    assert not eligible({"error": "403"}, 1, 0, 10**6)
    assert not eligible({"error": "429", "retry_after": "30000"}, 1, 0, 24000)
    assert eligible({"error": "503"}, 1, 0, 21601)
    assert not eligible({"error": "503"}, 3, 0, 10**6)


def test_classify():
    from scripts.catalog_identity import compute_source_id as sid
    from scripts.expansion.review import flags, infer

    assert infer([]) == "und"
    assert (
        infer(
            [
                "A programação da semana traz notícias sobre as cidades brasileiras e a economia do país."
            ]
            * 6
        )
        == "pt"
    )
    assert "redirect" in flags(
        ["https://grizzliesbrasil.home.blog/feed", "https://home.blog/feed"], set()
    )
    assert "history" in flags(
        ["https://example.org/a", "https://example.org/b"],
        {sid("https://example.org/b")},
    )


def test_waves():
    from collections import Counter

    from scripts.expansion.collect import wave

    assert list(Counter(wave(i) for i in range(70569)).values()) == [5000] + [
        10000
    ] * 6 + [5569]


def test_topic_overrides():
    from scripts.expansion.review import overrides

    rows = overrides()
    assert len(rows) == 116
    assert sum(v == "commercial-review" for v in rows.values()) == 3


def test_local_topics():
    from scripts.expansion.topics import Topics

    topics = Topics(
        [
            ("Music", "guitar music albums", "guitar,music,albums"),
            ("Software", "linux python development", "linux,python,development"),
        ]
        * 5
    )
    result = topics.predict(["python development linux"] * 2)
    assert result[0][0] == "Software"
    assert "linux" in result[0][2]


def test_screen():
    from scripts.expansion.screen import screen

    a = {
        "chain": ["https://example.org/rss"],
        "title": "News",
        "description": "",
        "language": "en",
        "audio": 0,
        "items": [["Hello world!", "https://example.org", "", ""]],
    }
    assert "policy" in screen(a, 0, set(), ("Music", 0.1, []))["state"]
    assert screen({"error": "403"}, 0, set(), None)["state"] == "fetch:403"


def test_evidence():
    from scripts.expansion.evidence import repeated

    assert not repeated(["Visit my .space blog about software architecture"] * 6)
    assert not repeated(["Python Linux Django", "A walk", "The day", "Miscellany"])
    assert (
        repeated(
            [
                "Python on Linux",
                "Django with Python",
                "Linux tools",
                "Python releases",
                "Django for Linux",
            ]
        )[0]
        == "Software & Computing"
    )


def test_gate():
    from scripts.expansion.propose import gate

    row = {"state": "topic", "subcategory": "Music", "media": "text"}
    assert gate(row, {"subcategory": "Music"}) == "review"
    assert gate(row, {"subcategory": "Software & Computing"}) == "disagree"
    assert gate(dict(row, state="redirect+topic"), {"subcategory": "Music"}) == "hold"
    assert gate(dict(row, state="fetch:403"), None) == "fetch"


def test_manual_hold():
    from scripts.expansion.propose import MANUAL_HOLDS, gate

    assert len(MANUAL_HOLDS) == 41
    assert (
        gate(
            {
                "input_id": next(iter(MANUAL_HOLDS)),
                "state": "candidate",
                "media": "text",
                "subcategory": "Music",
            },
            {"subcategory": "Music"},
        )
        == "hold"
    )

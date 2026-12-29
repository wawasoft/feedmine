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

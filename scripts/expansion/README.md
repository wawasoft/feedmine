# Local discovery cohorts

From the app root with Python 3.12 in an isolated environment:

    pip install -r scripts/expansion/requirements.txt
    python -m pytest -q scripts/test_expansion.py
    python -m scripts.expansion.collect build/expansion/run1 --inputs ~/Downloads

Inputs are FeedMine-Expansao.zip and FeedMine-Curadoria.zip. This command
contacts public feeds. Keep the SQLite file under ignored build/ as it
contains article excerpts. Run one writer per directory. Reuse the directory
to resume or retry transient errors after 6 h and then 48 h. Retry-After
can extend these intervals. New input bytes require a new directory.

The queue excludes the entire 1,000-row pilot from proportional sampling.
It separately rechecks the pilot quarantine. Largest remainders allocate
2,000 seats by origin. SHA-256 of fm1: plus source ID orders each stratum.
Sampling operates on original identities. Redirects require subsequent review.
No production OPML, remote inference, signing or publishing in this step.

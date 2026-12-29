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

## Reconcile and screen

    python -m scripts.expansion.review build/expansion/run1 /path/to/original-survey ../feed-repository-review --check-media
    python -m scripts.expansion.collect build/expansion/run1 --full --workers 56
    python -m scripts.expansion.screen build/expansion/run1 ../feed-repository-review --wait

The first command requires the original audit/source-aliases.csv and the
pilot_merged_parts Parquet directory. It rechecks four audio claims if not
cached. Pilot topic overrides are keyed by the final ID. Output is isolated
in corrected/Feeds. Use a fresh run for changed source material.

The second command opts into eight waves ordered by canonical ID after
sampling, with one concurrent request per host. The third can run alongside
the collector. It processes complete cohorts, learns TF-IDF centroids from
the reviewed catalog and writes local Parquets and reduced CSV ledgers.
Use --refresh to rebuild after a new collection pass or classifier change.
The margin is a cosine similarity difference, not a probability. Tags are
provisional words present both in the sample and in catalog tags. All
screening results require editorial review before production. In particular
the cross-wave overlap check is a warning, not proof of duplication.

## Independent topic evidence and proposed additions

When all waves are complete run:

    python -m scripts.expansion.evidence build/expansion/run1 --refresh
    python -m scripts.expansion.propose build/expansion/run1 ../feed-repository-review build/expansion/run1/proposal
    python -m scripts.build_catalog --feeds-root build/expansion/run1/proposal/preview --output build/expansion/run1/preview.sqlite --manifest-output build/expansion/run1/preview.json

Use a new output folder for every proposal. Proposals require at least
three topic terms across multiple distinct items and agreement with the
catalog classifier. Conflicts, duplicate warnings, unavailable feeds,
unknown languages and non-English material remain queued. Descriptions
are deliberately short drafts generated from the observed tags. No
claims about ownership, original reporting or country are inferred.

Report decisions describe the first screening pass. The sample includes
held sources; count all decisions, not just previews. Never deploy this
directory as a replacement for the production tree.

"""Local topic suggestions from the reviewed catalog. No remote inference."""

from collections import Counter

import numpy as np
from defusedxml import ElementTree as ET
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize


def training(root):
    for path in sorted((root / "Feeds").rglob("*.opml")):
        for x in ET.parse(path).iter("outline"):
            sub = x.get("feedmineSubcategory")
            tags = x.get("category", "")
            if sub and sub != "General" and tags:
                yield (
                    sub,
                    " ".join(
                        x.get(k, "") for k in ("title", "description", "category")
                    ),
                    tags,
                )


class Topics:
    def __init__(self, examples):
        labels, docs, tags = zip(*examples)
        self.vector = TfidfVectorizer(
            stop_words="english",
            sublinear_tf=True,
            min_df=3,
            max_df=0.5,
            max_features=50000,
            dtype=np.float32,
        )
        matrix = self.vector.fit_transform(docs)
        self.names = np.array(self.vector.get_feature_names_out())
        self.labels, groups = np.unique(labels, return_inverse=True)
        incidence = csr_matrix(
            (np.ones(len(groups), dtype=np.float32), (groups, np.arange(len(groups))))
        )
        self.centers = normalize(incidence @ matrix)
        counts = Counter(t.strip().lower() for line in tags for t in line.split(","))
        self.tags = {
            t
            for t, n in counts.items()
            if n >= 3 and len(t) > 2 and t.isascii() and t.isalpha()
        }
        self.tags -= set(
            "podcast podcasts youtube video videos news blog blogs website channel online episode episodes radio interviews interview show media".split()
        )

    def predict(self, docs):
        data = self.vector.transform(docs)
        scores = (data @ self.centers.T).toarray()
        for_out = []
        for i, row in enumerate(scores):
            best, other = row.argsort()[-2:][::-1]
            terms = data.getrow(i)
            order = terms.indices[terms.data.argsort()[::-1]]
            tags = [str(self.names[k]) for k in order if self.names[k] in self.tags][:5]
            for_out.append(
                (str(self.labels[best]), round(float(row[best] - row[other]), 4), tags)
            )
        return for_out

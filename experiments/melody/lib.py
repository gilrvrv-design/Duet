import pickle, sys, os, warnings

warnings.filterwarnings("ignore")
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import (
    RandomForestClassifier,
    ExtraTreesClassifier,
    HistGradientBoostingClassifier,
)
from sklearn.svm import SVC
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline

S = os.path.dirname(os.path.abspath(__file__))


def rel(M):  # beside each number, where it stands among the song's instruments
    M = np.asarray(M, float)
    mu = np.nanmean(M, 0)
    sd = np.nanstd(M, 0) + 1e-6
    r = np.array(
        [[np.nanmean(M[:, j] <= M[i, j]) for j in range(M.shape[1])] for i in range(len(M))]
    )
    return np.hstack([M, (M - mu) / sd, r])


def glob_x(d):
    cs = d["cs"]
    act = d["plays"].mean(0)
    tot = d["plays"].any(1).sum()
    solo = np.array(
        [(d["plays"][:, k] & (d["plays"].sum(1) <= 2)).sum() / max(tot, 1) for k in range(len(cs))]
    )
    P = d["plays"].astype(int)
    runs = np.array([np.abs(np.diff(P[:, k])).sum() / len(P) for k in range(len(cs))])
    fam = np.array([[d["E"][c]["fam"] == f for f in range(16)] for c in cs], float)
    A = rel(
        [
            d["G"][c]
            + [
                act[k],
                solo[k],
                runs[k],
                d["E"][c]["dbl"],
                d["E"][c]["bend"],
                d["E"][c]["nnotes"],
                d["E"][c]["vol"],
                d["E"][c]["first"],
            ]
            for k, c in enumerate(cs)
        ]
    )
    return np.hstack([A, fam])


def bar_x(d, N):
    out = []
    for r in d["W"][N]:
        k = [i for i, x in enumerate(r) if x is not None]
        out.append((k, rel([r[i] for i in k]) if k else None))
    return out


def acc(d, pick):
    """(right, bars): over the bars the melody plays in; its exact double counts as it."""
    m = d["cs"].index(d["lab"])
    on = d["plays"][:, m]
    ok = [pick[i] == m or d["same"][i, m, pick[i]] >= 0.9 for i in range(len(on)) if on[i]]
    return sum(ok), len(ok)


MODELS = {
    "logistic": lambda s: make_pipeline(
        StandardScaler(), LogisticRegression(C=0.02, class_weight="balanced", max_iter=2000)
    ),
    "svm": lambda s: make_pipeline(
        StandardScaler(),
        SVC(C=1, gamma="auto", probability=True, class_weight="balanced", random_state=s),
    ),
    "forest": lambda s: RandomForestClassifier(
        500,
        min_samples_leaf=2,
        max_features="sqrt",
        class_weight="balanced",
        random_state=s,
        n_jobs=1,
    ),
    "extra": lambda s: ExtraTreesClassifier(
        500, min_samples_leaf=2, class_weight="balanced", random_state=s, n_jobs=1
    ),
    "boost": lambda s: HistGradientBoostingClassifier(
        max_iter=150,
        learning_rate=0.06,
        max_leaf_nodes=8,
        min_samples_leaf=10,
        l2_regularization=1,
        class_weight="balanced",
        random_state=s,
    ),
}


def folds(n, k, s):
    return np.random.default_rng(s).permutation(n) % k

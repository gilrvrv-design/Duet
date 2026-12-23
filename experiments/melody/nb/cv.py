from core import *
from sklearn.ensemble import HistGradientBoostingClassifier as HG, ExtraTreesClassifier as ET
from multiprocessing import Pool
from ours import own

R = pickle.load(open("data.pkl", "rb"))
Z = pickle.load(open("synth.pkl", "rb"))
R = R + Z
n = 1 + max(r[0] for r in R)
F = np.random.default_rng(0).permutation(n) % 3


def rows(ks, rng, cap=230):
    A = []
    Y = []
    W = []
    for i, nm, N, y, b, x in R:
        if i in ks:
            j = rng.permutation(len(y))[:cap]
            A.append(x[j])
            Y.append(y[j])
            W.append(np.full(len(j), 1.0))
    return np.vstack(A), np.concatenate(Y), np.concatenate(W)


def fit(ks, seed=0, which="hg"):
    x, y, w = rows(ks, np.random.default_rng(seed))
    m = (
        HG(
            max_iter=260,
            learning_rate=0.06,
            max_leaf_nodes=24,
            min_samples_leaf=60,
            l2_regularization=5,
            max_features=0.3,
            random_state=seed,
        )
        if which == "hg"
        else ET(250, min_samples_leaf=6, max_features=0.25, n_jobs=1, random_state=seed)
    )
    return m.fit(np.nan_to_num(x, nan=-99), y)


def go(k):
    if k == "own":
        m = fit(set(range(n)))
        pickle.dump(m, open("own.pkl", "wb"))
        return [
            ("own", nm, N, y, b, m.predict_proba(np.nan_to_num(feats(N, b), nan=-99))[:, 1])
            for nm, N, y, b in own()
        ]
    m = fit({i for i in range(n) if F[i] != k})
    return [
        (i, nm, N, y, b, m.predict_proba(np.nan_to_num(x, nan=-99))[:, 1])
        for i, nm, N, y, b, x in R
        if F[i] == k
    ]


def show(P, **kw):
    t = collections.defaultdict(lambda: np.zeros(3))
    o = []
    for i, nm, N, y, b, p in P:
        r = f1(N, y, path(N, p, **kw))
        if i == "own":
            o.append((nm, r))
            t["OURS"] += r
        else:
            t[nm] += r
    f = lambda r: 2 * r[0] / (r[1] + r[2])
    print(
        kw,
        " ".join(f"{k} {f(v):.1%}" for k, v in t.items()),
        "| our mean",
        f"{np.mean([f(r) for _, r in o]):.1%}" if o else "",
        flush=True,
    )
    return o


if __name__ == "__main__":
    with Pool(4) as p:
        P = [x for o in p.imap_unordered(go, ["own", 0, 1, 2], chunksize=1) for x in o]
    pickle.dump(P, open("pred.pkl", "wb"))
    o = [show(P, bias=b, switch=1.0, leap=l) for l in (0.03, 0.1) for b in (0, 1, 2)][2]
    for nm, r in o:
        print(f"  {nm:24} found {int(r[0])}/{int(r[1])} wrong {int(r[2] - r[0])}")

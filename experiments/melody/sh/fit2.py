from base import *
from truth import ours
from sklearn.ensemble import HistGradientBoostingClassifier as HG
import time

CAPS = dict(pop=250, cmu=200, folk=120, rag=400, cla=350)


def cap(nm):
    return CAPS[nm.split(":")[0]]


def tr1(D, seed):
    r = np.random.default_rng(seed)
    A = []
    Y = []
    for d in D:
        j = r.permutation(len(d[3]))[: cap(d[1])]
        A.append(d[5][j])
        Y.append(d[3][j])
    return HG(
        max_iter=320,
        learning_rate=0.07,
        max_leaf_nodes=31,
        min_samples_leaf=60,
        l2_regularization=5,
        max_features=0.25,
        random_state=seed,
        early_stopping=False,
    ).fit(np.nan_to_num(np.vstack(A), nan=-99), np.concatenate(Y))


def ctx2(N, b, p):
    M = N.copy()
    M[:, 4] = 0
    return np.hstack([ctx(N, b, p), ctx(M, b, p)])  # the second: who plays it left out


def cx(a):
    N, b, p = a
    return ctx2(N, b, p)


def tr2(D, C, seed=0):
    r = np.random.default_rng(seed)
    A = []
    Y = []
    for d, c in zip(D, C):
        j = r.permutation(len(d[3]))[: cap(d[1])]
        A.append(c[j])
        Y.append(d[3][j])
    return HG(
        max_iter=250,
        learning_rate=0.06,
        max_leaf_nodes=24,
        min_samples_leaf=80,
        l2_regularization=5,
        max_features=0.4,
        random_state=seed,
        early_stopping=False,
    ).fit(np.vstack(A), np.concatenate(Y))


P1 = lambda m, x: m.predict_proba(np.nan_to_num(x, nan=-99))[:, 1]


def sc(a):
    N, y, p, cf = a
    return f1(N, y, path(N, p, *cf))


def table(V, P, tag):
    CF = [(b, 0.05, 0) for b in (0, 0.5, 1)]
    with Pool(4) as q:
        R = q.map(sc, [(d[2], d[3], p, c) for d, p in zip(V, P) for c in CF], chunksize=8)
    R = np.array(R).reshape(len(V), len(CF), 3)
    for j, c in enumerate(CF):
        g = collections.defaultdict(list)
        [g[d[1].split("/")[0]].append(R[i, j]) for i, d in enumerate(V)]
        print(
            tag,
            c,
            " ".join(
                f"{k} {score(sum(v)):.1%}"
                if k != "ours"
                else f"ours(mean) {np.mean([score(x) for x in v]):.1%}"
                for k, v in g.items()
            ),
            flush=True,
        )
    return R


if __name__ == "__main__":
    R = pickle.load(open("d.pkl", "rb")) + pickle.load(open("d2.pkl", "rb"))
    R = [d for d in R if d[1] not in ("dev:plain", "dev:bar", "dev:phraseC")]
    V = [d for d in R if d[1][:3] == "dev"]
    T = [d for d in R if d[1][:3] != "dev"]
    oo = [o for o in ours() if o[0] != "night-walk"]
    with Pool(4) as q:
        O = q.starmap(feats2, [(o[1], o[3]) for o in oo])
    V = V + [(9999, "ours/" + o[0], o[1], o[2], o[3], x) for o, x in zip(oo, O)]
    ids = sorted({d[0] for d in T})
    fo = dict(zip(ids, np.random.default_rng(1).permutation(len(ids)) % 2))
    t = time.time()
    oof = [None] * len(T)
    for k in (0, 1):
        m = tr1([d for d in T if fo[d[0]] != k], k)
        for i, d in enumerate(T):
            if fo[d[0]] == k:
                oof[i] = P1(m, d[5])
    print("two halves", round(time.time() - t))
    m1 = tr1(T, 2)
    pv = [P1(m1, d[5]) for d in V]
    table(V, pv, "first")
    with Pool(4) as q:
        C = q.map(cx, [(d[2], d[4], p) for d, p in zip(T + V, oof + pv)], chunksize=4)
    m2 = tr2(T, C[: len(T)])
    p2 = [m2.predict_proba(c)[:, 1] for c in C[len(T) :]]
    table(V, p2, "second")
    pickle.dump((m1, m2), open("m_new.pkl", "wb"))
    pickle.dump((V, pv, p2), open("v_new.pkl", "wb"))
    print(round(time.time() - t), "s")

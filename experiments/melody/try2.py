from lib2 import *
from multiprocessing import Pool

A = pickle.load(open("train.pkl", "rb"))
B = pickle.load(open("moved.pkl", "rb"))
assert [d["file"] for d in A] == [d["file"] for d in B]
n = len(A)
F = folds(n, 5, 0)
PA = PB = None


def prep(d):
    return bars_x(d), glob_x(d)


def rowsof(d, X, step):
    x = []
    y = []
    w = who(d)
    for i in range(0, len(X), step):
        ks, r = X[i]
        if r is None or w[i] not in d["cs"]:
            continue
        m = d["cs"].index(w[i])
        if not d["plays"][i, m]:
            continue
        x.append(r)
        y += [k == m for k in ks]
    return np.vstack(x), np.array(y)


def go(k):
    tr = [i for i in range(n) if F[i] != k]
    te = [i for i in range(n) if F[i] == k]
    g = MODELS["forest"](0).fit(
        np.vstack([PA[i][1] for i in tr]),
        np.concatenate([[c == A[i]["lab"] for c in A[i]["cs"]] for i in tr]),
    )
    R = [rowsof(D[i], P[i][0], 3) for D, P in ((A, PA), (B, PB)) for i in tr]
    b = RandomForestClassifier(
        300, min_samples_leaf=5, max_features="sqrt", class_weight="balanced", random_state=0
    ).fit(np.vstack([r[0] for r in R]), np.concatenate([r[1] for r in R]))
    out = {}
    for t, D, P in (("A", A, PA), ("B", B, PB)):
        for i in te:
            M = np.zeros(D[i]["plays"].shape)
            J = [(j, k) for j, (ks, r) in enumerate(P[i][0]) if r is not None for k in ks]
            q = b.predict_proba(np.vstack([r for ks, r in P[i][0] if r is not None]))[:, 1]
            M[tuple(np.array(J).T)] = q
            out[t, i] = (M, g.predict_proba(P[i][1])[:, 1])
    return out


if __name__ == "__main__":
    with Pool(4) as p:
        Q = p.map(prep, A + B, chunksize=2)
    PA, PB = Q[:n], Q[n:]
    O = {}
    pickle.dump((PA, PB), open("prep.pkl", "wb"))
    with Pool(4) as p:
        [O.update(o) for o in p.imap(go, range(5))]
    pickle.dump(O, open("try2.pkl", "wb"))

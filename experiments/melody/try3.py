from lib2 import *
from multiprocessing import Pool
from try2 import rowsof

A = pickle.load(open("train.pkl", "rb"))
B = pickle.load(open("moved.pkl", "rb"))
PA, PB = pickle.load(open("prep.pkl", "rb"))
n = len(A)
F = folds(n, 5, 0)
BM = {
    "forest": lambda: RandomForestClassifier(
        300, min_samples_leaf=5, class_weight="balanced", random_state=0
    ),
    "extra": lambda: ExtraTreesClassifier(
        300, min_samples_leaf=5, class_weight="balanced", random_state=0
    ),
    "boost": lambda: HistGradientBoostingClassifier(
        max_iter=200,
        learning_rate=0.05,
        max_leaf_nodes=8,
        min_samples_leaf=40,
        l2_regularization=5,
        max_features=0.2,
        class_weight="balanced",
        random_state=0,
    ),
    "logistic": lambda: make_pipeline(
        StandardScaler(), LogisticRegression(C=0.002, class_weight="balanced", max_iter=500)
    ),
}


def allrows(idx, step=3):
    R = [rowsof(D[i], P[i][0], step) for D, P in ((A, PA), (B, PB)) for i in idx]
    return np.vstack([r[0] for r in R]), np.concatenate([r[1] for r in R])


def apply(m, d, X):
    M = np.zeros(d["plays"].shape)
    J = [(j, k) for j, (ks, r) in enumerate(X) if r is not None for k in ks]
    M[tuple(np.array(J).T)] = m.predict_proba(np.vstack([r for ks, r in X if r is not None]))[:, 1]
    return M


def go(a):
    nm, k = a
    m = BM[nm]().fit(*allrows([i for i in range(n) if F[i] != k]))
    return nm, {
        (t, i): apply(m, D[i], P[i][0])
        for t, D, P in (("A", A, PA), ("B", B, PB))
        for i in range(n)
        if F[i] == k
    }


if __name__ == "__main__":
    O = {k: {} for k in BM}
    with Pool(4) as p:
        for nm, o in p.imap_unordered(go, [(a, k) for a in BM for k in range(5)]):
            O[nm].update(o)
    pickle.dump(O, open("try3.pkl", "wb"))

    def line(t, names, s):
        v = []
        for k, D in (("A", A), ("B", B)):
            r = np.sum(
                [
                    acc2(d, smooth(sum(O[a][k, i] for a in names), s).argmax(1))
                    for i, d in enumerate(D)
                ],
                0,
            )
            v.append(r[0] / r[1])
        print(f"{t:26} smooth {s}: {v[0]:.1%} {v[1]:.1%}  mean {np.mean(v):.1%}")

    for s in (1, 1.5):
        for a in BM:
            line(a, [a], s)
        line("all four", list(BM), s)
        line("forest+extra+boost", ["forest", "extra", "boost"], s)

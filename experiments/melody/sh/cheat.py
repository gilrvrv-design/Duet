from base import *
from fit import ctx2, P1

m1, m2 = pickle.load(open("m.pkl", "rb"))


def clean(N, vel, time, dur):
    N = N.copy()
    r = np.random.default_rng(int(N[:, 2].sum()))
    if vel:
        N[:, 3] = 80
    if time:
        e = N[:, 0] + N[:, 1]
        N[:, 0] = np.round(N[:, 0] * 4) / 4
        N[:, 1] = np.maximum(np.round((e - N[:, 0]) * 4) / 4, 0.25)
    if dur:  # every note held until its player's next one (at most a bar)
        for k in (0, 1):
            j = np.where(N[:, 4] == k)[0]
            u = np.unique(N[j, 0])
            x = np.searchsorted(u, N[j, 0] + 1e-6)
            N[j, 1] = np.minimum(np.append(u, 1e9)[x] - N[j, 0], 4)
    return N


def one(a):
    N, y, cf = a
    M, z = order(clean(N, *cf), y)
    p = P1(m1, feats2(M, 4.0))
    p = m2.predict_proba(ctx2(M, 4.0, p))[:, 1]
    return f1(M, z, path(M, p, 0.5, 0.05, 0))


if __name__ == "__main__":
    st = []
    for q in DEV:
        T = read(q)
        A, B = T["MELODY"], T["PIANO"]
        g = lambda X: np.mean(np.abs(X[:, 0] * 4 - np.round(X[:, 0] * 4)) < 0.02)
        st.append((A[:, 3].mean(), A[:, 3].std(), B[:, 3].mean(), B[:, 3].std(), g(A), g(B)))
    print(
        "tune loudness mean/spread, piano mean/spread, tune on the grid, piano on the grid",
        np.mean(st, 0).round(2),
    )
    V = [d for d in pickle.load(open("v.pkl", "rb"))[0] if d[1] == "dev:bar"]
    C = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (1, 1, 1)]
    with Pool(4) as p:
        R = np.array(p.map(one, [(d[2], d[3], c) for c in C for d in V], chunksize=4)).reshape(
            len(C), len(V), 3
        )
    for c, r in zip(C, R):
        print(
            "same loudness %d, exact grid %d, same lengths %d" % c,
            f"{score(r.sum(0)):.1%}  under 90%: {sum(score(x) < 0.9 for x in r)}",
        )

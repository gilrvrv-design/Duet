from core import *
from sklearn.ensemble import HistGradientBoostingClassifier as HG
from multiprocessing import Pool


def ctx(N, bar, p):
    """What the first pass thought about each note's line, nearby and in the whole song."""
    g = np.log(np.clip(p, 0.002, 0.998) / (1 - np.clip(p, 0.002, 0.998)))
    s, d, q, v, c = N.T
    e = s + d
    n = len(N)
    c = c.astype(int)
    vo = np.zeros(n, int)
    off = 0
    for k in np.unique(c):
        m = c == k
        x = voices(N[m])
        vo[m] = x + off
        off += x.max() + 1
    ot = np.round(s * 12).astype(int)
    top = np.zeros(n, bool)
    T = {}
    for i in range(n):
        k = (ot[i], c[i])
        if k not in T or g[T[k]] < g[i]:
            T[k] = i
    top[list(T.values())] = 1  # each part's likeliest note at each onset
    sm = lambda mask, W: np.array(
        [
            (
                lambda k: (
                    (g[k] * w(k, i, W)).sum() / max(w(k, i, W).sum(), 1e-9) if len(k) else np.nan
                )
            )(np.where(mask(i))[0])
            for i in range(n)
        ]
    )
    out = [g]
    parts = np.unique(c)
    dt = s[:, None] - s[None, :]
    for W in (0.7 * bar, 2 * bar, 6 * bar, 1e4):
        K = np.exp(-0.5 * (dt / W) ** 2) * np.clip(d, 0.1, 2)[None]
        P = np.full((n, 16), np.nan)
        tk = K * top[None]
        for k in parts:
            m = c == k
            z = tk[:, m].sum(1)
            P[:, k] = np.where(z > 1e-4, (tk[:, m] @ g[m]) / np.maximum(z, 1e-9), np.nan)
        me = P[np.arange(n), c]
        O = P.copy()
        O[np.arange(n), c] = np.nan
        ob = np.nanmax(np.where(np.isnan(O), -20, O), 1)
        ob[ob < -19] = np.nan
        same = vo[:, None] == vo[None]
        z = (K * same).sum(1)
        va = ((K * same) @ g) / np.maximum(z, 1e-9)
        out += [me, ob, me - ob, va, g - va]
    # the rivals sounding with it, and the same place 4, 8, 16 bars away
    ov = (s[None] < e[:, None] - 0.05) & (e[None] > s[:, None] + 0.05)
    np.fill_diagonal(ov, False)
    out += [
        np.where(ov, g[None], -20).max(1),
        np.where(ov & (c[:, None] != c[None]), g[None], -20).max(1),
    ]
    D = {}
    for i in range(n):
        D[(ot[i], c[i])] = max(D.get((ot[i], c[i]), -20), g[i])
    B = int(round(bar * 12))
    far = np.array(
        [[D.get((ot[i] + h * B, c[i]), np.nan) for h in (-16, -8, -4, 4, 8, 16)] for i in range(n)]
    )
    out += [np.nanmean(far, 1), *far.T]
    pv = np.full(n, np.nan)
    nx = pv.copy()
    for k in np.unique(vo):
        j = np.where(vo == k)[0]
        pv[j[1:]] = g[j[:-1]]
        nx[j[:-1]] = g[j[1:]]
    out += [pv, nx, d, s % 1, q - q.mean()]
    return np.array(out, np.float32).T


def cx(a):
    i, nm, N, y, b, p = a
    if len(N) > 2500:
        k = slice(0, 2500)
        N, y, p = N[k], y[k], p[k]
    return i, nm, N, y, b, p, ctx(N, b, p)


def fit(D, seed=0, cap=400):
    r = np.random.default_rng(seed)
    A = []
    Y = []
    for d in D:
        j = r.permutation(len(d[3]))[:cap]
        A.append(d[6][j])
        Y.append(d[3][j])
    return HG(
        max_iter=250,
        learning_rate=0.06,
        max_leaf_nodes=16,
        min_samples_leaf=80,
        l2_regularization=5,
        max_features=0.5,
        random_state=seed,
    ).fit(np.vstack(A), np.concatenate(Y))


def go(k):
    if k == "own":
        m = fit([d for d in DD if d[0] != "own"])
        pickle.dump(m, open("own2.pkl", "wb"))
        T = [d for d in DD if d[0] == "own"]
    else:
        m = fit([d for d in DD if d[0] != "own" and FO[d[0]] != k])
        T = [d for d in DD if d[0] != "own" and FO[d[0]] == k]
    return [d[:5] + (m.predict_proba(d[6])[:, 1],) for d in T]


CF = [(b, s, l) for b in (0, 1, 2) for s in (0.3, 1.0, 2.0) for l in (0.03, 0.1)]


def score(a):
    x, cf = a
    i, nm, N, y, b, p = x
    return cf, (("OURS:" if i == "own" else "") + nm), f1(N, y, path(N, p, cf[0], cf[2], cf[1]))


def table(P, keep=0.5):
    r = np.random.default_rng(0)
    P = [x for x in P if x[0] == "own" or r.random() < keep]
    T = collections.defaultdict(lambda: collections.defaultdict(lambda: np.zeros(3)))
    with Pool(4) as q:
        for cf, nm, v in q.imap_unordered(score, [(x, c) for x in P for c in CF], chunksize=40):
            T[cf][nm] += v
    f = lambda r: 2 * r[0] / (r[1] + r[2])
    best = None
    for cf in CF:
        t = T[cf]
        pr = [f(t[k]) for k in ("band", "merged", "duet", "hands", "folk")]
        o = {k[5:]: t[k] for k in t if k[:4] == "OURS"}
        m = np.mean(pr)
        print(
            cf,
            " ".join(f"{x:.0%}" for x in pr),
            f"practice {m:.1%} | ours {np.mean([f(v) for v in o.values()]):.1%} worst {min(f(v) for v in o.values()):.0%}",
        )
        if best is None or m > best[0]:
            best = (m, cf, o)
    print("best on practice", best[1])
    for k, r in sorted(best[2].items()):
        print(f"  {k:24} found {int(r[0])}/{int(r[1])} wrong {int(r[2] - r[0])}  {f(r):.0%}")


if __name__ == "__main__":
    P = pickle.load(open("pred.pkl", "rb"))
    n = 1 + max(x[0] for x in P if x[0] != "own")
    FO = np.random.default_rng(0).permutation(n) % 3
    with Pool(4) as q:
        DD = q.map(cx, P, chunksize=4)
    with Pool(4) as q:
        P2 = [x for o in q.imap_unordered(go, ["own", 0, 1, 2], chunksize=1) for x in o]
    pickle.dump(P2, open("pred2.pkl", "wb"))
    table(P2, 0.3)

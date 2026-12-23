from base import *
from fit import ctx2, P1
from data import hand

KS = [(h, c) for c in (0, 1) for h in ("plain", "phrase", "bar", "note")]


def one(a):
    k, q, (how, c) = a
    T = read(q)
    if "MELODY" not in T or "PIANO" not in T:
        return None
    m1, m2 = pickle.load(open("m.pkl", "rb"))
    r = np.random.default_rng(5000 + k)
    N, y = two(T)
    if c:
        N, y = order(clean(N, 1, 1, 1), y)
    if how == "note":
        N, y = hand(r, N, y, 0, 1, 4.0)
    elif how != "plain":
        N = share(N, how, r)
    p = P1(m1, feats2(N, 4.0))
    p = m2.predict_proba(ctx2(N, 4.0, p))[:, 1]
    t = {}
    for i in range(len(N)):
        g = round(N[i, 0] * 12)
        if g not in t or N[t[g], 2] < N[i, 2]:
            t[g] = i
    return (how, c), f1(N, y, path(N, p, 0.5, 0.05, 0)), f1(N, y, list(t.values()))


if __name__ == "__main__":
    n = int(sys.argv[1])
    with Pool(4) as p:
        R = [
            x
            for x in p.imap_unordered(
                one, [(i, q, k) for k in KS for i, q in enumerate(SEALED[:n])], chunksize=4
            )
            if x
        ]
    for k in KS:
        v = np.array([a for h, a, b in R if h == k])
        s = v.sum(0)
        w = np.array([b for h, a, b in R if h == k]).sum(0)
        f = [score(x) for x in v]
        print(
            k[0],
            "hints removed" if k[1] else "as recorded",
            len(v),
            f"new {score(s):.1%} found {s[0] / s[1]:.0%} right {s[0] / s[2]:.0%} | songs>=90% {sum(x >= 0.9 for x in f)} worst {min(f):.0%} | highest {score(w):.1%}",
        )

from clas import *
from fit import ctx2, P1


def one(a):
    i, q, how = a
    r = np.random.default_rng(7000 + i)
    try:
        N, y, b = make(q, how, r)
    except Exception as e:
        return a, repr(e)[:80]
    if y.sum() < 20:
        return a, "short"
    X = feats2(N, b)
    o = []
    for f in ("m_before.pkl", "m_new.pkl"):
        m1, m2 = pickle.load(open(f, "rb"))
        p = P1(m1, X)
        p = m2.predict_proba(ctx2(N, b, p))[:, 1]
        o.append(f1(N, y, path(N, p, 0.5, 0.05, 0)))
    t = {}
    for j in range(len(N)):
        g = round(N[j, 0] * 12)
        if g not in t or N[t[g], 2] < N[j, 2]:
            t[g] = j
    return a, o + [f1(N, y, list(t.values()))]


if __name__ == "__main__":
    J = [(i, q, h) for h in ("one", "shared", "fills") for i, q in enumerate(RSEAL + CSEAL)]
    with Pool(4) as p:
        R = p.map(one, J, chunksize=2)
    print("left out", [(os.path.basename(a[1]), x) for a, x in R if isinstance(x, str)])
    for g, k in (("rags", lambda i: i < 6), ("classical", lambda i: i >= 6)):
        for h in ("one", "shared", "fills"):
            V = np.array([x for a, x in R if not isinstance(x, str) and a[2] == h and k(a[0])])
            f = [score(x[1]) for x in V]
            print(
                f"{g:10}{h:7}{len(V)} pieces: before {score(V.sum(0)[0]):.1%} after {score(V.sum(0)[1]):.1%} highest {score(V.sum(0)[2]):.1%} | >=90% {sum(x >= 0.9 for x in f)} worst {min(f):.0%}"
            )

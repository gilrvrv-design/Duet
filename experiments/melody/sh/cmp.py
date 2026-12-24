from base import *
from fit import ctx2, P1

V, p1, p2 = pickle.load(open("v_new.pkl", "rb"))
O = pickle.load(open("m_before.pkl", "rb"))


def old(d):
    p = P1(O[0], d[5])
    return O[1].predict_proba(ctx2(d[2], d[4], p))[:, 1]


if __name__ == "__main__":
    with Pool(4) as q:
        o = q.map(old, V)
    g = collections.defaultdict(list)
    for d, a, b in zip(V, o, p2):
        r = [f1(d[2], d[3], path(d[2], p, 0.5, 0.05, 0)) for p in (a, b)]
        g[d[1]].append(r)
    for k in sorted(g):
        v = np.array(g[k]).sum(0)
        print(f"{k:28} before {score(v[0]):.0%}  after {score(v[1]):.0%}")
    u = [np.array(v).sum(0) for k, v in g.items() if k[:4] == "ours"]
    print("ours mean", [f"{np.mean([score(x[j]) for x in u]):.1%}" for j in (0, 1)])

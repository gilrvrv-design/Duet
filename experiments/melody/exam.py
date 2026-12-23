from lib2 import *
from multiprocessing import Pool
import feat, try3
from try2 import prep

X = feat.X
T = sorted(f for f in os.listdir(X + "/test") if f.endswith(".mid"))


def labels(f):
    M = []
    for l in open(f"{X}/test/{f[:-4]}_melody.txt", errors="replace"):
        l = l.split()
        if l[:1] == ["Measure"]:
            M.append(set())
        elif l[:1] == ["Chan"]:
            M[-1].add(int(l[1]))
    return M


def fit(nm):
    return try3.BM[nm]().fit(*try3.allrows(range(try3.n)))


def feats(f):
    d = feat.song(f"{X}/test/{f}")
    return d, prep(d)[0]


if __name__ == "__main__":
    with Pool(4) as p:
        D = p.map(feats, T, chunksize=1)
        MS = p.map(fit, ["forest", "extra", "boost"], chunksize=1)
    pickle.dump(MS, open("final.pkl", "wb"))
    out = []
    tot = np.zeros(3)
    for f, (d, x) in zip(T, D):
        P = sum(try3.apply(m, d, x) for m in MS)
        pk = smooth(P, 1).argmax(1)
        one = P.mean(0).argmax()
        r = np.zeros(3)
        L = labels(f)
        for i, m in enumerate(L):
            if m:
                r += [1, i < len(pk) and d["cs"][pk[i]] in m, d["cs"][one] in m]
        tot += r
        out.append((d, x, P, L))
        print(
            f"{f[:22]:22} {int(r[0]):4} bars  new {r[1] / r[0]:.0%}   one instrument {r[2] / r[0]:.0%}"
        )
    print(
        f"EXAM new {tot[1] / tot[0]:.1%}  one instrument {tot[2] / tot[0]:.1%}  bars {int(tot[0])}"
    )
    pickle.dump((T, out), open("exam.pkl", "wb"))

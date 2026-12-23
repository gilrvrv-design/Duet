from base import *
from data import piece, duet, merged, hand, X as CX
from mel import train
from ours import own
import hashlib


def pop(a):
    i, q, mode = a
    T = read(q)
    if "MELODY" not in T or "PIANO" not in T:
        return []
    r = np.random.default_rng(i * 7 + 1)
    out = []
    if mode == "dev":
        L = [
            ("plain", 0, "PIANO"),
            ("bar", 0, "PIANO"),
            ("barC", 0, "PIANO"),
            ("phraseC", 0, "PIANO"),
            ("noteC", 0, "PIANO"),
        ]
    else:
        L = [
            (
                str(r.choice(["bar", "bar", "phrase", "half", "note", "plain"])),
                float(r.choice([0, 64, 128])),
                str(r.choice(["PIANO", "PIANO", "BRIDGE"])),
            )
            for _ in range(2)
        ]
    for how, st, o in L:
        if o not in T:
            o = "PIANO"
        N, y = two(T, st, o)
        if y.sum() < 20 or len(N) < 60:
            continue
        if mode != "dev":
            N = N.copy()
            N[:, 2] += 0
            if r.random() < 0.35:
                k = y
                N[k, 3] = N[~k, 3].mean() if (~k).any() else 80
            if r.random() < 0.3:
                N[~y, 2] += 12 * int(r.choice([1, 1, -1]))
            N, y = order(N, y)
        if mode != "dev" and r.random() < 0.75:
            N, y = order(clean(N, r.random() < 0.7, r.random() < 0.7, r.random() < 0.5), y)
        if how[-1] == "C":
            N, y = order(clean(N, 1, 1, 1), y)
        h = how.rstrip("C")
        if h == "note":
            N, y = hand(r, N, y, 0, 1, 4.0)
        elif h != "plain":
            N = share(N, h, r)
        out.append((i if mode != "dev" else 9000 + i, mode + ":" + how, N, y, 4.0, feats2(N, 4.0)))
    return out


def cmu(a):
    i, f, lab = a
    N, y, bar = piece(f, lab)
    r = np.random.default_rng(i + 50)
    out = []
    for k in range(6):
        v = duet(r, N, y, bar, "hands" if k % 2 else "duet")
        if v:
            out.append((2000 + i, "cmu", v[0], v[1], bar, feats2(v[0], bar)))
    return out


def folk(d):
    i, nm, N, y, b, _ = d
    return [(2000 + i, "folk", N, y, b, feats2(N, b))]


def do(a):
    return globals()[a[0]](a[1])


if __name__ == "__main__":
    h = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()
    H = {h(f"{CX}/test/{f}") for f in os.listdir(CX + "/test") if f.endswith(".mid")}
    J = [(f"{CX}/train/{f}", l) for f, l in train() if os.path.exists(f"{CX}/train/{f}")]
    J = [("cmu", (i, f, l)) for i, (f, l) in enumerate(j for j in J if h(j[0]) not in H)]
    Z = [("folk", d) for d in pickle.load(open(S + "/nb/synth.pkl", "rb"))[:700]]
    A = [("pop", (i, q, "pop")) for i, q in enumerate(PRACT[:240])] + [
        ("pop", (i, q, "dev")) for i, q in enumerate(DEV)
    ]
    with Pool(4) as p:
        R = [x for o in p.imap_unordered(do, A + J + Z, chunksize=4) for x in o]
    print(len(R), sum(len(x[2]) for x in R), collections.Counter(x[1] for x in R), R[0][5].shape)
    pickle.dump(R, open("d.pkl", "wb"))

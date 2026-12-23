from base import *
from fit import ctx2, P1
from data import hand


def one(q):
    try:
        from music21 import converter

        s = converter.parse(q, format="musicxml")
        ps = [p for p in s.parts]
        nm = [(p.partName or "").lower() for p in ps]
        v = [p for p, n in zip(ps, nm) if "piano" not in n]
        pi = [p for p, n in zip(ps, nm) if "piano" in n]
        if len(v) != 1 or not pi:
            return q, "parts " + str(nm)
        ts = s.recurse().getElementsByClass("TimeSignature").first()
        bar = float(ts.barDuration.quarterLength)

        def g(p, c):
            o = []
            for n in p.flatten().stripTies().notes:
                if (
                    n.quarterLength > 0
                    and "Harmony" not in n.classes
                    and "ChordSymbol" not in n.classes
                ):
                    o += [
                        (float(n.offset), float(n.quarterLength), x.midi, 80, c) for x in n.pitches
                    ]
            return o

        A = g(v[0], 0)
        B = [x for p in pi for x in g(p, 1)]
        N = np.array(sorted(set(A + B)), float)
        y = N[:, 4] == 0
        N, y = order(N, y)
        a = np.floor(N[y][0, 0] / bar) * bar
        k = (N[:, 0] >= a) & (N[:, 0] < a + 160)
        N, y = N[k], y[k]
        N[:, 0] -= a
        if y.sum() < 30 or bar > 12:
            return q, "short"
        u = 2 * bar if bar < 2 else bar
        m1, m2 = pickle.load(open("m.pkl", "rb"))
        out = []
        for how in ("plain", "phrase", "bar"):
            M = N
            if how != "plain":
                r = np.random.default_rng(int(q[-6:-4]))
                T = N.copy()
                T[:, 0] *= 4 / u
                M = N.copy()
                M[:, 4] = share(T, how, r)[:, 4]
            p = P1(m1, feats2(M, u))
            p = m2.predict_proba(ctx2(M, u, p))[:, 1]
            pk = np.array(path(M, p, 0.5, 0.05, 0))
            b = (M[:, 0] / u).astype(int)
            sings = set(b[y])
            pin = [i for i in pk if b[i] in sings]
            t = {}
            for i in range(len(M)):
                z = round(M[i, 0] * 12)
                if z not in t or M[t[z], 2] < M[i, 2]:
                    t[z] = i
            out.append(
                (f1(M, y, pk), f1(M, y, pin), f1(M, y, [i for i in t.values() if b[i] in sings]))
            )
        return q, out
    except Exception as e:
        return q, repr(e)[:90]


if __name__ == "__main__":
    with Pool(4) as p:
        R = p.map(one, sorted(glob.glob(S + "/lied/x/*.mxl")), chunksize=1)
    print("left out", [r[1] for r in R if isinstance(r[1], str)])
    V = [r[1] for r in R if not isinstance(r[1], str)]
    for j, h in enumerate(("plain", "phrase", "bar")):
        for k, n in ((0, "all"), (1, "bars the voice sings in"), (2, "highest note, same bars")):
            v = np.array([x[j][k] for x in V])
            s = v.sum(0)
            f = [score(x) for x in v]
            print(
                f"{h:7}{n:26} {len(v)} songs {score(s):.1%} found {s[0] / s[1]:.0%} right {s[0] / s[2]:.0%} | >=90% {sum(x >= 0.9 for x in f)} worst {min(f):.0%}"
            )

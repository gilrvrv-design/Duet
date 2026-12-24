from base import *
from fit import ctx2, P1

sys.path.insert(0, os.environ["DUET_REPO"] + "/src")
from duet.music.track import TrackNote
from duet.songwriter.arrange_midi import melody_line
from exam2 import lab, load, X as CX
import resource


def new(N, b):
    m1, m2 = pickle.load(open("m_new.pkl", "rb"))
    p = P1(m1, feats2(N, b))
    return path(N, m2.predict_proba(ctx2(N, b, p))[:, 1], 0.5, 0.05, 0)


def rule(N):
    return melody_line([TrackNote(round(n[0] * 24) / 24, n[1], int(n[2]), int(n[3])) for n in N])


def merged(q):
    T = read(q)
    if "MELODY" not in T or "PIANO" not in T:
        return None
    N, y = two(T)
    N = clean(N, 1, 0, 0)
    N[:, 4] = 0
    N, y = order(N, y)
    return f1(N, y, new(N, 4.0)), f1(N, y, rule(N))


def band(f):
    ch, bars, trk, tpb, nt = load(f"{CX}/test/{f}")
    bar = np.median([z - a for a, z in bars]) / tpb
    N = np.array([(n[0] / tpb, n[1] / tpb, n[2], n[3], c) for c in ch for n in ch[c]], float)
    N, _ = order(N)
    if len(N) > 4500:
        return f, None
    pk = new(N, bar)
    hi = max(ch, key=lambda c: np.mean([n[2] for n in ch[c]]))
    r = [0, 0, 0]
    for i, m in enumerate(lab(f)):
        if not m or i >= len(bars):
            continue
        a, z = bars[i][0] / tpb, bars[i][1] / tpb
        k = [int(N[j, 4]) for j in pk if a - 0.03 <= N[j, 0] < z - 0.03]
        g = sum(x in m for x in k)
        r[0] += 1
        r[1] += len(k) > 0 and g > len(k) / 2
        r[2] += hi in m
    return f, r, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


if __name__ == "__main__":
    with Pool(3) as p:
        M = [x for x in p.map(merged, DEV, chunksize=2) if x]
        B = p.map(
            band, sorted(f for f in os.listdir(CX + "/test") if f.endswith(".mid")), chunksize=1
        )
    M = np.array(M).sum(0)
    print("one track: new", M[0], round(score(M[0]), 3), "rule", M[1], round(score(M[1]), 3))
    R = np.array([b[1] for b in B if b[1]]).sum(0)
    print(
        "bands: new",
        R[1] / R[0],
        "highest track",
        R[2] / R[0],
        "skipped",
        [b[0] for b in B if not b[1]],
        "MB",
        max(b[2] for b in B if b[1]),
    )

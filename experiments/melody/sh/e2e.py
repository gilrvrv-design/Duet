from clas import *

sys.path.insert(0, os.environ["DUET_REPO"] + "/src")
from duet.orchestrator.melody import tune_notes
from duet.music.track import TrackNote
from duet.orchestrator.for_piano import _joined
from truth import ours
import time, resource


def run(N, y, ts):
    cs = np.unique(N[:, 4])
    pl = [N[N[:, 4] == c] for c in cs]
    P = [[(a[0], a[1], int(a[2]), int(a[3])) for a in q] for q in pl]
    f = tune_notes(P, ts)
    G = np.array([pl[i][j] for i, j in f])
    K = lambda M: {(round(a[0] * 8), int(a[2]) % 12) for a in M}
    A, B = K(N[y]), K(G)
    L = [(i, TrackNote(*P[i][j])) for i, j in f]
    J = _joined(L)
    T = {(round(a[0] * 8)): int(a[2]) for a in N[y]}
    ok = [
        (o.pitch, j.pitch)
        for (_, o), j in zip(L, J)
        if round(o.start * 8) in T and T[round(o.start * 8)] % 12 == o.pitch % 12
    ]
    t = [
        T[round(o.start * 8)]
        for (_, o), j in zip(L, J)
        if round(o.start * 8) in T and T[round(o.start * 8)] % 12 == o.pitch % 12
    ]
    iv = lambda x: sum(x[k + 1] - x[k] == t[k + 1] - t[k] for k in range(len(t) - 1))
    return np.array(
        [
            len(A & B),
            len(A),
            len(B),
            iv([o for o, _ in ok]),
            iv([j for _, j in ok]),
            max(len(t) - 1, 0),
        ]
    )


def job(a):
    k, i, q = a
    if k == "pop":
        T = read(q)
        if "MELODY" not in T or "PIANO" not in T:
            return None
        r = np.random.default_rng(5000 + i)
        N, y = two(T)
        N, y = order(clean(N, 1, 1, 1), y)
        N = share(N, "bar", r)
        return k, run(N, y, (4, 4))
    r = np.random.default_rng(7000 + i)
    N, y, b = make(q, "shared", r)
    return k, run(N, y, (b, 4))


if __name__ == "__main__":
    J = (
        [("pop", i, q) for i, q in enumerate(SEALED[:40])]
        + [("rag", i, q) for i, q in enumerate(RSEAL)]
        + [("cla", i + 6, q) for i, q in enumerate(CSEAL)]
    )
    with Pool(4) as p:
        R = [x for x in p.map(job, J, chunksize=2) if x]
    for k in ("pop", "rag", "cla"):
        v = np.array([x for a, x in R if a == k]).sum(0)
        print(
            k,
            f"score {score(v):.1%}; steps right as played {v[3] / v[5]:.1%} joined {v[4] / v[5]:.1%}",
        )
    f = []
    for nm, N, y, b in ours():
        if nm == "night-walk":
            continue
        v = run(N, y, (b, 4))
        f.append(score(v))
        print(f"{nm:24}{score(v):.0%}")
    print(f"mean {np.mean(f):.1%}")

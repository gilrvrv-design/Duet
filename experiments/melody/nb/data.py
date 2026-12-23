from core import *
import hashlib

sys.argv = [sys.argv[0]] + (sys.argv[1:] or [S + "/cmu/x"])
from mel import load
from multiprocessing import Pool

X = S + "/cmu/x"


def skytop(M):  # of one part: the top note of each onset
    t = {}
    for i, (a, p) in enumerate(M[:, [0, 2]]):
        k = round(a * 12)
        if k not in t or M[t[k], 2] < p:
            t[k] = i
    z = np.zeros(len(M), bool)
    z[list(t.values())] = 1
    return z


def piece(path, lab):
    ch, bars, trk, tpb, nt = load(path)
    bar = np.median([z - a for a, z in bars]) / tpb
    N = np.array([(n[0] / tpb, n[1] / tpb, n[2], n[3], c) for c in ch for n in ch[c]], float)
    y = np.zeros(len(N), bool)
    m = np.where(N[:, 4] == lab)[0]
    y[m[skytop(N[m])]] = 1
    return order(N, y) + (bar,)


def hand(rng, N, y, A, B, bar):
    """The tune's notes shared out: stretches of one note to eight bars change parts."""
    t = 0
    end = N[-1, 0]
    N = N.copy()
    L = [0.5, 1, 2, bar, 2 * bar, 4 * bar, 8 * bar]
    short = rng.random() < 0.5
    while t < end:
        n = float(rng.choice(L[:4] if short else L[3:]))
        m = y & (N[:, 0] >= t) & (N[:, 0] < t + n)
        if rng.random() < 0.45:
            N[m, 4] = np.where(N[m, 4] == A, B, A)
            o = (~y) & (N[:, 4] == B) & (N[:, 0] >= t) & (N[:, 0] < t + n)
            for i in np.where(m)[0]:  # the one who has it plays nothing over it
                o2 = o & (N[:, 0] < N[i, 0] + N[i, 1] - 0.05) & (N[:, 0] + N[:, 1] > N[i, 0] + 0.05)
                N[o2, 3] = -1
        t += n
    k = N[:, 3] >= 0
    return N[k], y[k]


def duet(rng, N, y, bar, kind):
    """The song cut down to a tune and one or two others, in two parts, any octave."""
    lab = int(np.median(N[y][:, 4]))
    T = N[y].copy()
    cs = [c for c in np.unique(N[:, 4]) if c != lab and (N[:, 4] == c).sum() > 0.25 * len(T)]
    if not cs:
        return None
    a = int(rng.choice(cs))
    O = N[(N[:, 4] == a)].copy()
    mono = rng.random() < 0.75
    if mono:
        O = O[skytop(O)]
    want = T[:, 2].mean() + rng.choice([-12, -7, 0, 5, 10, 14])
    O[:, 2] += 12 * round((want - O[:, 2].mean()) / 12)
    T[:, 4] = 0
    O[:, 4] = 1
    P = [T, O]
    Y = [np.ones(len(T), bool), np.zeros(len(O), bool)]
    if kind == "hands":  # a left hand in the tune's part, or in the other's
        cs2 = [c for c in cs if c != a] or cs
        b = int(rng.choice(cs2))
        H = N[N[:, 4] == b].copy()
        H[:, 2] += 12 * round((T[:, 2].mean() - rng.choice([12, 17, 22]) - H[:, 2].mean()) / 12)
        H[:, 4] = 0 if rng.random() < 0.7 else 1
        H[:, 1] = np.minimum(H[:, 1], 2)
        P.append(H)
        Y.append(np.zeros(len(H), bool))
    M = np.vstack(P)
    y2 = np.concatenate(Y)
    t0 = (M[:, 0].min() // bar) * bar
    M[:, 0] -= t0
    fl = rng.random()
    if fl < 0.6:
        M[:, 3] = (
            80
            + rng.integers(-6, 7, 2)[M[:, 4].astype(int)]
            + (rng.integers(-5, 6, len(M)) if fl < 0.3 else 0)
        )
    M, y2 = order(M, y2)
    if rng.random() < 0.5:
        M, y2 = hand(rng, M, y2, 0, 1, bar)
    s = int(rng.integers(0, max(1, int(M[-1, 0] / bar) - 40))) * bar
    k = (M[:, 0] >= s) & (M[:, 0] < s + 40 * bar)
    M = M[k]
    y2 = y2[k]
    if y2.sum() < 20 or len(M) < 60:
        return None
    if rng.random() < 0.5:
        M = M.copy()
        M[:, 4] = 1 - M[:, 4]
    M = M[:]
    M[:, 0] -= s
    return M, y2, bar


def merged(N, y, bar):
    M = N.copy()
    M[:, 4] = 0
    return M, y, bar


def job(a):
    i, f, lab = a
    N, y, bar = piece(f, lab)
    rng = np.random.default_rng(i)
    out = []
    V = [("band", (N, y, bar)), ("merged", merged(N, y, bar))]
    for k in range(5):
        V.append(("duet", duet(rng, N, y, bar, "duet")))
    for k in range(4):
        V.append(("hands", duet(rng, N, y, bar, "hands")))
    for nm, v in V:
        if v is None:
            continue
        M, t, b = v
        if nm in ("band", "merged") and len(M) > 5000:
            k = M[:, 0] < M[5000, 0]
            M, t = M[k], t[k]
        out.append((i, nm, M, t, b, feats(M, b)))
    return out


if __name__ == "__main__":
    from mel import train

    h = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()
    H = {h(f"{X}/test/{f}") for f in os.listdir(X + "/test") if f.endswith(".mid")}
    J = [(f"{X}/train/{f}", l) for f, l in train() if os.path.exists(f"{X}/train/{f}")]
    J = [(i, f, l) for i, (f, l) in enumerate(j for j in J if h(j[0]) not in H)]
    if len(sys.argv) > 2:
        J = J[: int(sys.argv[2])]
    with Pool(4) as p:
        R = [x for o in p.imap_unordered(job, J) for x in o]
    print(len(R), collections.Counter(r[1] for r in R), sum(len(r[2]) for r in R), R[0][5].shape)
    pickle.dump(R, open("data.pkl", "wb"))

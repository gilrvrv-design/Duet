from core import *
from data import hand
from multiprocessing import Pool

TRI = [(0, 4, 7), (5, 9, 12), (7, 11, 14), (9, 12, 16), (2, 5, 9), (4, 7, 11)]


def key(p, d):
    best = None
    for t in range(12):
        for mode, pr in (
            ("M", [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]),
            ("m", [6.33, 2.68, 3.52, 5.38, 2.6, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]),
        ):
            s = sum(pr[int(x - t) % 12] * y for x, y in zip(p, d)) / sum(pr)
            if best is None or s > best[0]:
                best = (s, t, mode)
    return best[1], best[2]


def chords(T, bar, nb, rng):
    t, m = key(T[:, 2], T[:, 1])
    off = t if m == "M" else t + 3
    out = []
    for b in range(nb):
        w = T[(T[:, 0] >= b * bar - 1e-6) & (T[:, 0] < (b + 1) * bar)]
        sc = []
        for k, c in enumerate(TRI):
            pc = {(x + off) % 12 for x in c}
            sc.append(
                sum(n[1] * (1.5 if abs(n[0] % bar) < 0.01 else 1) for n in w if n[2] % 12 in pc)
                + (0.4 if k in (0, 2, 3 * (m == "m")) else 0)
                + rng.random() * 0.3
            )
        out.append(
            sorted((x + off) % 12 for x in TRI[int(np.argmax(sc))])
            if len(w) or not out
            else out[-1]
        )
    return out


def tones(ch, lo, hi):
    return [p for p in range(int(lo), int(hi) + 1) if p % 12 in ch]


def layer(rng, T, CH, bar, nb, cen, kind):
    """One accompanying line or hand about pitch `cen`."""
    A = []
    r = float(rng.choice([0.5, 0.5, 1, 0.25] if bar <= 4 else [0.5, 1]))
    shape = int(rng.integers(5))
    w = rng.choice([5, 7, 9])
    leg = float(rng.choice([0.5, 0.9, 1, 2]))
    slots = np.arange(0, bar - 1e-6, 0.5)
    mot = [slots[rng.random(len(slots)) < rng.uniform(0.25, 0.75)] for _ in range(2)]
    mot = [x if len(x) else np.array([0.0]) for x in mot]
    prob = rng.uniform(0.8, 1)
    dens = int(rng.choice([1, 2, 3]))
    vary = rng.random() < 0.35
    last = None
    for b in range(nb):
        tn = tones(CH[b], cen - w, cen + w) or [int(cen)]
        t0 = b * bar
        if rng.random() > prob:
            continue
        if kind == "arp":
            m = len(tn)
            seq = {
                0: list(range(m)),
                1: list(range(m))[::-1],
                2: list(range(m)) + list(range(m - 2, 0, -1)),
                3: [0, m - 1, m // 2, m - 1],
                4: [0, m // 2, m - 1, m // 2],
            }[shape]
            for i, x in enumerate(np.arange(0, bar - 1e-6, r)):
                A.append(
                    (
                        t0 + x,
                        r * leg,
                        tn[seq[i % len(seq)]] if not vary or rng.random() < 0.8 else rng.choice(tn),
                    )
                )
        elif kind == "block":
            for x in np.arange(0, bar - 1e-6, float(rng.choice([1, 2])) if vary else max(1, r * 2)):
                for p in tn[:3]:
                    A.append((t0 + x, 0.9 * min(bar, leg + 0.4), p))
        elif kind == "oom":
            A.append((t0, 0.9, tn[0]))
            for x in np.arange(1, bar - 1e-6, 1):
                for p in tn[1 : 1 + dens] or tn:
                    A.append((t0 + x, 0.5 if leg < 1 else 0.9, p))
        elif kind == "held":
            for x in [0] if bar < 3 or shape < 3 else [0, 2]:
                for p in rng.choice(tn, min(dens, len(tn)), replace=False):
                    A.append((t0 + x, bar * 0.95 if x == 0 and shape < 3 else 1.9, p))
        elif kind == "motif":
            for i, x in enumerate(mot[(b // 2) % 2 if vary else 0]):
                for p in [tn[(i * 2 + shape) % len(tn)]] if dens == 1 else tn[-dens:]:
                    A.append((t0 + x, 0.45 * max(1, leg), p))
        elif kind == "ost":
            for i, x in enumerate(np.arange(0, bar - 1e-6, r)):
                A.append((t0 + x, r * leg, tn[-1] if i % 2 else tn[0]))
        elif kind == "walk":
            last = last if last is not None else tn[0]
            for x in np.arange(0, bar - 1e-6, max(r, 0.5)):
                last = (
                    int(np.clip(last + rng.choice([-2, -1, 1, 2, -3, 3]), cen - w, cen + w))
                    if x
                    else min(tn, key=lambda p: abs(p - last))
                )
                A.append((t0 + x, max(r, 0.5) * 0.9, last))
    if kind == "third":
        for n in T:
            if rng.random() < prob and (shape < 3 or n[0] % 1 < 0.01):
                b = min(int(n[0] / bar + 1e-6), nb - 1)
                tn = tones(CH[b], cen - 12, cen + 12)
                c = [p for p in tn if p % 12 != n[2] % 12]
                g = n[2] + 12 * round((cen - n[2]) / 12)
                A.append((n[0], n[1], min(c, key=lambda p: abs(p - g + 3)) if c else g))
    if kind in ("fill", "echo"):
        E = T[:, 0] + T[:, 1]
        for i in range(len(T)):
            nx = T[i + 1, 0] if i + 1 < len(T) else nb * bar
            b = min(int(T[i, 0] / bar + 1e-6), nb - 1)
            if nx - T[i, 0] >= 1.5 and rng.random() < 0.85:
                k = int(min((nx - T[i, 0] - 0.5) // 0.5, rng.integers(1, 5)))
                tn = tones(CH[b], cen - w, cen + w) or [int(cen)]
                src = (
                    [T[max(0, i - k + q), 2] + 12 * round((cen - T[i, 2]) / 12) for q in range(k)]
                    if kind == "echo"
                    else [tn[(q * (1 + shape % 2) + shape) % len(tn)] for q in range(k)]
                )
                A += [(T[i, 0] + 0.5 + 0.5 * q, 0.5 * leg, src[q]) for q in range(k)]
    return A


def make(a):
    i, (T, bar, src) = a
    rng = np.random.default_rng(10**6 + i)
    T = T.copy()
    T[:, 2] += 12 * round((rng.uniform(58, 80) - T[:, 2].mean()) / 12) + rng.integers(-5, 6)
    if bar in (8.0, 12.0):
        bar /= 2
    if T[:, 1].mean() < 0.4:
        T[:, :2] *= 2
        bar *= 2
    if bar > 6:
        bar /= 2
    intro = int(rng.choice([0, 0, 0, 1, 2, 4]))
    T[:, 0] += intro * bar
    nb = min(int(T[-1, 0] / bar + 1e-6) + 1, 36)
    T = T[T[:, 0] < nb * bar]
    CH = chords(T, bar, nb, rng)
    mid = T[:, 2].mean()
    if rng.random() < 0.25:
        k = T[:, 0] % (8 * bar) < rng.choice([5, 6, 7]) * bar
        T = T[k] if k.sum() > 16 else T
    if rng.random() < 0.3:
        T[:, 1] *= rng.uniform(0.5, 0.95)
    line = ["arp", "arp", "motif", "ost", "walk", "third", "fill", "echo", "held"]
    lh = ["arp", "block", "oom", "held", "motif", "ost", "walk"]
    P = [np.c_[T[:, :3], np.zeros(len(T))]]
    Y = [np.ones(len(T), bool)]

    def add(kind, cen, part):
        A = layer(rng, T, CH, bar, nb, cen, kind)
        if A:
            P.append(np.c_[np.array(A, float), np.full(len(A), part)])
            Y.append(np.zeros(len(A), bool))

    style = rng.random()
    gap = rng.choice(
        [-19, -14, -9, -3, 3, 7, 12, 15, 19], p=[0.1, 0.1, 0.08, 0.07, 0.12, 0.15, 0.18, 0.12, 0.08]
    )
    add(str(rng.choice(line)), mid + gap, 1)
    if style < 0.35:
        add(str(rng.choice(lh)), mid - rng.choice([12, 17, 22]), 0)  # a left hand below the tune
    elif style < 0.65:  # the other plays both hands
        add(str(rng.choice(lh)), mid - rng.choice([12, 17, 22]), 1)
        if rng.random() < 0.5:
            P.pop(1)
            Y.pop(1)
    M = np.vstack(P)
    y = np.concatenate(Y)
    v = (
        80
        + rng.integers(-15, 16, 2)[M[:, 3].astype(int)] * (rng.random() < 0.6)
        + rng.integers(0, 12) * y * (rng.random() < 0.4)
    )
    if rng.random() < 0.3:
        v = v + rng.normal(0, 5, len(M))
    M = np.c_[M[:, :3], np.clip(v, 20, 120), M[:, 3]]
    M, y = order(M, y)
    _, u = np.unique(np.round(M[:, [0, 2, 4]] * [48, 1, 1]).astype(int), axis=0, return_index=True)
    dup = np.setdiff1d(np.arange(len(M)), u)
    y2 = y.copy()
    K = {}
    for z in u:
        K[tuple(np.round(M[z, [0, 2, 4]] * [48, 1, 1]).astype(int))] = z
    for z in dup:
        y2[K[tuple(np.round(M[z, [0, 2, 4]] * [48, 1, 1]).astype(int))]] |= y[z]
    u.sort()
    M, y = M[u], y2[u]
    if rng.random() < 0.4:
        M, y = hand(rng, M, y, 0, 1, bar)
    if rng.random() < 0.5:
        M[:, 4] = 1 - M[:, 4]
    if rng.random() < 0.1:
        M[:, 4] = 0
    if y.sum() < 12 or len(M) < 30:
        return None
    return 1000 + i, "folk", M, y, bar, feats(M, bar)


if __name__ == "__main__":
    R = pickle.load(open("folk.pkl", "rb"))
    k = np.random.default_rng(3).permutation(len(R))[: int(sys.argv[2])]
    with Pool(4) as p:
        D = [x for x in p.imap_unordered(make, [(int(i), R[i]) for i in k], chunksize=8) if x]
    print(
        len(D),
        "notes",
        sum(len(d[2]) for d in D),
        "tune share",
        np.mean([d[3].mean() for d in D]).round(2),
    )
    pickle.dump(D, open(sys.argv[3], "wb"))

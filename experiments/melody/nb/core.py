"""Note-by-note melody: voices -> numbers per note -> trees -> best path."""

import sys, os, math, collections, pickle, warnings

warnings.filterwarnings("ignore")
import numpy as np

S = os.environ["MELODY_WORK"]
sys.path.insert(0, S)


# a piece: array of notes [start, dur, pitch, vel, part] in beats, sorted; bar length in beats; truth: bool per note or None
def order(N, y=None):
    i = np.lexsort((-N[:, 2], N[:, 0]))
    return (N[i], None if y is None else y[i])


def voices(N):
    """Each note's voice: onsets joined to the nearest free voice in pitch."""
    from scipy.optimize import linear_sum_assignment

    v = np.zeros(len(N), int)
    last = []
    i = 0
    while i < len(N):
        j = i
        while j < len(N) and N[j, 0] - N[i, 0] < 0.03:
            j += 1
        t = N[i, 0]
        act = [
            k for k, (p, e, s) in enumerate(last) if e <= t + max(0.12, 0.3 * (e - s)) and t - e < 8
        ][-24:]
        C = np.array(
            [
                [abs(last[k][0] - N[a, 2]) + min(t - last[k][1], 8) * 1.0 for k in act]
                + [13.0 + 0.01 * b for b in range(j - i)]
                for a in range(i, j)
            ]
        )
        for a, b in zip(*linear_sum_assignment(C)):
            r = (N[i + a, 2], N[i + a, 0] + N[i + a, 1], N[i + a, 0])
            if b < len(act):
                v[i + a] = act[b]
                last[act[b]] = r
            else:
                v[i + a] = len(last)
                last.append(r)
        i = j
    return v


def ent(x):
    c = np.unique(x, return_counts=True)[1] / len(x)
    return float(-(c * np.log2(c)).sum())


def desc(w, nb, bar):
    """A line's numbers over a window of nb bars (w: its notes there)."""
    s, d, p, v = w[:, 0], w[:, 1], w[:, 2], w[:, 3]
    q = np.round(s * 12).astype(int)
    B = max(int(round(bar * 12)), 1)
    u, first = np.unique(q, return_index=True)
    top = p[first]
    iv = np.abs(np.diff(top)) if len(u) > 1 else np.zeros(1)
    io = np.diff(u) if len(u) > 1 else np.array([B])
    pat = collections.defaultdict(set)
    rh = collections.defaultdict(set)
    for a, b in zip(q.tolist(), (p % 12).tolist()):
        pat[a // B].add((a % B, b))
        rh[a // B].add(a % B)
    j = lambda D: np.mean(
        [len(D[k] & D[k + 1]) / len(D[k] | D[k + 1]) for k in D if k + 1 in D] or [0.4]
    )
    turn = (
        np.mean(np.sign(np.diff(top))[1:] * np.sign(np.diff(top))[:-1] < 0) if len(top) > 2 else 0.5
    )
    return [
        p.mean(),
        top.std(),
        np.ptp(top),
        len(u) / nb,
        d.sum() / (nb * bar),
        len(w) / len(u),
        iv.mean(),
        np.mean(iv == 0),
        np.mean((iv > 0) & (iv <= 2)),
        np.mean(iv > 4),
        io.mean(),
        io.std(),
        ent(io),
        len(set(top.tolist())) / len(top) ** 0.5,
        ent(top % 12),
        j(dict(pat)),
        j(dict(rh)),
        v.mean(),
        v.std(),
        d.mean(),
        d.std(),
        np.mean(u % 12 != 0),
        np.mean(np.minimum(d[first][:-1] * 12 / np.maximum(io, 1), 1.5)) if len(u) > 1 else 1,
        turn,
        len(pat) / max(nb, 1),
    ]


ND = 25


def lines(N, g, bar, nbar, Ns=(1, 4)):
    """For each note, its line's (g) numbers about its bar, and against the other lines'."""
    b = np.minimum((N[:, 0] / bar + 1e-6).astype(int), nbar - 1)
    ids = np.unique(g)
    out = []
    for W in Ns:
        T = np.full((nbar, len(ids), ND), np.nan)
        wt = np.zeros((nbar, len(ids)))
        for x, k in enumerate(ids):
            m = N[g == k]
            bm = b[g == k]
            for i in np.unique(bm):
                a, z = max(0, i - W), min(nbar - 1, i + W)
                w = m[(bm >= a) & (bm <= z)]
                T[i, x] = desc(w, z - a + 1, bar)
        idx = np.searchsorted(ids, g)
        for i in range(nbar):
            here = [x for x in range(len(ids)) if not np.isnan(T[i, x, 0])]
            for x in here:
                wt[i, x] = T[i, x, 3]
        A = T[b, idx]
        R = np.zeros_like(A)
        F = np.where(np.isnan(T), 0, T)
        tw = wt.sum(1)
        tot = (F * wt[:, :, None]).sum(1)
        o = tw[b] - wt[b, idx]
        R = (tot[b] - A * wt[b, idx][:, None]) / np.maximum(o, 1e-6)[:, None]
        R[o < 1e-6] = np.nan
        out += [A, A - R]
    return np.hstack(out)


def feats(N, bar):
    n = len(N)
    nbar = int(N[-1, 0] / bar + 1e-6) + 1
    s, d, p, v, c = N.T
    e = s + d
    vo = np.zeros(n, int)
    off = 0
    for k in np.unique(c):
        m = c == k
        x = voices(N[m])
        vo[m] = x + off
        off += x.max() + 1
    # a part's hands: its notes above and below the middle of its sounding range, where it plays chords or wide
    X = [lines(N, vo, bar, nbar), lines(N, c.astype(int), bar, nbar, (2,))]
    top = np.zeros(n, bool)
    toppart = np.zeros(n, bool)
    r = np.zeros((n, 22))
    pos = s % bar
    st = np.searchsorted(s, s - 0.03)
    en = np.searchsorted(s, s + 0.03)
    vb = np.median(v)
    b = np.minimum((s / bar + 1e-6).astype(int), nbar - 1)
    starts = np.searchsorted(b, np.arange(nbar + 1))
    pcs = [
        collections.Counter((p[starts[i] : starts[i + 1]] % 12).astype(int).tolist())
        for i in range(nbar)
    ]
    q = np.round(s * 12).astype(int)
    B = int(round(bar * 12))
    keyc = set(zip(q.tolist(), (p % 12).astype(int).tolist(), c.astype(int).tolist()))
    on = set(zip(q.tolist(), c.astype(int).tolist()))
    for i in range(n):
        g = np.arange(st[i], en[i])
        sm = g[c[g] == c[i]]
        lo = np.searchsorted(s, s[i] - 8)
        k = np.arange(lo, st[i])
        snd = k[e[k] > s[i] + 0.05]
        allp = np.concatenate([p[g], p[snd]])
        mine = np.concatenate([p[sm], p[snd[c[snd] == c[i]]]])
        w = slice(np.searchsorted(s, s[i] - bar), np.searchsorted(s, s[i] + bar))
        loc = p[w]
        r[i] = [
            len(g),
            len(sm),
            (p[g] > p[i]).sum(),
            (p[sm] > p[i]).sum(),
            (allp > p[i]).sum(),
            (mine > p[i]).sum(),
            (allp < p[i]).sum(),
            d[i],
            pos[i] % 1,
            pos[i] < 0.05,
            v[i] - vb,
            v[i] - v[w].mean(),
            p[i] - loc.mean(),
            (loc > p[i]).mean(),
            (d[w] > d[i]).mean(),
            sum(x for y, x in pcs[b[i]].items() if y == int(p[i]) % 12)
            / max(starts[b[i] + 1] - starts[b[i]], 1),
            np.mean([(q[i] + h * B, int(p[i]) % 12, int(c[i])) in keyc for h in (-2, -1, 1, 2)]),
            np.mean([(q[i] + h * B, int(c[i])) in on for h in (-2, -1, 1, 2)]),
            np.mean(
                [(q[i] + h * B, int(p[i]) % 12, int(c[i])) in keyc for h in (-16, -8, -4, 4, 8, 16)]
            ),
            len(np.unique(c)),
            p[i],
            len(np.unique(c[w])),
        ]
    # steps to the notes beside it, in its voice and in its part's top line
    nb = np.full((n, 6), np.nan)
    for lab, o in ((vo, 0),):
        for k in np.unique(lab):
            j = np.where(lab == k)[0]
            nb[j[1:], 0] = p[j[1:]] - p[j[:-1]]
            nb[j[:-1], 1] = p[j[1:]] - p[j[:-1]]
            nb[j[1:], 2] = s[j[1:]] - e[j[:-1]]
            nb[j[:-1], 3] = s[j[1:]] - e[j[:-1]]
            nb[j[1:], 4] = d[j[1:]] - d[j[:-1]]
            nb[j, 5] = len(j) / n
    X = np.hstack(X + [r, nb, np.abs(nb[:, :2])])
    return X.astype(np.float32)


def path(N, pr, bias=0.0, leap=0.03, switch=0.3, gap=0.0):
    """The line, one note at a time, with the most evidence: indices."""
    n = len(N)
    s, d, p, v, c = N.T
    e = s + d
    pr = np.clip(pr, 1e-3, 1 - 1e-3)
    g = np.log(pr / (1 - pr)) + bias
    best = np.zeros(n)
    prev = np.full(n, -1)
    eo = np.argsort(e, kind="stable")
    for i in range(n):
        best[i] = g[i]
        lo = np.searchsorted(s, s[i] - 16)
        k = np.arange(lo, i)
        k = k[(s[k] < s[i] - 0.03) & (e[k] <= s[i] + np.maximum(0.12, 0.5 * d[k]))]
        if len(k):
            q = (
                best[k]
                - leap * np.maximum(np.abs(p[k] - p[i]) - 2, 0)
                - switch * (c[k] != c[i])
                - gap * (s[i] - e[k] > 0.5)
            )
            j = q.argmax()
            if q[j] > 0:
                best[i] += q[j]
                prev[i] = k[j]
        # farther back: the best path that ended
    i = int(best.argmax())
    out = []
    # paths broken by rests longer than 16 beats are joined
    while i >= 0:
        out.append(i)
        i = prev[i]
    first = out[-1]
    if s[first] > 16:
        m = s < s[first] - 16
        if m.sum() > 4:
            out += path(N[m], pr[m], bias, leap, switch, gap)[::-1]
    lastt = s[out[0]]
    m = np.where(s > lastt + 16)[0]
    if len(m) > 4:
        out = [m[0] + x for x in path(N[m], pr[m], bias, leap, switch, gap)][::-1] + out
    return sorted(out)


def f1(N, y, pick):
    """found, true, chosen: by time and note name, any octave."""
    K = lambda i: {(round(N[k, 0] * 8), int(N[k, 2]) % 12) for k in i}
    a, b = K(np.where(y)[0]), K(pick)
    return np.array([len(a & b), len(a), len(b)])

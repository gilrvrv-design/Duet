import os, sys

S = os.environ["MELODY_WORK"]
sys.path[:0] = [S + "/nb", S + "/sh"]
from core import *
from stage2 import ctx
import glob, mido
from multiprocessing import Pool

Q = sorted(glob.glob(S + "/blind/*/POP909/???/???.mid"))
_p = np.random.default_rng(909).permutation(len(Q))
SEEN = [Q[i] for i in _p[:60]]
SEALED = [Q[i] for i in _p[60:160]]
DEV = [Q[i] for i in _p[160:200]]
PRACT = [Q[i] for i in _p[200:]]


def read(q):
    m = mido.MidiFile(q)
    T = {}
    for t in m.tracks:
        now = 0
        on = {}
        L = []
        for x in t:
            now += x.time
            if x.type in ("note_on", "note_off"):
                if x.note in on:
                    s, v = on.pop(x.note)
                    L.append((s / m.ticks_per_beat, max(now - s, 1) / m.ticks_per_beat, x.note, v))
                if x.type == "note_on" and x.velocity:
                    on[x.note] = (now, x.velocity)
        if L:
            T[t.name] = np.array(L, float)
    return T


def two(T, start=0, other="PIANO"):
    A, B = T["MELODY"], T[other]
    N = np.vstack([np.c_[A, np.zeros(len(A))], np.c_[B, np.ones(len(B))]])
    y = np.r_[np.ones(len(A), bool), np.zeros(len(B), bool)]
    N, y = order(N, y)
    a = N[0, 0] + start
    a = a if (N[:, 0] >= a + 32).any() else N[0, 0]
    k = (N[:, 0] >= a) & (N[:, 0] < a + 160)
    N, y = N[k], y[k]
    N[:, 0] -= np.floor(N[0, 0] / 4) * 4
    return N, y


def share(N, how, r):
    """The two players trade places: every bar at random ('bar'), after 2-8 bars ('phrase'), each half bar ('half')."""
    H = N.copy()
    u = 2 if how == "half" else 4
    b = (N[:, 0] // u).astype(int)
    n = b.max() + 1
    if how == "phrase":
        sw = []
        w = bool(r.random() < 0.5)
        while len(sw) < n:
            sw += [w] * int(r.choice([2, 4, 4, 8]))
            w = not w
        sw = np.array(sw)
    else:
        sw = r.random(n) < 0.5
    H[:, 4] = np.where(sw[b], 1 - N[:, 4], N[:, 4])
    return H


def feats2(N, bar):
    """As before, and clues that do not ask who plays, or ask it of this bar alone."""
    nbar = int(N[-1, 0] / bar + 1e-6) + 1
    c = N[:, 4].astype(int)
    X = [feats(N, bar)]
    X.append(lines(N, c, bar, nbar, (0,)))
    v = voices(N)
    X.append(lines(N, v, bar, nbar, (0, 2)))
    h = int(np.ceil(nbar * 2))
    X.append(lines(N, c, bar / 2, h, (0,)))  # each player's half bar
    # one player's bar against the other's, and against its own bars around: did it change places?
    n = len(N)
    s, d, p, _, _ = N.T
    b = np.minimum((s / bar + 1e-6).astype(int), nbar - 1)
    M = np.full((nbar, 16, 4), np.nan)
    for k in np.unique(c):
        for i in np.unique(b[c == k]):
            m = (c == k) & (b == i)
            M[i, k] = [
                p[m].mean(),
                p[m].max(),
                m.sum(),
                len(np.unique(np.round(s[m] * 12))) / m.sum(),
            ]
    A = M[b, c]
    out = []
    for h in (-2, -1, 1, 2):
        j = np.clip(b + h, 0, nbar - 1)
        out.append(A - M[j, c])
        o = M[j].copy()
        o[np.arange(n), c] = np.nan
        o = np.nanmean(o, 1)
        out.append(A - o)
    return np.hstack(X + out).astype(np.float32)


def score(r):
    return 2 * r[0] / max(r[1] + r[2], 1)


def clean(N, vel, time, dur):
    N = N.copy()
    r = np.random.default_rng(int(N[:, 2].sum()))
    if vel:
        N[:, 3] = 80
    if time:
        e = N[:, 0] + N[:, 1]
        N[:, 0] = np.round(N[:, 0] * 4) / 4
        N[:, 1] = np.maximum(np.round((e - N[:, 0]) * 4) / 4, 0.25)
    if dur:  # every note held until its player's next one (at most a bar)
        for k in (0, 1):
            j = np.where(N[:, 4] == k)[0]
            u = np.unique(N[j, 0])
            x = np.searchsorted(u, N[j, 0] + 1e-6)
            N[j, 1] = np.minimum(np.append(u, 1e9)[x] - N[j, 0], 4)
    return N

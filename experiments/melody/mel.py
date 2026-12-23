import sys, os, math, mido, statistics as st, collections, random

X = sys.argv[1]


def load(path):
    m = mido.MidiFile(path, clip=True)
    tpb = m.ticks_per_beat
    ch = collections.defaultdict(list)
    sig = []
    end = 0
    trk = collections.defaultdict(list)
    for ti, t in enumerate(m.tracks):
        now = 0
        on = {}
        for x in t:
            now += x.time
            if x.type == "time_signature":
                sig.append((now, x.numerator * 4 / x.denominator * tpb))
            elif x.type in ("note_on", "note_off") and x.channel != 9:
                k = (x.channel, x.note)
                if k in on:
                    s, v = on.pop(k)
                    n = (s, max(now - s, 1), x.note, v)
                    ch[x.channel].append(n)
                    trk[ti].append((x.channel, x.note))
                    end = max(end, now)
                if x.type == "note_on" and x.velocity:
                    on[k] = (now, x.velocity)
    sig.sort()
    bars = []
    t = 0
    L = 4 * tpb
    if not sig or sig[0][0] > 0:
        sig.insert(0, (0, L))
    for i, (a, l) in enumerate(sig):
        z = sig[i + 1][0] if i + 1 < len(sig) else end + 1
        t = a
        while t < z - 1:
            bars.append((t, min(t + l, z)))
            t += l
    for c in ch:
        ch[c].sort()
    return ch, bars, trk, tpb, len(m.tracks)


def tempo_s(path):  # ticks->s, for the 75 ms rule: the file's first tempo is enough
    m = mido.MidiFile(path, clip=True)
    for t in m.tracks:
        for x in t:
            if x.type == "set_tempo":
                return x.tempo / 1e6 / m.ticks_per_beat
    return 0.5 / m.ticks_per_beat


def feats(notes, a, z, spt, barlen):
    w = [n for n in notes if a <= n[0] < z]
    if not w:
        return None
    d = sum(n[1] for n in w) / (z - a)
    p = [n[2] for n in w]
    v = [n[3] for n in w]
    on = [w[0][0]]
    last = w[0][0]
    for n in w[1:]:
        if (n[0] - last) * spt >= 0.075:
            on.append(n[0])
        last = n[0]
    ioi = [(y - x) * spt for x, y in zip(on, on[1:])] or [(z - a) * spt]
    return (d, st.mean(p), st.pstdev(p), st.mean(ioi), st.pstdev(ioi), st.mean(v))


N = 2
SP = 36


def table(path):
    ch, bars, trk, tpb, nt = load(path)
    spt = tempo_s(path)
    T = []
    for i in range(len(bars)):
        a = bars[max(0, i - N)][0]
        z = bars[min(len(bars) - 1, i + N)][1]
        T.append({c: feats(n, a, z, spt, 0) for c, n in ch.items()})
    return ch, trk, nt, T


def fit(tables):  # [(table,melody channel)]
    A = [[], []]
    for T, lab in tables:
        for r in T:
            for c, f in r.items():
                if f:
                    A[c != lab].append(f)
    M = [[(st.mean(q), max(st.pstdev(q), 1e-3)) for q in zip(*a)] for a in A]
    return M, math.log(len(A[0]) / len(A[1]))


def score(f, mod):
    if f is None:
        return -40.0
    M, pr = mod
    lp = [sum(-math.log(s) - (x - m) ** 2 / 2 / s / s for x, (m, s) in zip(f, k)) for k in M]
    d = lp[0] + pr - lp[1]
    return -math.log1p(math.exp(min(-d, 700)))


def path_of(T, mod, sp=SP):
    cs = list(T[0])
    A = None
    B = []
    for r in T:
        m = {c: max(score(r[c], mod), -40.0) for c in cs}
        if A is None:
            A = m
            continue
        nb = {}
        na = {}
        best = max(cs, key=lambda c: A[c])
        for c in cs:
            q = best if A[best] - sp > A[c] else c
            nb[c] = q
            na[c] = A[q] - (sp if q != c else 0) + m[c]
        A = na
        B.append(nb)
    c = max(cs, key=lambda c: A[c])
    out = [c]
    for nb in reversed(B):
        c = nb[c]
        out.append(c)
    return out[::-1]


def highest(ch):
    return max(ch, key=lambda c: st.mean(n[2] for n in ch[c]))


def today(trk, nt):  # Duet's rule: the track with the highest mean pitch; None: one track
    if len(trk) < 2:
        return None
    t = max(trk, key=lambda t: st.mean(p for _, p in trk[t]))
    return {c for c, _ in trk[t]}


def train():
    d = [l.strip().rsplit(",", 1) for l in open(f"{X}/train/melody_label.txt") if "," in l]
    return [(f, int(c)) for f, c in d]

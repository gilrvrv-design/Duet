import sys, os, pickle, hashlib, collections, math, re
import numpy as np, mido
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mel import load, X, train

VOC = re.compile(r"melod|vocal|voice|vox|lead|sing|voc\b|song", re.I)


def meta(p):
    m = mido.MidiFile(p, clip=True)
    prog = {}
    vol = collections.defaultdict(list)
    names = collections.defaultdict(set)
    ly = set()
    bend = collections.Counter()
    for t in m.tracks:
        now = 0
        nm = ""
        cs = set()
        for x in t:
            now += x.time
            if x.type == "track_name":
                nm += " " + x.name
            elif x.type == "lyrics" or (
                x.type == "text" and now > 0 and not x.text.startswith("@")
            ):
                ly.add(now)
            elif x.type == "program_change":
                prog.setdefault(x.channel, x.program)
            elif x.type == "control_change" and x.control in (7, 11):
                vol[x.channel].append(x.value)
            elif x.type == "pitchwheel" and x.pitch:
                bend[x.channel] += 1
            elif x.type == "note_on":
                cs.add(x.channel)
        for c in cs:
            names[c].add(nm)
    return prog, vol, names, ly, bend


def ent(v):
    k = np.array(list(collections.Counter(v).values()), float)
    k /= k.sum()
    return float(-(k * np.log2(k)).sum())


def desc(w, a, z, bar, vol):
    """What one instrument plays in [a,z): numbers, times in bars."""
    s = np.array([n[0] for n in w], float)
    d = np.array([n[1] for n in w], float)
    p = np.array([n[2] for n in w])
    v = np.array([n[3] for n in w])
    q = np.round((s - a) / bar * 48).astype(int)
    on = collections.defaultdict(list)
    for i, k in enumerate(q):
        on[k].append(i)
    ks = sorted(on)
    top = np.array([max(p[i] for i in on[k]) for k in ks])
    ivs = np.abs(np.diff(top)) if len(top) > 1 else np.array([0])
    io = np.diff(ks) if len(ks) > 1 else np.array([48])
    nb = (z - a) / bar
    dur = np.array([max(d[i] for i in on[k]) for k in ks]) / bar * 48
    gap = np.minimum(dur[:-1] / np.maximum(io, 1), 2) if len(ks) > 1 else np.array([1.0])
    pat = collections.defaultdict(set)
    rh = collections.defaultdict(set)
    for i, k in enumerate(q):
        pat[k // 48].add((k % 48, p[i] % 12))
        rh[k // 48].add(k % 48)
    rows = [pat[b] for b in range(int(nb + 0.5)) if pat[b]]
    rr = [rh[b] for b in range(int(nb + 0.5)) if rh[b]]
    j = lambda A, B: len(A & B) / len(A | B)
    rep = np.mean([j(x, y) for x, y in zip(rows, rows[1:])]) if len(rows) > 1 else 0.5
    rrep = np.mean([j(x, y) for x, y in zip(rr, rr[1:])]) if len(rr) > 1 else 0.5
    return [
        p.mean(),
        top.mean(),
        p.std(),
        top.std(),
        np.percentile(top, 90) - np.percentile(top, 10),
        len(ks) / nb,
        d.sum() / (z - a),
        len(w) / len(ks),
        np.mean([len(on[k]) == 1 for k in ks]),
        v.mean(),
        v.std(),
        v.mean() * vol,
        ivs.mean(),
        np.mean(ivs == 0),
        np.mean((ivs > 0) & (ivs <= 2)),
        np.mean(ivs > 7),
        io.mean(),
        io.std(),
        ent(io),
        ent(top % 12),
        len(set(top)) / len(top) ** 0.5,
        gap.mean(),
        rep,
        rrep,
        len(rr) / max(nb, 1),
        np.mean([k % 12 != 0 for k in ks]),
        np.mean([k % 24 != 0 for k in ks]),
        dur.std(),
    ]


NAMES = "pitch top pstd topstd range onsets density poly mono vel velstd loud iv same step leap ioi ioistd ioient pcent uniq legato rep rrep active off8 off4 durstd".split()


def song(p, change=None):
    ch, bars, trk, tpb, nt = load(p)
    who = change(ch, bars) if change else None
    prog, vol, names, ly, bend = meta(p)
    cs = sorted(ch)
    L = np.median([z - a for a, z in bars]) or 4 * tpb
    vl = {c: (np.mean(vol[c]) / 100 if vol[c] else 1.0) for c in cs}
    end = bars[-1][1]
    G = {c: desc(ch[c], bars[0][0], end, L, vl[c]) for c in cs}
    ons = {c: {round(n[0] / tpb * 8): n[2] % 12 for n in ch[c]} for c in cs}
    lys = {round(t / tpb * 8) for t in ly}
    E = {}
    for c in cs:
        g = prog.get(c, 0)
        o = ons[c]
        dbl = max(
            [np.mean([ons[e].get(k) == x for k, x in o.items()]) for e in cs if e != c] or [0]
        )
        lyr = len(lys & set(o)) / len(lys | set(o)) if len(lys) > 20 else -1
        E[c] = dict(
            name=float(any(VOC.search(n) for n in names[c])),
            lyr=lyr,
            dbl=dbl,
            bend=math.log1p(bend[c]),
            nnotes=math.log(len(ch[c])),
            chan=c,
            prog=g,
            fam=g // 8,
            vol=vl[c],
            first=ch[c][0][0] / end,
        )
    plays = np.array(
        [
            [any(a <= n[0] < z or n[0] < a < n[0] + n[1] - L / 16 for n in ch[c]) for c in cs]
            for a, z in bars
        ]
    )
    W = {}
    for N in (1, 2, 4, 8):
        W[N] = [
            [
                desc(w, bars[max(0, i - N)][0], bars[min(len(bars) - 1, i + N)][1], L, vl[c])
                if (
                    w := [
                        n
                        for n in ch[c]
                        if bars[max(0, i - N)][0] <= n[0] < bars[min(len(bars) - 1, i + N)][1]
                    ]
                )
                else None
                for c in cs
            ]
            for i in range(len(bars))
        ]
    same = np.zeros(
        (len(bars), len(cs), len(cs))
    )  # share of c's onsets in the bar that e plays too, in any octave
    for i, (a, z) in enumerate(bars):
        for x, c in enumerate(cs):
            k = [(round(n[0] / tpb * 8), n[2] % 12) for n in ch[c] if a <= n[0] < z]
            if k:
                for y, e in enumerate(cs):
                    same[i, x, y] = np.mean([ons[e].get(t) == q for t, q in k])
    return dict(
        who=who,
        cs=cs,
        G=G,
        E=E,
        W=W,
        plays=plays,
        same=same,
        names={c: sorted(names[c]) for c in cs},
    )


def moved(lab, f):
    """The tune handed to another instrument for one or two stretches of 8-24 bars: to a
    new one, or trading places with one that plays already. Gives each bar's tune holder."""
    rng = np.random.default_rng(int(os.path.basename(f)[:6], 16))

    def change(ch, bars):
        who = [lab] * len(bars)
        free = [c for c in range(16) if c not in ch and c != 9]
        for part in range(1 + int(len(bars) > 60)):
            n = int(rng.choice([8, 12, 16, 24]))
            half = len(bars) // 2
            lo, hi = (
                (0, half - n)
                if part == 0 and len(bars) > 60
                else (min(half, max(len(bars) - n - 1, 0)), len(bars) - n)
            )
            if hi <= lo:
                continue
            i = int(rng.integers(lo, hi))
            a, z = bars[i][0], bars[i + n - 1][1]
            mid = np.mean([x[2] for x in ch[lab]])
            near = [
                c
                for c in ch
                if c != lab and len(ch[c]) > 20 and abs(np.mean([x[2] for x in ch[c]]) - mid) < 20
            ]
            c = (
                int(rng.choice(near))
                if near and (rng.random() < 0.6 or not free)
                else (free.pop() if free else None)
            )
            if c is None:
                continue
            A = [x for x in ch[lab] if a <= x[0] < z]
            B = [x for x in ch[c] if a <= x[0] < z] if c in ch else []
            dv = int(rng.integers(-12, 13))
            loud = lambda L, k: [(s, d, p, int(np.clip(v + k, 1, 127))) for s, d, p, v in L]
            ch[c] = sorted([x for x in ch.get(c, []) if not a <= x[0] < z] + loud(A, dv))
            ch[lab] = sorted([x for x in ch[lab] if not a <= x[0] < z] + B)
            for k in range(i, i + n):
                who[k] = c
        for c in [c for c in ch if not ch[c]]:
            del ch[c]
        return who

    return change


def one(j):
    f, lab, kind = j
    try:
        d = song(f, moved(lab, f) if kind == "moved" else None)
    except Exception as e:
        return f, repr(e)
    d.update(file=os.path.basename(f), lab=lab, kind=kind)
    return d


KIND = sys.argv[3] if len(sys.argv) > 3 else "train"
if __name__ == "__main__":
    h = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()
    H = {h(f"{X}/test/{f}") for f in os.listdir(X + "/test") if f.endswith(".mid")}
    J = []
    for f, l in train():
        p = f"{X}/train/{f}"
        if os.path.exists(p) and h(p) not in H:
            J.append((p, l, KIND))
    with Pool(4) as P:
        R = P.map(one, J, chunksize=1)
    print([r for r in R if isinstance(r, tuple)], len(R))
    pickle.dump(R, open(sys.argv[2], "wb"))
    for d in R[:0]:
        print(
            d["lab"],
            round(d["E"][d["lab"]]["lyr"], 2),
            [f"{c}:{'|'.join(n)[:14].strip()}" for c, n in d["names"].items()][:9],
        )

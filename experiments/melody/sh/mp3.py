from base import *
from ours import source

V, p1, p2 = pickle.load(open("v_new.pkl", "rb"))


def allnotes(f, scale):
    m = mido.MidiFile(f"{S}/mut/{f}.mid")
    o = set()
    for t in m.tracks[1:]:
        now = 0
        for x in t:
            now += x.time
            if x.type == "note_on" and x.velocity:
                o.add((round(now / m.ticks_per_beat * scale * 12), x.note % 12))
    return o


for d, p in zip(V, p2):
    k = {"ours/the-entertainer": ("ent", 1), "ours/fur-elise": ("elise", 2)}.get(d[1])
    if not k:
        continue
    N, y, b = d[2], d[3], d[4]
    end = N[-1, 0] * 12
    T = {t for t in source(*k, 0) if t[0] <= end}
    A = {t for t in allnotes(*k) if t[0] <= end}
    K = [(round(n[0] * 12), int(n[2]) % 12) for n in N]
    H = set(K)
    pk = path(N, p, 0.5, 0.05, 0)
    w = [i for i in pk if K[i] not in T]
    print(
        d[1],
        "bars",
        int(N[-1, 0] / b) + 1,
        "| original tune notes",
        len(T),
        "in the duet",
        len(T & H),
        "| duet notes",
        len(H),
        "also in the original",
        len(H & A),
        "| wrong picks",
        len(w),
        "of them: not in the original at all",
        sum(K[i] not in A for i in w),
        "; accompaniment in the original",
        sum(K[i] in A for i in w),
        "; while a tune note starts too",
        sum(any(t[0] == K[i][0] for t in T & H) for i in w),
    )
    miss = sorted(T - H)
    print(
        "  tune missing by bar",
        collections.Counter(int(t[0] / 12 / b) + 1 for t in miss).most_common(8),
    )
    print("  wrong by bar", collections.Counter(int(N[i, 0] / b) + 1 for i in w).most_common(8))
    print(
        "  duet notes not in the original, by bar",
        sorted(collections.Counter(int(t[0] / 12 / b) + 1 for t in H - A).items()),
    )

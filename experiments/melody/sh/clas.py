from base import *
from data import hand, skytop
import synth


def readp(q):
    try:
        m = mido.MidiFile(q)
    except Exception:
        return None
    sig = [x for t in m.tracks for x in t if x.type == "time_signature"]
    bar = sig[0].numerator * 4 / sig[0].denominator if sig else 4.0
    P = []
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
            P.append(np.array(sorted(L), float))
    if len(P) != 2 or min(map(len, P)) < 40:
        return None
    P.sort(key=lambda a: -a[:, 2].mean())
    if P[0][:, 2].mean() - P[1][:, 2].mean() < 7:
        return None
    return P[0], P[1], bar


def norm(b, s):  # a bar of 2 to 6 beats, however it is written
    k = 1
    while b * k < 2:
        k *= 2
    while b * k > 6:
        k /= 2
    return k


Q = [q for q in sorted(glob.glob(S + "/clas/m/*.mid")) if readp(q)]
_r = np.random.default_rng(1902)
RAG = [q for q in Q if "JoplinS__" in q]
CLA = [q for q in Q if "JoplinS__" not in q]
RAG = [RAG[i] for i in _r.permutation(len(RAG))]
CLA = [CLA[i] for i in _r.permutation(len(CLA))]
RSEAL, CSEAL = RAG[:6], CLA[:30]
RDEV, CDEV = RAG[6:8], CLA[30:42]
RPR, CPR = RAG[8:], CLA[42:]


def make(q, how, r, start=0.0):
    """A piano piece as a duet: its two hands one player's, stretches of the tune (its right hand's top line) the other's."""
    U, L, bar = readp(q)
    k = norm(bar, None)
    U = U.copy()
    L = L.copy()
    U[:, :2] *= k
    L[:, :2] *= k
    bar *= k
    N = np.vstack(
        [np.c_[U, np.zeros(len(U))], np.c_[L, np.full(len(L), 1.0 if how == "hands" else 0.0)]]
    )
    y = np.r_[skytop(U), np.zeros(len(L), bool)]
    N, y = order(N, y)
    a = N[0, 0] + start
    a = a if (N[:, 0] >= a + 32).any() else N[0, 0]
    w = (N[:, 0] >= a) & (N[:, 0] < a + 40 * bar)
    N, y = N[w], y[w]
    N[:, 0] -= np.floor(N[0, 0] / bar) * bar
    if how in ("shared", "fills"):
        N, y = hand(r, N, y, 0, 1, bar)
        if how == "fills":  # and lines of its own
            T = N[y][:, :3]
            nb = int(N[-1, 0] / bar) + 1
            A = synth.layer(
                r,
                T,
                synth.chords(T, bar, nb, r),
                bar,
                nb,
                T[:, 2].mean() + r.choice([-3, 3, 7, 12]),
                str(r.choice(["arp", "held", "motif", "fill", "echo", "third"])),
            )
            O = N[(N[:, 4] == 1)]
            A = [
                (s, d, p, 80, 1)
                for s, d, p in A
                if not ((O[:, 0] < s + d - 0.05) & (O[:, 0] + O[:, 1] > s + 0.05)).any()
                and r.random() < 0.7
            ]
            if A:
                y = np.r_[y, np.zeros(len(A), bool)]
                N = np.vstack([N, np.array(A, float)])
                N, y = order(N, y)
    return N, y, bar


if __name__ == "__main__":
    print("usable", len(Q), "rags", len(RAG), "classical", len(CLA), "practice", len(RPR), len(CPR))
    print(collections.Counter(os.path.basename(q).split("__")[0] for q in CLA))

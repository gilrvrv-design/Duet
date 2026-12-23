from core import *
import json, mido

sys.path.insert(0, "" + os.environ["DUET_REPO"] + "/src")
EX = "" + os.environ["DUET_REPO"] + "/examples/"
PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def pit(x):
    k = PC[x[0]]
    for h in x[1:-1]:
        k += {"#": 1, "b": -1}.get(h, 0)
    return k + 12 * (int(x[-1]) + 1)


def source(f, scale, last):
    m = mido.MidiFile(f"{S}/mut/{f}.mid")
    now = 0
    t = {}
    for x in m.tracks[1]:
        now += x.time
        if x.type == "note_on" and x.velocity:
            k = round(now / m.ticks_per_beat * scale * 12)
            t[k] = max(t.get(k, 0), x.note)
    return {(k, p % 12) for k, p in t.items()}


def own():
    out = []
    for f in sorted(os.listdir(EX)):
        d = json.load(open(EX + f))
        B = d["meta"]["time_signature"][0]
        ps = list(d["parts"])
        nm = f[:-5]
        N = np.array(
            [
                (
                    (e["bar"] - 1) * B + e["beat"] - 1,
                    e["dur"],
                    pit(e["pitch"]) if isinstance(e["pitch"], str) else e["pitch"],
                    e.get("vel", 80),
                    ps.index(e["part"]),
                )
                for e in d["events"]
            ],
            float,
        )
        src = {"the-entertainer": ("ent", 1), "fur-elise": ("elise", 2)}.get(nm)
        if src:
            T = source(*src, N[-1, 0])
            y = np.array([(round(n[0] * 12), int(n[2]) % 12) in T for n in N])
        else:
            y = np.array([d["parts"][ps[int(n[4])]].get("role", "melody") == "melody" for n in N])
        N, y = order(N, y)
        out.append((nm, N, y, float(B)))
    return out


if __name__ == "__main__":
    for nm, N, y, B in own():
        print(nm, len(N), y.sum(), B)

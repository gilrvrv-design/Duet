from core import *
from multiprocessing import Pool
from ours import own
import glob


def grab(f):
    from music21 import converter

    out = []
    try:
        o = converter.parse(f)
    except Exception as e:
        return []
    for s in o.scores if hasattr(o, "scores") else [o]:
        try:
            ts = s.recurse().getElementsByClass("TimeSignature").first()
            fl = s.flatten().notes.stream()
            N = [
                (float(n.offset), float(n.quarterLength), n.pitch.midi)
                for n in s.flatten().notes
                if n.isNote and n.quarterLength > 0
            ]
            if len(N) >= 24 and ts:
                out.append((np.array(N), float(ts.barDuration.quarterLength), os.path.basename(f)))
        except Exception:
            pass
    return out


def grams(p, k=9):
    iv = np.diff(p).astype(int)
    return {tuple(iv[i : i + k]) for i in range(len(iv) - k + 1)}


if __name__ == "__main__":
    import music21

    root = os.path.dirname(music21.__file__) + "/corpus/"
    fs = (
        glob.glob(root + "essenFolksong/*.abc")
        + glob.glob(root + "airdsAirs/*.abc")
        + glob.glob(root + "ryansMammoth/*.abc")[:400]
        + glob.glob(root + "oneills1850/*.abc")
    )
    print(len(fs))
    sz = sorted(fs, key=os.path.getsize)
    fs = [f for f in fs if os.path.getsize(f) < 150000]
    fs = fs[:: max(1, len(fs) // 160)]
    with Pool(4) as p:
        R = [x for o in p.imap_unordered(grab, fs, chunksize=1) for x in o]
    bad = set().union(*[grams(N[y][:, 2]) for _, N, y, _ in own()])
    n = len(R)
    R = [r for r in R if not grams(r[0][:, 2]) & bad]
    print("tunes", n, "kept", len(R), collections.Counter(r[1] for r in R).most_common(6))
    pickle.dump(R, open("folk.pkl", "wb"))

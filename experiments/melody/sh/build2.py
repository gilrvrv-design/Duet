from clas import *
from truth import ours


def gr(p, k=8):
    iv = np.diff(p).astype(int)
    return {tuple(iv[i : i + k]) for i in range(len(iv) - k + 1) if len(set(iv[i : i + k])) > 2}


def line(q):
    U, _, _ = readp(q)
    return gr(U[skytop(np.c_[U, U[:, 0]])][:, 2])


def job(a):
    i, q, kind = a
    r = np.random.default_rng(i * 31 + 7)
    out = []
    hows = (
        ["shared", "fills"]
        if kind[:3] == "dev"
        else [
            str(r.choice(["shared", "shared", "fills", "fills", "one", "hands"]))
            for _ in range(16 if kind == "rag" else 4)
        ]
    )
    for how in hows:
        try:
            N, y, b = make(
                q, how, r, 0.0 if kind[:3] == "dev" else float(r.choice([0, 0, 80, 160, 240]))
            )
        except Exception as e:
            continue
        if y.sum() < 20 or len(N) < 60:
            continue
        if kind[:3] != "dev":
            N[:, 2] += int(r.integers(-6, 6))
            if r.random() < 0.4:
                N[:, 3] = np.clip(
                    80 + r.integers(-15, 16, 2)[N[:, 4].astype(int)] + r.normal(0, 4, len(N)),
                    20,
                    120,
                )
        out.append((i, kind + ":" + how, N, y, b, feats2(N, b)))
    return out


if __name__ == "__main__":
    bad = set().union(*[line(q) for q in RSEAL + CSEAL + RDEV + CDEV])
    hub = set().union(*[gr(N[y][:, 2]) for _, N, y, _ in ours()])

    def ok(q):
        g = line(q)
        return len(g & bad) <= 0.03 * max(len(g), 1) + 1 and len(g & hub) <= 2

    R0 = [q for q in RPR if ok(q)]
    C0 = [q for q in CPR if ok(q)]
    print("kept for practice", len(R0), "of", len(RPR), "and", len(C0), "of", len(CPR))
    print([os.path.basename(q) for q in R0])
    J = (
        [(5000 + i, q, "rag") for i, q in enumerate(R0)]
        + [(5100 + i, q, "cla") for i, q in enumerate(C0)]
        + [(9500 + i, q, "devrag") for i, q in enumerate(RDEV)]
        + [(9600 + i, q, "devcla") for i, q in enumerate(CDEV)]
    )
    with Pool(4) as p:
        D = [x for o in p.imap_unordered(job, J) for x in o]
    print(len(D), collections.Counter(d[1] for d in D))
    pickle.dump(D, open("d2.pkl", "wb"))

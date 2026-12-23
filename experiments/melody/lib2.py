from lib import *


def who(d):
    return d.get("who") or [d["lab"]] * len(d["plays"])


def acc2(d, pick):
    r = [0, 0, 0, 0]  # right, bars; and in the bars the tune has moved
    for i, c in enumerate(who(d)):
        if c not in d["cs"]:
            continue
        m = d["cs"].index(c)
        if d["plays"][i, m]:
            ok = pick[i] == m or d["same"][i, m, pick[i]] >= 0.9
            r[0] += ok
            r[1] += 1
            if c != d["lab"]:
                r[2] += ok
                r[3] += 1
    return r


def bars_x(d, Ns=(1, 4)):
    """For each bar, each instrument that plays about it: (index, numbers)."""
    G = glob_x(d)
    B = [bar_x(d, N) for N in Ns]
    out = []
    w = d["W"][Ns[0]][0]
    for i in range(len(d["plays"])):
        ks = [k for k in B[-1][i][0]]
        rows = []
        for k in ks:
            r = []
            for b in B:
                a, x = b[i]
                r.append(x[a.index(k)] if k in a else np.full(3 * 28, np.nan))
            rows.append(np.concatenate(r + [G[k]]))
        out.append((ks, np.nan_to_num(np.array(rows), nan=-9) if rows else None))
    return out


def smooth(M, s):
    if not s:
        return M
    t = np.arange(len(M))
    K = np.exp(-0.5 * ((t[:, None] - t) / s) ** 2)
    K /= K.sum(1, keepdims=True)
    return K @ M

from ours import *

KNOWN = {
    "ode-to-joy": (
        4,
        [
            "1E 2E 3F 4G",
            "1G 2F 3E 4D",
            "1C 2C 3D 4E",
            "1E 2.5D 3D",
            "1E 2E 3F 4G",
            "1G 2F 3E 4D",
            "1C 2C 3D 4E",
            "1D 2.5C 3C",
            "1D 2D 3E 4C",
            "1D 2E 2.5F 3E 4C",
            "1D 2E 2.5F 3E 4D",
            "1C 2D 3G",
            "1E 2E 3F 4G",
            "1G 2F 3E 4D",
            "1C 2C 3D 4E",
            "1D 2.5C 3C",
        ],
    ),
    "brahms-lullaby": (
        3,
        [
            "1E 1.5E 2G 3.5E",
            "1E 2G",
            "1E 1.5G 2C 3B",
            "1.5A 2A 3G",
            "1D 1.5E 2F 3D",
            "1D 1.5E 2F",
            "1D 1.5F 2B 2.5A 3G",
            "1B 2C",
            "1C 1.5C 2C",
            "1A 1.5F 2G",
            "1E 1.5C 2F 3G",
            "1A 2.5G",
            "1C 1.5C 2C",
            "1A 1.5F 2G",
            "1E 1.5C 2F 2.33G 2.67F 3E",
            "1D 2C",
        ],
    ),
}


def ours():
    out = []
    for nm, N, y, b in own():
        if nm in KNOWN:
            T = {
                (round(((k * B) + float(t[:-1]) - 1) * 12), PC[t[-1]])
                for B, L in [KNOWN[nm]]
                for k, l in enumerate(L)
                for t in l.split()
            }
            y = np.array([(round(n[0] * 12), int(n[2]) % 12) in T for n in N])
            print(
                nm,
                "tune notes",
                len(T),
                "in the duet",
                len({(round(n[0] * 12), int(n[2]) % 12) for n in N} & T),
            )
        out.append((nm, N, y, b))
    return out

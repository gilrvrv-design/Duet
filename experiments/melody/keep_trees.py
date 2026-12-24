"""Writes the learned trees as the arrays the Hub reads (duet.orchestrator.melody.trees):
keep_trees.py <the two models, pickled> <trees.npz>"""

import pickle
import sys

import numpy as np


def arrays(model):
    trees = [t[0].nodes for t in model._predictors]
    roots = np.cumsum([0] + [len(t) for t in trees])[:-1]
    n = np.concatenate(trees)
    base = np.repeat(roots, [len(t) for t in trees])
    here, leaf = np.arange(len(n)), n["is_leaf"].astype(bool)
    return {
        "roots": roots.astype(np.int32),
        "clue": np.where(leaf, 0, n["feature_idx"]).astype(np.int16),
        "limit": n["num_threshold"],
        "missing_left": n["missing_go_to_left"].astype(bool),
        "left": np.where(leaf, here, base + n["left"]).astype(np.int32),
        "right": np.where(leaf, here, base + n["right"]).astype(np.int32),
        "value": np.where(leaf, n["value"], 0),
        "start": np.float64(model._baseline_prediction.item()),
        "depth": np.int32(n["depth"].max()),
    }


if __name__ == "__main__":
    models = pickle.load(open(sys.argv[1], "rb"))
    kept = {
        f"{name}.{k}": v
        for name, m in zip(("first", "second"), models)
        for k, v in arrays(m).items()
    }
    np.savez_compressed(sys.argv[2], **kept)

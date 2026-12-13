import argparse
import os
import tempfile
from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ai.train import KEYS, read_samples
from gateway.detector import window_features

WINDOW_SIZE = 5


def windows(path):
    samples = read_samples(path)
    if len(samples) < WINDOW_SIZE:
        raise ValueError(f"Not enough samples in {path}")
    return np.array([
        window_features(samples[i:i + WINDOW_SIZE])
        for i in range(0, len(samples) - WINDOW_SIZE + 1, WINDOW_SIZE)
    ])


def main():
    parser = argparse.ArgumentParser(description="Train from separate normal and tap sessions")
    parser.add_argument("--normal", nargs="+", required=True)
    parser.add_argument("--tap", nargs="+", required=True)
    parser.add_argument("--output", default="ai/model.joblib")
    args = parser.parse_args()

    normal = [windows(path) for path in args.normal]
    tap = [windows(path) for path in args.tap]
    features = np.concatenate(normal + tap)
    labels = [0] * sum(map(len, normal)) + [1] * sum(map(len, tap))
    model = make_pipeline(StandardScaler(), LogisticRegression())
    model.fit(features, labels)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".joblib", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        joblib.dump({"model": model, "keys": KEYS, "window_size": WINDOW_SIZE}, temporary)
        os.replace(temporary, output)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(f"Trained on {len(normal)} normal and {len(tap)} tap sessions")
    print(f"Saved model to {output}")


if __name__ == "__main__":
    main()

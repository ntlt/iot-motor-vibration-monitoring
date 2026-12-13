import argparse
import csv
from pathlib import Path
import joblib
import numpy as np
from sklearn.ensemble import IsolationForest

KEYS = ('AccelXAxis', 'AccelYAxis', 'AccelZAxis', 'GyroXAxis', 'GyroYAxis', 'GyroZAxis')

def read_samples(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not set(KEYS).issubset(reader.fieldnames):
            raise ValueError('CSV is missing required MPU6050 columns')
        rows = [[float(row[k]) for k in KEYS] for row in reader]
    values = np.asarray(rows, dtype=float)
    if len(values) == 0 or not np.isfinite(values).all():
        raise ValueError('CSV must contain finite numeric values')
    return values

def train_windows(normal, tapped):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from gateway.detector import window_features

    size = 5

    def windows(samples):
        return np.array([window_features(samples[i:i + size])
                         for i in range(0, len(samples) - size + 1, size)])

    normal, tapped = windows(normal), windows(tapped)
    if min(len(normal), len(tapped)) < 10:
        raise ValueError('Collect at least 50 samples per condition')
    n, t = len(normal) * 2 // 3, len(tapped) * 2 // 3
    model = make_pipeline(StandardScaler(), LogisticRegression())
    model.fit(np.vstack((normal[:n], tapped[:t])), [0] * n + [1] * t)
    for label, test in [('Normal false alarms', normal[n:]), ('Tap windows flagged', tapped[t:])]:
        print(f'{label}: {int(model.predict(test).sum())}/{len(test)}')
    return {'model': model, 'keys': KEYS, 'window_size': size}


def main():
    parser = argparse.ArgumentParser(description='Train a baseline Isolation Forest with normal MPU6050 data.')
    parser.add_argument('--normal', required=True)
    parser.add_argument('--abnormal', help='Optional separate abnormal samples for evaluation')
    parser.add_argument('--output', default='ai/model.joblib')
    parser.add_argument('--windowed', action='store_true', help='Train on normal and tap windows using python -m ai.train')
    args = parser.parse_args()
    if args.windowed and not args.abnormal:
        parser.error('--windowed requires --abnormal')
    normal = read_samples(args.normal)
    if args.windowed:
        bundle = train_windows(normal, read_samples(args.abnormal))
    else:
        if len(normal) < 100:
            raise ValueError('Collect at least 100 normal samples first')
        split = int(len(normal) * 0.8)
        model = IsolationForest(n_estimators=100, contamination=0.05, random_state=42, n_jobs=1)
        model.fit(normal[:split])
        print('Normal training samples:', split)
        print('Normal held-out false-positive rate: {:.1%}'.format((model.predict(normal[split:]) == -1).mean()))
        if args.abnormal:
            abnormal = read_samples(args.abnormal)
            print('Abnormal test detection rate: {:.1%} ({} samples)'.format((model.predict(abnormal) == -1).mean(), len(abnormal)))
        else:
            print('No abnormal test set supplied; detection accuracy not yet evaluated.')
        bundle = {'model': model, 'keys': KEYS}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, output)
    print('Saved model:', output)

if __name__ == '__main__': main()

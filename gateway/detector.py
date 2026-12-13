from pathlib import Path
import time
import numpy as np
import joblib

KEYS = ('AccelXAxis', 'AccelYAxis', 'AccelZAxis', 'GyroXAxis', 'GyroYAxis', 'GyroZAxis')
MODEL = Path(__file__).resolve().parent.parent / 'ai' / 'model.joblib'
_model = None
_modified = None
_window_size = 1
_samples = []
_previous_sample = None
_flagged_windows = 0
_normal_windows = 0
_anomaly = False


def window_features(samples):
    return np.log1p(np.std(samples, axis=0))


def reset():
    global _previous_sample, _flagged_windows, _normal_windows, _anomaly
    _flagged_windows = 0
    _normal_windows = 0
    _anomaly = False
    _samples.clear()
    _previous_sample = None

def detect(sample):
    global _model, _modified, _window_size, _previous_sample, _flagged_windows, _normal_windows, _anomaly
    if not MODEL.exists():
        return None
    modified = MODEL.stat().st_mtime_ns
    if _model is None or modified != _modified:
        bundle = joblib.load(MODEL)  # Only load the model trained locally by ai/train.py.
        if tuple(bundle.get('keys', ())) != KEYS:
            raise ValueError('Model features do not match the MPU6050 data')
        _model = bundle['model']
        _window_size = bundle.get('window_size', 1)
        reset()
        _modified = modified
    values = [float(sample[k]) for k in KEYS]
    if _window_size > 1:
        now = time.monotonic()
        if _previous_sample is not None and now - _previous_sample > 2.5:
            reset()
        _previous_sample = now
        _samples.append(values)
        if len(_samples) < _window_size:
            return None
        x = [window_features(_samples)]
        _samples.pop(0)
        score = float(_model.decision_function(x)[0])
        flagged = bool(_model.predict(x)[0] == 1)
        _flagged_windows = _flagged_windows + 1 if flagged else 0
        _normal_windows = 0 if flagged else _normal_windows + 1
        if _flagged_windows >= 5:
            _anomaly = True
        elif _normal_windows >= 3:
            _anomaly = False
        return {'anomaly': _anomaly, 'anomalyScore': score}
    x = [values]
    return {'anomaly': bool(_model.predict(x)[0] == -1), 'anomalyScore': float(-_model.decision_function(x)[0])}

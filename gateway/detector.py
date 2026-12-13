from pathlib import Path
import joblib

KEYS = ('AccelXAxis', 'AccelYAxis', 'AccelZAxis', 'GyroXAxis', 'GyroYAxis', 'GyroZAxis')
MODEL = Path(__file__).resolve().parent.parent / 'ai' / 'model.joblib'
_model = None
_modified = None

def detect(sample):
    global _model, _modified
    if not MODEL.exists():
        return None
    modified = MODEL.stat().st_mtime_ns
    if _model is None or modified != _modified:
        bundle = joblib.load(MODEL)  # Only load the model trained locally by ai/train.py.
        if tuple(bundle.get('keys', ())) != KEYS:
            raise ValueError('Model features do not match the MPU6050 data')
        _model = bundle['model']
        _modified = modified
    x = [[float(sample[k]) for k in KEYS]]
    return {'anomaly': bool(_model.predict(x)[0] == -1), 'anomalyScore': float(-_model.decision_function(x)[0])}

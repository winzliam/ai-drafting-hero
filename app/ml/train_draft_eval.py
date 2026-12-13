"""Train the draft evaluator (which finished draft looks slightly better) and save app/models/draft_eval.json.

    python app/ml/train_draft_eval.py
Uses global-ban matches with full drafts; statistics come from earlier dates only (train-mode FeatureBuilder).
Reports a walk-forward check (fit on the past, predict the next block) before fitting on every match.
"""
import datetime
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from sklearn.metrics import log_loss, roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
from features import ROOT, Store, FeatureBuilder  # noqa: E402
from draft_eval import FEATURES, diff_features  # noqa: E402

C = 0.05   # strong regularisation: keeps probabilities near 50%, as the data supports
OUT = ROOT / 'app' / 'models' / 'draft_eval.json'


class NonNegLogistic:
    """L2 logistic regression without intercept, every weight >= 0: each factor can only favour the side
    that is better on it (a negative weight here would be noise and would make the explanation absurd)."""

    def fit(self, X, y):
        def loss(w):
            z = X @ w
            ll = np.logaddexp(0, z) - y * z
            return ll.sum() + 0.5 / C * (w @ w), X.T @ (1 / (1 + np.exp(-z)) - y) + w / C
        r = minimize(loss, np.zeros(X.shape[1]), jac=True, method='L-BFGS-B', bounds=[(0, None)] * X.shape[1])
        self.coef_ = r.x[None, :]
        return self

    def predict_proba(self, X):
        p = 1 / (1 + np.exp(-(X @ self.coef_[0])))
        return np.column_stack([1 - p, p])


def fit(X, y):
    """Symmetric fit: every match is used in both side orders, no intercept."""
    Xs = np.vstack([X, -X]); ys = np.concatenate([y, 1 - y])
    return NonNegLogistic().fit(Xs, ys)


def main():
    store = Store()
    fb = FeatureBuilder(store, mode='train', feature_set='v2p')
    X, y = [], []
    for j, m in enumerate(store.M):
        hs = {sd: [h for h, _ in m['picks'][sd]] for sd in ('blue', 'red')}
        if m['mode'] != 'global_ban_pick' or any(len(v) != 5 for v in hs.values()):
            continue
        X.append(diff_features(fb, fb.nprior[j], m['patch'], hs['blue'], hs['red'])); y.append(m['bluewin'])
    X, y = np.array(X), np.array(y)
    scale = X.std(0) + 1e-9
    Xn = X / scale

    start, block = int(len(y) * 0.6), 60
    p = np.full(len(y), np.nan)
    for s in range(start, len(y), block):
        p[s:s + block] = fit(Xn[:s], y[:s]).predict_proba(Xn[s:s + block])[:, 1]
    pe, ye = p[start:], y[start:]
    metrics = dict(n_eval=int(len(ye)), accuracy=float(np.mean((pe > 0.5) == ye)), log_loss=float(log_loss(ye, pe)),
                   auc=float(roc_auc_score(ye, pe)), p_min=float(pe.min()), p_max=float(pe.max()),
                   p_mid80=[float(np.percentile(pe, 10)), float(np.percentile(pe, 90))])
    print(f'walk-forward on {len(ye)} matches: accuracy {metrics["accuracy"]:.1%}, AUC {metrics["auc"]:.3f}, '
          f'log-loss {metrics["log_loss"]:.3f} (coin flip 0.693); blue score range {pe.min():.1%}-{pe.max():.1%}, '
          f'middle 80% {metrics["p_mid80"][0]:.1%}-{metrics["p_mid80"][1]:.1%}')

    mdl = fit(Xn, y)
    info = dict(created_at=datetime.datetime.now().isoformat(timespec='seconds'), n_matches=int(len(y)), C=C,
                features=FEATURES, scale=scale.tolist(), coef=mdl.coef_[0].tolist(), walk_forward=metrics)
    OUT.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding='utf-8')
    print('coef:', {f: round(float(c), 3) for f, c in zip(FEATURES, mdl.coef_[0])})
    print(f'saved {OUT}')


if __name__ == '__main__':
    main()

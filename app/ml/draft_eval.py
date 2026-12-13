"""Draft evaluation: which finished draft looks slightly better (shared by training and the web backend).

A draft alone barely predicts the winner (walk-forward test: ~50-51% accuracy vs 60% for team strength,
see Data/draft_review/win_rate/win_from_draft.log). So the model is a small, heavily regularised logistic
regression on blue-minus-red differences, with every weight >= 0 (each factor can only favour the side
that is better on it): its probabilities stay close to 50% because that is what the
data supports, while still saying which side is slightly ahead.

Symmetric by construction (no intercept, trained on both side orders): equal drafts give exactly 50/50,
and swapping the sides swaps the numbers.
"""
import numpy as np

FEATURES = ['hero_wr', 'hero_wr_patch', 'pick_rate', 'ban_rate', 'pair_wr', 'face_wr']
FEATURE_TH = {
    'hero_wr': 'ฮีโร่มีอัตราชนะในเกมโปรสูงกว่า',
    'hero_wr_patch': 'ฮีโร่มีอัตราชนะในแพตช์นี้สูงกว่า',
    'pick_rate': 'มีตัวเมต้า (ถูกเลือกบ่อยในเกมโปร) มากกว่า',
    'ban_rate': 'มีตัวแรงที่มักโดนแบนมากกว่า',
    'pair_wr': 'คู่ฮีโร่ในทีมเข้ากันกว่า',
    'face_wr': 'ฮีโร่ทำผลงานดีกว่าเมื่อเจอฝั่งตรงข้าม',
}


def side_features(fb, n, patch, own, opp):
    """Mean statistics of one side's heroes (ids) at history length n. Works for 1-5 heroes per side."""
    col = fb.COL
    B, _ = fb.base(n, patch)
    P = fb.patch_stats(n, patch)
    S, SW, F, FW = fb.pairs(n)
    syn = [(SW[a, b] + 1) / (S[a, b] + 2) for a in own for b in own if a < b]
    face = [(FW[a, b] + 1) / (F[a, b] + 2) for a in own for b in opp]
    return np.array([B[own, col['wr']].mean(), P[own, 2].mean(), B[own, col['pr_rec']].mean(), B[own, col['br_rec']].mean(),
                     np.mean(syn) if syn else 0.5, np.mean(face) if face else 0.5])


def diff_features(fb, n, patch, blue, red):
    return side_features(fb, n, patch, blue, red) - side_features(fb, n, patch, red, blue)


def evaluate(params, fb, n, patch, blue, red):
    """params: dict loaded from app/models/draft_eval.json. Returns blue / red scores (0-1) and the main factors."""
    x = diff_features(fb, n, patch, blue, red) / np.array(params['scale'])
    w = np.array(params['coef'])
    z = float(x @ w)
    p = 1 / (1 + np.exp(-z))
    contrib = x * w   # >0 favours blue
    order = np.argsort(-np.abs(contrib))
    factors = [dict(feature=FEATURES[i], text=FEATURE_TH[FEATURES[i]], favours='blue' if contrib[i] > 0 else 'red',
                    weight=round(float(abs(contrib[i])), 4)) for i in order if abs(contrib[i]) > 1e-4][:3]
    return dict(blue=round(p, 4), red=round(1 - p, 4), factors=factors)

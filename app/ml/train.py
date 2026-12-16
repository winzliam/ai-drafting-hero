"""Train the pick and ban rankers (feature set v2 by default) and save them as a model version.

    python app/ml/train.py                      # evaluate on AIC, then train the final model on all matches
    python app/ml/train.py --version v2-test    # choose the folder name under app/models/
    python app/ml/train.py --feature-set v2u --version v2u-test --no-current   # experiment, web keeps its model

Steps for each of pick / ban:
  1. evaluation: fit on matches before AIC (last 12% of them for early stopping), report on AIC (never fitted on)
  2. final: fit on ALL matches, including AIC, with the number of trees found in step 1
The final models are written to app/models/<version>/ and app/models/current.txt points to that folder.
"""
import argparse
import datetime
import json
import sys
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from features import TL, ROOT, Store, FeatureBuilder  # noqa: E402

MODELS = ROOT / 'app' / 'models'
PARAMS = dict(objective='lambdarank', learning_rate=0.05, num_leaves=15, min_child_samples=30, subsample=0.8, subsample_freq=1,
              colsample_bytree=0.8, random_state=0, verbose=-1, n_jobs=4)
NEG = 30   # negatives sampled per training query


def build_queries(fb, js, kind, sample, rng):
    """One query per draft slot of this kind (global ban pick games only). Returns X, y, group sizes, meta."""
    M = fb.s.M
    X, Y, G, meta = [], [], [], []
    for j in js:
        m = M[j]
        if m['mode'] != 'global_ban_pick':
            continue
        ctx = fb.context_for_match(j)
        for (side, kd, n), t in TL.items():
            if kd != kind:
                continue
            other = 'red' if side == 'blue' else 'blue'
            tgt = m['picks'][side][n - 1][0] if kind == 'pick' else m['banord'][side][n - 1]
            if tgt is None:
                continue
            vb, vis = fb.visible(t, m['banord'], m['picks'])
            vo, vp = vis[side], vis[other]
            cand = fb.candidates(vb, vo, vp)
            if tgt not in cand:
                continue
            if sample and len(cand) > sample + 1:
                neg = rng.choice(cand[cand != tgt], sample, replace=False)
                cand = np.concatenate([[tgt], neg]); rng.shuffle(cand)
            X.append(fb.event_matrix(ctx, side, t, vb, vo, vp, cand))
            Y.append((cand == tgt).astype(int)); G.append(len(cand)); meta.append((j, side, t, cand.copy(), tgt))
    return np.vstack(X), np.concatenate(Y), G, meta


def ranks(score, y, G):
    out, p = [], 0
    for g in G:
        s = score[p:p + g]; t = y[p:p + g].argmax()
        out.append(int((s > s[t]).sum()) + 1); p += g
    return np.array(out)


def summary(r):
    return dict(queries=int(len(r)), top1=float(np.mean(r <= 1)), top5=float(np.mean(r <= 5)), top10=float(np.mean(r <= 10)),
                mrr=float(np.mean(1 / r)), median_rank=float(np.median(r)))


def lane_baseline(X, y, G, COL):
    """Pick baseline: recent pick rate x how often the hero plays the lanes the team still has open, without heroes the
    team already used in the series. Many heroes score 0, so hits are the expected value with ties broken at random."""
    score = X[:, COL['pr_rec']].astype(float) * X[:, COL['role_fit_own']]
    score[X[:, COL['used_my_team']] > 0] = -1
    hits, p = [], 0
    for g in G:
        s = score[p:p + g]; t = s[y[p:p + g].argmax()]
        above, tied = (s > t).sum(), (s == t).sum()
        hits.append([np.clip((k - above) / tied, 0, 1) for k in (1, 5, 10)]); p += g
    top1, top5, top10 = np.mean(hits, axis=0)
    return dict(queries=len(G), top1=float(top1), top5=float(top5), top10=float(top10))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--feature-set', default='v2', choices=FeatureBuilder.FEATURE_SETS)
    ap.add_argument('--version', default=None, help='folder name under app/models/ (default <feature-set>-<date>)')
    ap.add_argument('--no-current', action='store_true', help='do not point app/models/current.txt at the new model')
    ap.add_argument('--seed', type=int, default=0, help='random seed (negative sampling + LightGBM); 0 = the original runs')
    args = ap.parse_args()
    PARAMS['random_state'] = args.seed
    args.version = args.version or f'{args.feature_set}-' + datetime.date.today().strftime('%Y%m%d')
    t0 = time.time()
    store = Store()
    fb = FeatureBuilder(store, mode='train', feature_set=args.feature_set)
    M = store.M
    nontest = [j for j in range(len(M)) if not M[j]['test']]
    test = [j for j in range(len(M)) if M[j]['test']]
    cut = int(len(nontest) * 0.88)
    tr_j, va_j = nontest[:cut], nontest[cut:]
    alljs = list(range(len(M)))
    out = MODELS / args.version
    out.mkdir(parents=True, exist_ok=True)
    info = dict(version=args.version, feature_set=args.feature_set, created_at=datetime.datetime.now().isoformat(timespec='seconds'),
                n_matches=len(M), n_aic=len(test), last_match_date=M[-1]['date'], latest_patch=max(store.patches),
                params=PARAMS, negatives_per_query=NEG, features=fb.FN, heroes=store.H, models={})
    for kind in ('pick', 'ban'):
        rng = np.random.default_rng(args.seed)
        Xtr, ytr, Gtr, _ = build_queries(fb, tr_j, kind, NEG, rng)
        Xva, yva, Gva, _ = build_queries(fb, va_j, kind, 0, rng)
        Xte, yte, Gte, _ = build_queries(fb, test, kind, 0, rng)
        mdl = lgb.LGBMRanker(n_estimators=600, **PARAMS)
        mdl.fit(Xtr, ytr, group=Gtr, eval_set=[(Xva, yva)], eval_group=[Gva], eval_at=[10], callbacks=[lgb.early_stopping(40, verbose=False)])
        bi = mdl.best_iteration_ or 100
        n_trees = max(int(bi * 1.1), 30)
        Xnt, ynt, Gnt, _ = build_queries(fb, nontest, kind, NEG, rng)
        ev = lgb.LGBMRanker(n_estimators=n_trees, **PARAMS).fit(Xnt, ynt, group=Gnt)
        rr = np.random.default_rng(args.seed + 1)
        metrics = {
            'aic_model': summary(ranks(ev.predict(Xte), yte, Gte)),
            'aic_baseline_recent_pick_rate': summary(ranks(Xte[:, fb.COL['pr_rec']], yte, Gte)),
            'aic_baseline_recent_ban_rate': summary(ranks(Xte[:, fb.COL['br_rec']], yte, Gte)),
            'aic_random': summary(ranks(rr.random(len(yte)), yte, Gte)),
            'validate_model': summary(ranks(mdl.predict(Xva), yva, Gva)),
        }
        if kind == 'pick':
            metrics['aic_baseline_open_lanes'] = lane_baseline(Xte, yte, Gte, fb.COL)
        # final model: every match, AIC included
        Xall, yall, Gall, _ = build_queries(fb, alljs, kind, NEG, rng)
        fin = lgb.LGBMRanker(n_estimators=n_trees, **PARAMS).fit(Xall, yall, group=Gall)
        fin.booster_.save_model(str(out / f'{kind}_model.txt'))
        info['models'][kind] = dict(file=f'{kind}_model.txt', n_trees=n_trees, train_queries_final=len(Gall), eval=metrics)
        a = metrics['aic_model']; b = metrics['aic_baseline_recent_pick_rate' if kind == 'pick' else 'aic_baseline_recent_ban_rate']
        print(f'{kind}: trees {n_trees} | AIC top-1 {a["top1"]:.1%} top-5 {a["top5"]:.1%} top-10 {a["top10"]:.1%} MRR {a["mrr"]:.3f} '
              f'| baseline top-10 {b["top10"]:.1%} | final model fitted on {len(Gall)} queries')
        if kind == 'pick':
            c = metrics['aic_baseline_open_lanes']
            print(f'      open-lane baseline: top-1 {c["top1"]:.1%} top-5 {c["top5"]:.1%} top-10 {c["top10"]:.1%}')
    (out / 'model_info.json').write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding='utf-8')
    if args.no_current:
        print(f'saved {out}; current.txt unchanged ({time.time() - t0:.0f} s)')
    else:
        (MODELS / 'current.txt').write_text(args.version, encoding='utf-8')
        print(f'saved {out} and set it as current ({time.time() - t0:.0f} s)')


if __name__ == '__main__':
    main()

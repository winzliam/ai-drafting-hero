"""Draft recommender used by the web API: draft state in, ranked heroes for the next slot out.

Loads the model version named in app/models/current.txt and builds features with app/ml/features.py
in 'live' mode (every match in the database counts as history).
"""
import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'app' / 'ml'))
from features import ROLES, ROLE_NAMES, SLOTS, TL, Store, FeatureBuilder, rid  # noqa: E402
from reasons import explain, unlocked  # noqa: E402
import draft_eval  # noqa: E402

MODELS = ROOT / 'app' / 'models'


# Game rule: one team cannot have both Flowborn heroes (the other team may pick the other one)
FLOWBORN = ('Flowborn(Mage)', 'Flowborn(Carry)')


def flowborn_block(own_heroes):
    """The Flowborn this team may no longer pick, or None."""
    have = [h for h in FLOWBORN if h in own_heroes]
    return FLOWBORN[1 - FLOWBORN.index(have[0])] if have else None


class DraftError(ValueError):
    pass


class Recommender:
    REASONS_TOP = 20   # heroes that get plain-language reasons in a response
    def __init__(self, version=None):
        self.version = version or (MODELS / 'current.txt').read_text(encoding='utf-8').strip()
        folder = MODELS / self.version
        self.info = json.loads((folder / 'model_info.json').read_text(encoding='utf-8'))
        self.store = Store()
        self.fb = FeatureBuilder(self.store, mode='live', feature_set=self.info.get('feature_set', 'v2'))
        if self.info['features'] != self.fb.FN:
            raise RuntimeError(f'model {self.version} was trained with a different feature list than app/ml/features.py')
        self.models = {k: lgb.Booster(model_file=str(folder / v['file'])) for k, v in self.info['models'].items()}
        self.H, self.HI = self.store.H, self.store.HI
        # draft evaluator (app/ml/train_draft_eval.py); needs the patch statistics of feature set v2p
        ev = MODELS / 'draft_eval.json'
        self.draft_eval = json.loads(ev.read_text(encoding='utf-8')) if ev.exists() and self.fb.feature_set in ('v2p', 'v2x') else None

    # ---------- helpers for the UI
    LANE_SHARE, LANE_MIN_GAMES = 0.15, 10

    def meta(self):
        s = self.store
        bm, rs = self.fb.base(self.fb.N, max(s.patches))
        main_lane = {h: ROLE_NAMES[int(np.argmax(rs[i]))] if rs[i].sum() else (s.db_roles[h][0] if s.db_roles[h] else None) for i, h in enumerate(s.H)}
        # lane tabs on the web: every lane pros play the hero in >= LANE_SHARE of games;
        # heroes with fewer than LANE_MIN_GAMES pro picks: the lanes in the hero database only (too few games to trust);
        # extra lanes the user asked for are listed in Data/hero_lane_tabs.json
        picks = bm[:, 5]
        extra_f = ROOT / 'Data' / 'hero_lane_tabs.json'
        extra = json.loads(extra_f.read_text(encoding='utf-8')).get('add', {}) if extra_f.exists() else {}
        lanes = {}
        for i, h in enumerate(s.H):
            if picks[i] < self.LANE_MIN_GAMES and s.db_roles[h]:
                ls = list(s.db_roles[h])
            else:
                ls = [main_lane[h]] if main_lane[h] else []
                ls += [ROLE_NAMES[k] for k in range(5) if rs[i][k] >= self.LANE_SHARE]
            ls += extra.get(h, [])
            lanes[h] = [r for r in ROLE_NAMES if r in ls]
        # model details (version, accuracy, tree counts) are kept private: they stay in app/models/*/model_info.json
        return dict(heroes=s.H, db_roles=s.db_roles, main_lane=main_lane, lanes=lanes, teams=s.teams, patches=s.patches,
                    default_patch=max(s.patches), roles=ROLE_NAMES, slots=[dict(slot=TL[k], side=k[0], action=k[1], n=k[2]) for k in SLOTS],
                    last_match_date=self.info['last_match_date'])

    def guess_role(self, hero, taken_roles, patch):
        """Most likely free lane for a hero: its past lane shares, with hero_database lanes as a tie-break."""
        _, rs = self.fb.base(self.fb.N, patch)
        i = self.HI[hero]
        score = rs[i] + 0.01 * np.array([1.0 if any(rid(r) == k for r in self.store.db_roles[hero]) else 0.0 for k in range(5)])
        for r in taken_roles:
            score[r] = -1
        return ROLE_NAMES[int(np.argmax(score))]

    # ---------- main entry
    def rule_check(self, own, cand, patch):
        """User's draft rules for a pick (no game data can teach these, the pairs never happened):
        Rouie (mid) goes with a tank/initiator roam (tag frontline_roam), so a team with Rouie and a soft roam
        (e.g. Dolia) is marked. Returns {candidate index: warning text}."""
        out = {}
        R, FR, ROAM = self.HI.get('Rouie'), self.store.SP.get('frontline_roam'), rid('Roaming')
        if R is None or FR is None or not FR.any():
            return out
        heroes = {h for h, _ in own}
        roam = next((h for h, r in own if r == ROAM), None)
        taken = {r for _, r in own}
        for i, h in enumerate(cand):
            h = int(h)
            if R not in heroes and h != R:
                continue
            rm = roam
            if rm is None and h != R and ROAM not in taken and rid(self.guess_role(self.H[h], taken, patch)) == ROAM:
                rm = h
            if rm is None or rm == R or FR[rm]:
                continue
            out[i] = (f'Rouie มักเล่นกับโรมสายแทงค์หรือตัวเปิด แต่โรมของทีมคือ {self.H[rm]}' if h == R
                      else f'ทีมมี Rouie แล้ว โรมควรเป็นสายแทงค์หรือตัวเปิด')
        return out

    def parse_state(self, st):
        patch = st.get('patch') or max(self.store.patches)
        if patch not in self.store.patches:
            raise DraftError(f'unknown patch {patch}')
        bans = {sd: [] for sd in ('blue', 'red')}
        picks = {sd: [] for sd in ('blue', 'red')}
        seen = set()
        for sd in ('blue', 'red'):
            for h in st.get('bans', {}).get(sd, []):
                if h in (None, '', '-'):
                    bans[sd].append(None); continue
                if h not in self.HI: raise DraftError(f'unknown hero {h}')
                if h in seen: raise DraftError(f'{h} is used twice')
                seen.add(h); bans[sd].append(self.HI[h])
            taken = set()
            for p in st.get('picks', {}).get(sd, []):
                h = p['hero'] if isinstance(p, dict) else p
                if h not in self.HI: raise DraftError(f'unknown hero {h}')
                if h in seen: raise DraftError(f'{h} is used twice')
                role = (p.get('role') if isinstance(p, dict) else None) or self.guess_role(h, taken, patch)
                r = rid(role)
                if r in taken: raise DraftError(f'{sd} already has a {ROLE_NAMES[r]} hero')
                taken.add(r); seen.add(h); picks[sd].append((self.HI[h], r))
            if all(self.HI[f] in [h for h, _ in picks[sd]] for f in FLOWBORN):
                raise DraftError(f'{sd} cannot pick both Flowborn heroes')
            if len(bans[sd]) > 4 or len(picks[sd]) > 5: raise DraftError('too many bans or picks')
        for key in ('used_blue', 'used_red'):
            for h in st.get(key, []):
                if h not in self.HI: raise DraftError(f'unknown hero {h}')
        return patch, bans, picks

    def next_slot(self, bans, picks):
        for (sd, ac, n) in SLOTS:
            have = len(bans[sd]) if ac == 'ban' else len(picks[sd])
            if have < n:
                return TL[(sd, ac, n)], sd, ac, n
        return None

    PATCH_SHRINK = 15   # patch rates count fully only after many games: weight = games / (games + PATCH_SHRINK)

    RULE_PENALTY = 2.5   # score taken off a pick that breaks one of the user's draft rules (2.5: drops it out of the top 10)

    def recommend(self, st, top=10, patch_weight=0.0, rules=False):
        """patch_weight > 0: rank by model score + patch_weight * (this patch's pick rate, or ban rate for bans),
        shrunk while the patch has few games. Used by the web draft so the AI and hints follow the current meta."""
        patch, bans, picks = self.parse_state(st)
        # slots must be filled in the official order
        nxt = self.next_slot(bans, picks)
        filled = {TL[k] for k in SLOTS if (len(bans[k[0]]) if k[1] == 'ban' else len(picks[k[0]])) >= k[2]}
        if nxt and any(t > nxt[0] for t in filled):
            raise DraftError(f'slot {nxt[0]} is still empty but a later slot is filled')
        state_out = dict(patch=patch, bans={sd: [self.H[h] if h is not None else None for h in bans[sd]] for sd in bans},
                         picks={sd: [dict(hero=self.H[h], role=ROLE_NAMES[r]) for h, r in picks[sd]] for sd in picks})
        if nxt is None:
            out = dict(done=True, state=state_out, recommendations=[])
            if self.draft_eval:
                out['evaluation'] = draft_eval.evaluate(self.draft_eval, self.fb, self.fb.N, patch,
                                                        [h for h, _ in picks['blue']], [h for h, _ in picks['red']])
            return out
        slot, side, action, n = nxt
        other = 'red' if side == 'blue' else 'blue'
        ctx = self.fb.context_live(patch, st.get('blue_team') or None, st.get('red_team') or None, int(st.get('game_no') or 1),
                                   st.get('used_blue', []), st.get('used_red', []))
        vb, vis = self.fb.visible(slot, bans, picks)
        vo, vp = vis[side], vis[other]
        cand = self.fb.candidates(vb, vo, vp)
        X = self.fb.event_matrix(ctx, side, slot, vb, vo, vp, cand)
        model_score = self.models[action].predict(X)
        score = model_score
        if patch_weight and 'pr_patch' in self.fb.COL:
            col = self.fb.COL['pr_patch' if action == 'pick' else 'br_patch']
            pg = X[:, self.fb.COL['patch_games']]
            score = model_score + patch_weight * X[:, col] * pg / (pg + self.PATCH_SHRINK)
        rule_warn = {}
        if rules and action == 'pick':
            rule_warn = self.rule_check(vo, cand, patch)
            for i, txt in rule_warn.items():
                score = score.copy() if score is model_score else score
                score[i] -= self.RULE_PENALTY
        order = np.argsort(-score)
        block = flowborn_block([self.H[h] for h, _ in picks[side]]) if action == 'pick' else None
        if block:      # this team already has the other Flowborn
            order = order[cand[order] != self.HI[block]]
        um = ctx['used'][side][0]
        C_ = self.fb.COL
        # inputs for the plain-language reasons (computed for the first REASONS_TOP heroes only)
        ho, hp = [h for h, _ in vo], [h for h, _ in vp]
        own_free, opp_free = np.ones(5), np.ones(5)
        for _, r in vo: own_free[r] = 0
        for _, r in vp: opp_free[r] = 0
        _, rs = self.fb.base(ctx['n'], patch)
        pairs = self.fb.pairs(ctx['n'])
        names = {'blue': st.get('blue_team') or None, 'red': st.get('red_team') or None}
        rec = []
        for k, i in enumerate(order[:top]):
            h = int(cand[i])
            item = dict(hero=self.H[h], score=round(float(score[i]), 3), model_score=round(float(model_score[i]), 3), recent_pick_rate=round(float(X[i, C_['pr_rec']]), 3),
                        recent_ban_rate=round(float(X[i, C_['br_rec']]), 3), lane_fit=round(float(X[i, C_['role_fit_own']]), 2),
                        team_pick_rate=round(float(X[i, C_['tm_pick_rate']]), 3), used_by_team_earlier=bool(um[h]))
            if k < self.REASONS_TOP:
                item['reasons'] = explain(action=action, x=X[i], col=C_, h=h, H=self.H, ho=ho, hp=hp, own_free=own_free, opp_free=opp_free,
                                          rs=rs, pairs=pairs, team_name=names[side], opp_name=names[other], team_stats=ctx['team'][side],
                                          opp_stats=ctx['team'][other], ult=self.store.ULT, dolia=self.store.DOLIA,
                                          block=self.store.BLOCK, proj=self.store.PROJ,
                                          anti_fast=self.store.SP['anti_fast_attacker'], fast=self.store.SP['fast_attacker'])
            if i in rule_warn:
                item['reasons'] = [dict(type='warn', text=rule_warn[i])] + item.get('reasons', [])
            rec.append(item)
        # "freed by bans": open heroes that usually lose to a hero that is now banned
        banned = [h for sd in ('blue', 'red') for h in bans[sd] if h is not None]
        pr_rec = self.fb.base(ctx['n'], patch)[0][:, C_['pr_rec']]
        unl = unlocked(banned=banned, cand=[int(h) for h in cand if not um[h]], H=self.H, pairs=pairs, pick_rate=pr_rec)   # skip heroes this team already used in the series
        if action == 'pick':
            freed = {u['hero']: u['by'][0] for u in unl}
            for item in rec:
                b = freed.get(item['hero'])
                if b and 'reasons' in item:
                    txt = f"หลุดแบน: ปกติเจอ {b['hero']} แล้วแพ้บ่อย ({b['games']} เกม ชนะ {round(100 * b['win_rate'])}%) แต่ {b['hero']} ถูกแบนแล้ว"
                    rs_ = item['reasons']; k = sum(1 for y in rs_ if y['type'] == 'warn')
                    item['reasons'] = (rs_[:k] + [dict(type='plus', text=txt)] + rs_[k:])[:max(len(rs_), 4)]
        return dict(done=False, slot=slot, side=side, action=action, n=n, state=state_out, recommendations=rec, unlocked=unl)


if __name__ == '__main__':
    # quick check: recommend the first ban and the first pick of an empty draft
    r = Recommender()
    print('model', r.version)
    out = r.recommend(dict(blue_team='bmg', red_team='gam'))
    print('slot', out['slot'], out['side'], out['action'], [x['hero'] for x in out['recommendations']])
    top4 = [x['hero'] for x in out['recommendations'][:4]]
    st = dict(blue_team='bmg', red_team='gam', bans={'blue': [top4[0], top4[2]], 'red': [top4[1], top4[3]]})
    out = r.recommend(st)
    print('slot', out['slot'], out['side'], out['action'], [x['hero'] for x in out['recommendations']])

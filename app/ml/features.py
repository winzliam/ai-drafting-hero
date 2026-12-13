"""Feature builder shared by training (ml/train.py) and the web backend.

Feature set "v2" (default) from the experiments in Data/draft_review/model/train_models_v2.py:
hero popularity / ban rate / win rate (prior matches only), lane fit, user tags, patch history,
series history (global ban pick), team style, hero-pair co-pick and head-to-head (all lanes together).
Feature set "v2u" = v2 + 5 Dolia / valuable-ult features (user tag ult_value in Data/hero_tags.csv).
Feature set "v2p" = v2u + current-patch rates and time-decayed pick / ban rates.
Feature set "v2x" = v2p + counter-pair matchups from user tags (projectile deflect, fast-attacker counter).

Two modes:
  mode='train' keeps a snapshot of every statistic before each match, so a match only sees earlier dates.
  mode='live'  keeps only the totals over all matches, for recommending in a new draft.
"""
import bisect
import collections as C
import json
import sqlite3
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / 'app' / 'database' / 'drafting.db'

ROLES = ['Dark', 'Jungle', 'Mid', 'Abyssal', 'Roaming']
ROLE_NAMES = ['Dark Slayer Lane', 'Jungle', 'Mid Lane', 'Abyssal Dragon Lane', 'Roaming']
PC = ['cum_buff', 'cum_nerf', 'cum_adjust', 'cum_rework', 'net_score', 'changed_this_patch', 'patches_since_change', 'released_in_2026']
CHANGE_CODE = {'': 0, None: 0, 'BUFF': 1, 'NERF': 2, 'ADJUST': 3, 'REWORK': 4, 'NEW': 5}
REC = 150   # "recent" window, in matches

# official Global Ban Pick order: (side, action, n-th of that team) -> slot 1..18
TL = {('blue', 'ban', 1): 1, ('red', 'ban', 1): 2, ('blue', 'ban', 2): 3, ('red', 'ban', 2): 4, ('blue', 'pick', 1): 5, ('red', 'pick', 1): 6,
      ('red', 'pick', 2): 7, ('blue', 'pick', 2): 8, ('blue', 'pick', 3): 9, ('red', 'pick', 3): 10, ('red', 'ban', 3): 11, ('blue', 'ban', 3): 12,
      ('red', 'ban', 4): 13, ('blue', 'ban', 4): 14, ('red', 'pick', 4): 15, ('blue', 'pick', 4): 16, ('blue', 'pick', 5): 17, ('red', 'pick', 5): 18}
SLOTS = sorted(TL, key=TL.get)   # list of (side, action, n) in draft order


def rid(role):
    return ROLES.index(role.split()[0])


class Store:
    """Everything loaded from the SQLite database, in the shapes the features need."""

    def __init__(self, db_path=DB_PATH):
        con = sqlite3.connect(db_path)
        self.H = [r[0] for r in con.execute('SELECT name FROM heroes ORDER BY hero_id')]
        self.HI = {h: i for i, h in enumerate(self.H)}
        self.NH = len(self.H)
        self.db_roles = {r[0]: json.loads(r[1]) for r in con.execute('SELECT name, db_roles FROM heroes')}
        self.TC = json.loads(con.execute("SELECT value FROM meta WHERE key='tag_columns'").fetchone()[0])
        self.T = np.zeros((self.NH, len(self.TC)), np.float32)
        cols = ','.join(f'"{c}"' for c in self.TC)
        for r in con.execute(f'SELECT hero, {cols} FROM hero_tags'):
            self.T[self.HI[r[0]]] = r[1:]
        # ult_value: the hero's ult is worth a Dolia skill reset (user tag, used by feature set v2u only)
        special = con.execute("SELECT value FROM meta WHERE key='special_tag_columns'").fetchone()
        self.ULT = np.zeros(self.NH, np.float32)
        if special and 'ult_value' in json.loads(special[0]):
            for h, v in con.execute('SELECT hero, ult_value FROM hero_tags'):
                self.ULT[self.HI[h]] = v
        self.DOLIA = self.HI.get('Dolia')
        # counter-pair tags (user, used by feature set v2x): SP[tag] = 0/1 per hero
        #   blocks_projectile counters projectile_reliant; anti_fast_attacker counters fast_attacker
        self.SP = {}
        names = json.loads(special[0]) if special else []
        for tag in ('blocks_projectile', 'projectile_reliant', 'anti_fast_attacker', 'fast_attacker', 'frontline_roam'):   # frontline_roam: web rule only, not a feature
            self.SP[tag] = np.zeros(self.NH, np.float32)
            if tag in names:
                for h, v in con.execute(f'SELECT hero, "{tag}" FROM hero_tags'):
                    self.SP[tag][self.HI[h]] = v
        self.BLOCK, self.PROJ = self.SP['blocks_projectile'], self.SP['projectile_reliant']
        self.pat = {}
        for r in con.execute(f'SELECT patch, hero, {",".join(PC)} FROM patch_cumulative'):
            if r[1] in self.HI:
                vals = []
                for c, v in zip(PC, r[2:]):
                    vals.append(CHANGE_CODE[v] if c == 'changed_this_patch' else (np.nan if v is None else float(v)))
                self.pat[(r[0], r[1])] = vals
        self.patches = sorted({p for p, _ in self.pat})
        acts = C.defaultdict(list)
        for r in con.execute('SELECT match_id, side, action, order_no, hero, role FROM draft_actions'):
            acts[r[0]].append(r[1:])
        M = []
        for r in con.execute('SELECT match_id, tournament, stage, week, day, team1, team2, game, winner, blue_team, red_team, '
                             'draft_mode, date_key, patch, is_aic FROM matches'):
            fn, tour, stage, week, day, t1, t2, game, winner, blue, red, mode, date, patch, aic = r
            a = acts[fn]
            picks = {s: [(self.HI[h], rid(ro)) for _, h, ro in sorted((o, h, ro) for sd, ac, o, h, ro in a if sd == s and ac == 'pick')] for s in ('blue', 'red')}
            banord = {s: [(self.HI[h] if h else None) for _, h in sorted((o, h) for sd, ac, o, h, ro in a if sd == s and ac == 'ban')] for s in ('blue', 'red')}
            bans = [h for s in ('blue', 'red') for h in banord[s] if h is not None]
            M.append(dict(fn=fn, date=date, patch=patch, test=bool(aic), picks=picks, bans=bans, banord=banord,
                          team={'blue': blue, 'red': red}, bluewin=int(winner == blue), game=game, mode=mode,
                          series=(tour, stage, week, day, frozenset((t1, t2)))))
        M.sort(key=lambda m: (m['date'], m['fn']))
        self.M = M
        self.teams = sorted({m['team'][s] for m in M for s in ('blue', 'red')})
        con.close()


class FeatureBuilder:
    FEATURE_SETS = ('v2', 'v2u', 'v2p', 'v2x')
    COUNTER_PAIRS = [('blocks_projectile', 'projectile_reliant'), ('anti_fast_attacker', 'fast_attacker')]   # v2x
    HALF_LIFE = 75   # v2p: decayed pick / ban rate halves its weight every 75 matches

    def __init__(self, store, mode='train', feature_set='v2'):
        assert mode in ('train', 'live') and feature_set in self.FEATURE_SETS
        self.s, self.mode, self.feature_set = store, mode, feature_set
        s = store
        M, NH, N = s.M, s.NH, len(s.M)
        self.N = N
        dates = [m['date'] for m in M]
        self.nprior = [bisect.bisect_left(dates, m['date']) for m in M]

        Pm = np.zeros((N, NH)); Bm = np.zeros((N, NH)); Wm = np.zeros((N, NH)); Rm = np.zeros((N, NH, 5))
        for j, m in enumerate(M):
            for side in ('blue', 'red'):
                win = (m['bluewin'] == 1) == (side == 'blue')
                for h, r in m['picks'][side]:
                    Pm[j, h] = 1; Rm[j, h, r] = 1; Wm[j, h] = win
            for h in m['bans']: Bm[j, h] = 1
        cs = lambda A: np.concatenate([np.zeros((1,) + A.shape[1:]), np.cumsum(A, 0)])
        self.CP, self.CB, self.CW, self.CR = cs(Pm), cs(Bm), cs(Wm), cs(Rm)

        # v2p: per-patch cumulative stats (matches of a patch before a given index) and time-decayed rates
        self.patch_idx = C.defaultdict(list)
        for j, m in enumerate(M): self.patch_idx[m['patch']].append(j)
        self.patch_cum = {p: (cs(Pm[ix]), cs(Bm[ix]), cs(Wm[ix])) for p, ix in self.patch_idx.items()}
        a = 0.5 ** (1 / self.HALF_LIFE)
        DP = np.zeros((N + 1, NH)); DB = np.zeros((N + 1, NH)); DZ = np.zeros(N + 1)
        for j in range(N):
            DP[j + 1] = DP[j] * a + Pm[j]; DB[j + 1] = DB[j] * a + Bm[j]; DZ[j + 1] = DZ[j] * a + 1
        self.DP, self.DB, self.DZ = DP, DB, DZ

        # hero pairs: same-team co-picks and head-to-head (counts and wins)
        if mode == 'train':
            S = np.zeros((N + 1, NH, NH), np.float32); SW = np.zeros_like(S); F = np.zeros_like(S); FW = np.zeros_like(S)
            row = lambda j: j + 1
        else:
            S = np.zeros((1, NH, NH), np.float32); SW = np.zeros_like(S); F = np.zeros_like(S); FW = np.zeros_like(S)
            row = lambda j: 0
        for j, m in enumerate(M):
            k = row(j)
            for side in ('blue', 'red'):
                hs = [h for h, _ in m['picks'][side]]; ho = [h for h, _ in m['picks']['red' if side == 'blue' else 'blue']]
                win = float((m['bluewin'] == 1) == (side == 'blue'))
                for a in hs:
                    for b in hs:
                        if a != b: S[k, a, b] += 1; SW[k, a, b] += win
                    for b in ho: F[k, a, b] += 1; FW[k, a, b] += win
        if mode == 'train':
            for A in (S, SW, F, FW): np.cumsum(A, axis=0, out=A)
        self.S, self.SW, self.F, self.FW = S, SW, F, FW

        # team style: picks / bans per team, snapshot before each date
        tpick = C.defaultdict(lambda: np.zeros(NH)); tban = C.defaultdict(lambda: np.zeros(NH)); tgames = C.Counter()
        self.TPK = [None] * N
        j = 0
        while j < N:
            k = j
            while k < N and M[k]['date'] == M[j]['date']: k += 1
            if mode == 'train':
                for q in range(j, k):
                    self.TPK[q] = {sd: (tpick[M[q]['team'][sd]].copy(), tban[M[q]['team'][sd]].copy(), tgames[M[q]['team'][sd]]) for sd in ('blue', 'red')}
            for q in range(j, k):
                for sd in ('blue', 'red'):
                    tm = M[q]['team'][sd]; tgames[tm] += 1
                    for h, _ in M[q]['picks'][sd]: tpick[tm][h] += 1
                    for h in M[q]['banord'][sd]:
                        if h is not None: tban[tm][h] += 1
            j = k
        self.team_final = (tpick, tban, tgames)

        self.ser = C.defaultdict(list)
        for j, m in enumerate(M): self.ser[m['series']].append(j)
        self._base_cache = {}

        TC = s.TC
        self.FN_BASE = ['pr_all', 'pr_rec', 'br_all', 'br_rec', 'wr', 'n_picks'] + [f'rs_{r}' for r in ROLES] + PC + ['t_' + c for c in TC]
        self.FN = self.FN_BASE + ['role_fit_own', 'role_fit_opp', 'used_my_team', 'used_opp_team', 'tm_pick_rate', 'tm_ban_rate', 'opp_pick_rate',
                                  'opp_ban_rate', 'syn_own_mean', 'syn_own_max', 'syn_own_wr', 'face_rate', 'face_wr', 'timeline', 'is_blue', 'game_no',
                                  'n_own', 'n_opp', 'n_bans', 'tm_games', 'opp_games'] + ['own_' + c for c in TC] + ['opp_' + c for c in TC] + \
                  [f'unf_own_{r}' for r in ROLES] + [f'unf_opp_{r}' for r in ROLES]
        if feature_set in ('v2u', 'v2p', 'v2x'):
            # Dolia resets allies' skills, so she is worth more next to heroes with a valuable ult (and vice versa)
            #   ult_value      candidate has a valuable ult
            #   dolia_own_ult  candidate is Dolia: valuable-ult heroes already on my team
            #   ult_own_dolia  candidate has a valuable ult and Dolia is already on my team
            #   dolia_opp_ult / ult_opp_dolia  same, for the opponent's team (matters for bans)
            self.FN = self.FN + ['ult_value', 'dolia_own_ult', 'ult_own_dolia', 'dolia_opp_ult', 'ult_opp_dolia']
        if feature_set in ('v2p', 'v2x'):
            # current patch counts more: rates inside this patch only (before now), and rates with a time decay
            #   pr_patch / br_patch / wr_patch  pick, ban and (smoothed) win rate in this patch
            #   patch_games                     matches already played in this patch (how much to trust the above)
            #   pr_decay / br_decay             pick / ban rate over all history, weight halves every HALF_LIFE matches
            self.FN = self.FN + ['pr_patch', 'br_patch', 'wr_patch', 'patch_games', 'pr_decay', 'br_decay']
        if feature_set == 'v2x':
            # counter pairs from user tags (COUNTER_PAIRS): for each (counter, target) pair, 6 columns
            #   <c> / <t>          the candidate's own tags
            #   <c>_vs_opp         candidate is a counter: targets on the other team
            #   <t>_vs_opp         candidate is a target: counters on the other team
            #   <c>_vs_own / <t>_vs_own   same against my own team (for bans: what the enemy would gain)
            for c, t in self.COUNTER_PAIRS:
                self.FN = self.FN + [c, t, f'{c}_vs_opp', f'{t}_vs_opp', f'{c}_vs_own', f'{t}_vs_own']
        self.COL = {c: i for i, c in enumerate(self.FN)}

    # ---------- per-hero base matrix
    def base(self, n, patch):
        key = (n, patch)
        if key not in self._base_cache:
            s = self.s
            a = max(n, 1); lo = max(0, n - REC); nr = max(n - lo, 1)
            Pa, Pr = self.CP[n], self.CP[n] - self.CP[lo]; Ba, Br = self.CB[n], self.CB[n] - self.CB[lo]
            wr = (self.CW[n] + 2.5) / (Pa + 5)
            rs = self.CR[n] / np.maximum(Pa, 1)[:, None]
            pf = np.array([s.pat.get((patch, h), [np.nan] * 8) for h in s.H])
            self._base_cache[key] = (np.column_stack([Pa / a, Pr / nr, Ba / a, Br / nr, wr, Pa, rs, pf, s.T]), rs)
        return self._base_cache[key]

    def patch_stats(self, n, patch):
        """v2p per-hero columns at history length n for this patch: pr_patch, br_patch, wr_patch, patch_games, pr_decay, br_decay."""
        key = ('patch', n, patch)
        if key not in self._base_cache:
            NH = self.s.NH
            if patch in self.patch_idx:
                k = bisect.bisect_left(self.patch_idx[patch], n)
                P, B, W = (A[k] for A in self.patch_cum[patch])
            else:
                k = 0; P = B = W = np.zeros(NH)
            g = max(k, 1); z = max(self.DZ[n], 1e-9)
            self._base_cache[key] = np.column_stack([P / g, B / g, (W + 2.5) / (P + 5), np.full(NH, k), self.DP[n] / z, self.DB[n] / z])
        return self._base_cache[key]

    def pairs(self, n):
        k = n if self.mode == 'train' else 0
        if self.mode == 'live': assert n == self.N
        return self.S[k], self.SW[k], self.F[k], self.FW[k]

    # ---------- context = everything fixed for one game (before any draft action)
    def context_for_match(self, j):
        """Context of a historical match (training / evaluation): only earlier dates are visible."""
        assert self.mode == 'train'
        m = self.s.M[j]
        used = {sd: self._used_before(j, sd) for sd in ('blue', 'red')}
        return dict(n=self.nprior[j], patch=m['patch'], game=m['game'], team=self.TPK[j], used=used)

    def context_live(self, patch, blue_team=None, red_team=None, game_no=1, used_blue=(), used_red=()):
        """Context for a new draft: all matches in the database are history.
        used_blue / used_red: heroes each team already picked in earlier games of this series."""
        NH, HI = self.s.NH, self.s.HI
        tpick, tban, tgames = self.team_final
        z = np.zeros(NH)
        team = {sd: ((tpick[t].copy() if t in tpick else z.copy()), (tban[t].copy() if t in tban else z.copy()), tgames.get(t, 0))
                for sd, t in (('blue', blue_team), ('red', red_team))}
        ub, ur = np.zeros(NH), np.zeros(NH)
        for h in used_blue: ub[HI[h]] = 1
        for h in used_red: ur[HI[h]] = 1
        return dict(n=self.N, patch=patch, game=game_no, team=team, used={'blue': (ub, ur), 'red': (ur, ub)})

    def _used_before(self, j, side):
        M, NH = self.s.M, self.s.NH
        m = M[j]; mine, theirs = np.zeros(NH), np.zeros(NH)
        for q in self.ser[m['series']]:
            if M[q]['game'] < m['game']:
                for sd in ('blue', 'red'):
                    tgt = mine if M[q]['team'][sd] == m['team'][side] else theirs
                    for h, _ in M[q]['picks'][sd]: tgt[h] = 1
        return mine, theirs

    # ---------- one draft slot
    def visible(self, slot, bans, picks):
        """What has happened before `slot` (1..18). bans/picks: {'blue': [...], 'red': [...]} in team order,
        bans are hero ids or None, picks are (hero id, lane id)."""
        vb, vis = [], {'blue': [], 'red': []}
        for (sd, ac, n), t in TL.items():
            if t >= slot: continue
            if ac == 'ban':
                if n - 1 < len(bans[sd]) and bans[sd][n - 1] is not None: vb.append(bans[sd][n - 1])
            elif n - 1 < len(picks[sd]):
                vis[sd].append(picks[sd][n - 1])
        return vb, vis

    def candidates(self, vb, vo, vp):
        ex = set(vb) | {h for h, _ in vo} | {h for h, _ in vp}
        return np.array([h for h in range(self.s.NH) if h not in ex])

    def event_matrix(self, ctx, side, slot, vb, vo, vp, cand):
        """Feature rows (one per candidate hero) for the team on `side` acting at `slot`."""
        s = self.s; T, TC = s.T, s.TC
        other = 'red' if side == 'blue' else 'blue'
        B, rs = self.base(ctx['n'], ctx['patch'])
        um, uo = ctx['used'][side]
        ho, hp = [h for h, _ in vo], [h for h, _ in vp]
        own_ts = T[ho].sum(0) if ho else np.zeros(len(TC), np.float32)
        opp_ts = T[hp].sum(0) if hp else np.zeros(len(TC), np.float32)
        unf_o, unf_p = np.ones(5), np.ones(5)
        for _, r in vo: unf_o[r] = 0
        for _, r in vp: unf_p[r] = 0
        tp_s, tb_s, g_s = ctx['team'][side]; tp_o, tb_o, g_o = ctx['team'][other]
        nn = ctx['n']; S, SW, F, FW = self.pairs(nn)
        Pa_ = np.maximum(self.CP[nn][cand], 1)[:, None]; L = len(cand)
        if ho:
            sc = S[np.ix_(cand, ho)]; sw = SW[np.ix_(cand, ho)]; sr = sc / Pa_
            f_syn = [sr.mean(1), sr.max(1), ((sw + 1) / (sc + 2)).mean(1)]
        else:
            f_syn = [np.zeros(L), np.zeros(L), np.full(L, 0.5)]
        if hp:
            fc = F[np.ix_(cand, hp)]; fw = FW[np.ix_(cand, hp)]
            f_face = [(fc / Pa_).mean(1), ((fw + 1) / (fc + 2)).mean(1)]
        else:
            f_face = [np.zeros(L), np.full(L, 0.5)]
        q = np.column_stack([B[cand], (rs[cand] * unf_o).sum(1), (rs[cand] * unf_p).sum(1), um[cand], uo[cand],
                             tp_s[cand] / max(g_s, 1), tb_s[cand] / max(g_s, 1), tp_o[cand] / max(g_o, 1), tb_o[cand] / max(g_o, 1)] + f_syn + f_face + [
                             np.tile(np.concatenate([[slot, side == 'blue', ctx['game'], len(vo), len(vp), len(vb), g_s, g_o], own_ts, opp_ts, unf_o, unf_p]), (L, 1))])
        if self.feature_set in ('v2u', 'v2p', 'v2x'):
            U, d = s.ULT, s.DOLIA
            is_d = (cand == d).astype(np.float32); u = U[cand]
            own_u = sum(U[h] for h in ho); opp_u = sum(U[h] for h in hp)
            q = np.column_stack([q, u, is_d * own_u, u * float(d in ho), is_d * opp_u, u * float(d in hp)])
        if self.feature_set in ('v2p', 'v2x'):
            q = np.column_stack([q, self.patch_stats(ctx['n'], ctx['patch'])[cand]])
        if self.feature_set == 'v2x':
            for c, t in self.COUNTER_PAIRS:
                C_, T_ = s.SP[c], s.SP[t]
                cc, tc = C_[cand], T_[cand]
                opp_t = sum(T_[h] for h in hp); opp_c = sum(C_[h] for h in hp)
                own_t = sum(T_[h] for h in ho); own_c = sum(C_[h] for h in ho)
                q = np.column_stack([q, cc, tc, cc * opp_t, tc * opp_c, cc * own_t, tc * own_c])
        return q.astype(np.float32)

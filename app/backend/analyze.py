"""Analyse a finished draft for both sides: where it differs from pro choices, lanes, combos, matchups, missed bans,
and what to change. Used by feature 2 (analyse a real draft) and feature 1 (after a game against the AI).

Everything is a rule over numbers the recommender already has (no LLM). Texts are Thai, numbers are kept so they can be checked.
"""
import numpy as np

from features import SLOTS, TL, ROLE_NAMES, rid

LANE_TH = {'Dark Slayer Lane': 'ออฟ', 'Jungle': 'ป่า', 'Mid Lane': 'กลาง', 'Abyssal Dragon Lane': 'แครี่', 'Roaming': 'โรม'}
OFF_ROLE = 0.20          # played this lane in under 20% of the hero's games
MIN_PAIR = 8             # games before a pair / matchup is mentioned
PAIR_GOOD, PAIR_BAD = 0.55, 0.40
FACE_GOOD, FACE_BAD = 0.60, 0.40
HOT_BAN = 0.30           # banned in 30%+ of the current patch (or of the last 150 matches when the patch is young)
MIN_PATCH_GAMES = 10
RANK_OK, RANK_FAR = 5, 10


def pct(x):
    return f'{round(100 * x)}%'


def _prefix(full, t):
    """Draft state with only the slots before t filled."""
    st = dict(full)
    st['bans'] = {s: [] for s in ('blue', 'red')}
    st['picks'] = {s: [] for s in ('blue', 'red')}
    for (s2, a2, n2) in SLOTS:
        if TL[(s2, a2, n2)] >= t:
            continue
        if a2 == 'ban':
            st['bans'][s2].append(full['bans'][s2][n2 - 1] if n2 - 1 < len(full['bans'][s2]) else None)
        else:
            st['picks'][s2].append(full['picks'][s2][n2 - 1])
    return st


def _hero_of(p):
    return p['hero'] if isinstance(p, dict) else p


def analyze(rec, full):
    """rec: Recommender. full: a complete draft state (18 slots). Returns per-slot ranks and per-side findings."""
    # rank like the play board does (current-patch lean + the user's draft rules) when the caller asks for it
    opts = dict(patch_weight=float(full.get('patch_weight') or 0.0), rules=bool(full.get('rules')))
    final = rec.recommend(full, top=1, **opts)
    if not final.get('done'):
        raise ValueError('the draft is not finished (all 18 slots are needed)')
    patch = final['state']['patch']
    picks = {sd: [(rec.HI[p['hero']], rid(p['role'])) for p in final['state']['picks'][sd]] for sd in ('blue', 'red')}
    bans = {sd: [rec.HI[h] for h in final['state']['bans'][sd] if h] for sd in ('blue', 'red')}
    fb, H, C = rec.fb, rec.H, rec.fb.COL
    B, rs = fb.base(fb.N, patch)
    P = fb.patch_stats(fb.N, patch)
    S, SW, F, FW = fb.pairs(fb.N)
    SP = rec.store.SP

    # 1. every slot: rank of the chosen hero in the model's list at that moment, and the model's top choices
    slots, ranked_at = [], {}   # ranked_at[slot] = the model's full list at that moment (for lane-aware fixes)
    for (sd, ac, n) in SLOTS:
        t = TL[(sd, ac, n)]
        actual = full['bans'][sd][n - 1] if ac == 'ban' else _hero_of(full['picks'][sd][n - 1])
        if not actual:
            slots.append(dict(slot=t, side=sd, action=ac, n=n, hero=None)); continue
        out = rec.recommend(_prefix(full, t), top=10_000, **opts)
        names = [r['hero'] for r in out['recommendations']]
        ranked_at[t] = out['recommendations']
        rank = names.index(actual) + 1 if actual in names else None
        # alternatives: skip heroes this side picks later anyway (swapping to them changes nothing)
        later = {_hero_of(p) for p in full['picks'][sd]} if ac == 'pick' else set()
        alts = []
        for r in out['recommendations'][:8]:
            if r['hero'] == actual or r['hero'] in later:
                continue
            plus = [y['text'] for y in r.get('reasons', []) if y['type'] == 'plus']
            plus.sort(key=lambda x: x.startswith('ลงเลน'))   # lane-only reasons are the weakest, show them last
            alts.append(dict(hero=r['hero'], reasons=plus[:2]))
            if len(alts) == 3:
                break
        slots.append(dict(slot=t, side=sd, action=ac, n=n, hero=actual, rank=rank, of=len(names), alternatives=alts,
                          verdict='ตรงกับที่โปรนิยม' if rank and rank <= RANK_OK else ('พอใช้' if rank and rank <= RANK_FAR else 'ต่างจากที่โปรนิยม')))

    # 2. per side findings
    sides = {}
    for sd in ('blue', 'red'):
        od = 'red' if sd == 'blue' else 'blue'
        own, opp = [h for h, _ in picks[sd]], [h for h, _ in picks[od]]
        good, warn = [], []
        # lanes
        for h, r in picks[sd]:
            share = rs[h, r]
            if rs[h].sum() > 0 and share < OFF_ROLE:
                main = ROLE_NAMES[int(np.argmax(rs[h]))]
                warn.append(f'{H[h]} ลงเลน{LANE_TH[ROLE_NAMES[r]]} ซึ่งเล่นแค่ {pct(share)} ของเกม (เลนหลักคือ{LANE_TH[main]})')
        # combos inside the team
        pairs = [(S[a, b], SW[a, b], a, b) for i, a in enumerate(own) for b in own[i + 1:] if S[a, b] >= MIN_PAIR]
        for n_, w, a, b in sorted(pairs, key=lambda x: -x[1] / x[0])[:2]:
            if w / n_ >= PAIR_GOOD:
                good.append(f'คู่ {H[a]} + {H[b]} เล่นด้วยกันในเกมโปร {int(n_)} เกม ชนะ {pct(w / n_)}')
        for n_, w, a, b in sorted(pairs, key=lambda x: x[1] / x[0])[:1]:
            if w / n_ <= PAIR_BAD:
                warn.append(f'คู่ {H[a]} + {H[b]} เล่นด้วยกัน {int(n_)} เกม ชนะแค่ {pct(w / n_)}')
        d = rec.store.DOLIA
        if d in own:
            ults = [H[h] for h in own if rec.store.ULT[h]]
            (good if ults else warn).append(f'Dolia มีตัวอัลติคุ้มให้รีสกิล: {", ".join(ults)}' if ults
                                            else 'มี Dolia แต่ไม่มีตัวอัลติคุ้มให้รีสกิล (ข้อมูลจริง: Dolia แบบนี้ชนะราว 31%)')
        # matchups against the other side
        faces = [(F[a, b], FW[a, b], a, b) for a in own for b in opp if F[a, b] >= MIN_PAIR]
        for n_, w, a, b in sorted(faces, key=lambda x: -x[1] / x[0])[:2]:
            if w / n_ >= FACE_GOOD:
                good.append(f'{H[a]} เจอ {H[b]} แล้วชนะบ่อย ({int(n_)} เกม ชนะ {pct(w / n_)})')
        for n_, w, a, b in sorted(faces, key=lambda x: x[1] / x[0])[:2]:
            if w / n_ <= FACE_BAD:
                warn.append(f'{H[a]} เจอ {H[b]} แล้วแพ้บ่อย ({int(n_)} เกม ชนะแค่ {pct(w / n_)})')
        for c, tg, txt in (('blocks_projectile', 'projectile_reliant', 'ปัดสกิลโปรเจกไทล์ของ'), ('anti_fast_attacker', 'fast_attacker', 'ชนะทางตัวตีไว')):
            for a in own:
                hit = [H[b] for b in opp if SP[c][a] and SP[tg][b]]
                if hit: good.append(f'{H[a]} {txt} {", ".join(hit)}')
            for b in opp:
                hit = [H[a] for a in own if SP[c][b] and SP[tg][a]]
                if hit: warn.append(f'{H[b]} ฝั่งตรงข้าม{txt} {", ".join(hit)} ของเรา')
        # meta strength of the picks
        hot_patch = P[:, 3][0] >= MIN_PATCH_GAMES
        meta = [H[h] for h in own if (P[h, 0] if hot_patch else B[h, C['pr_rec']]) >= 0.30]
        if meta:
            good.append(f'มีตัวเมต้าของแพตช์นี้: {", ".join(meta)}')
        # missed bans: strong heroes the other side got
        for h in opp:
            br = P[h, 1] if hot_patch else B[h, C['br_rec']]
            if br >= HOT_BAN and h not in bans[sd]:
                warn.append(f'ปล่อย {H[h]} ให้ฝั่งตรงข้าม (ถูกแบน {pct(br)} {"ในแพตช์นี้" if hot_patch else "ใน 150 เกมล่าสุด"})')
        # what to change: picks with the most problems (warnings that name them, far from pro choices)
        mine = [s for s in slots if s['side'] == sd and s['action'] == 'pick' and s.get('rank') and s['alternatives']]
        def problem(s):
            named = sum(1 for w in warn if w.startswith(s['hero'] + ' ') or f' {s["hero"]} ' in w or f'+ {s["hero"]} ' in w
                        or (s['hero'] == 'Dolia' and 'Dolia' in w))
            if s['rank'] <= 2:          # the pros' own first choices are never flagged
                return 0
            return named + (2 if s['rank'] > RANK_FAR else 1 if s['rank'] > RANK_OK else 0)
        fixes = []
        in_draft = {h for x in ('blue', 'red') for h in final['state']['bans'][x] if h} | \
                   {p['hero'] for x in ('blue', 'red') for p in final['state']['picks'][x]}
        for s in sorted(mine, key=lambda s: (-problem(s), -s['rank'])):
            if problem(s) == 0:
                break
            # the swap must fit the lane this hero ended up playing, and must not be a hero used elsewhere in this draft
            lane = rid(final['state']['picks'][sd][s['n'] - 1]['role'])
            alt = next((r for r in ranked_at[s['slot']][:40] if r['hero'] not in in_draft
                        and rec.HI[r['hero']] is not None and rs[rec.HI[r['hero']], lane] >= OFF_ROLE), None)
            if not alt:
                continue
            plus = [y['text'] for y in alt.get('reasons', []) if y['type'] == 'plus' and not y['text'].startswith('ลงเลน')]
            why = f': {plus[0]}' if plus else ''
            fixes.append(f'ช่อง {s["slot"]}: ลองเปลี่ยน {s["hero"]} เป็น {alt["hero"]} (เลน{LANE_TH[ROLE_NAMES[lane]]}){why} · ตอนนั้น AI จัด {s["hero"]} ไว้อันดับ {s["rank"]}')
            if len(fixes) == 2:
                break
        ranks = [s['rank'] for s in slots if s['side'] == sd and s.get('rank')]
        sides[sd] = dict(good=good[:6], warn=warn[:6], fixes=fixes,
                         pro_match=dict(slots=len(ranks), top5=sum(r <= RANK_OK for r in ranks), top10=sum(r <= RANK_FAR for r in ranks)))
    return dict(evaluation=final.get('evaluation'), slots=slots, sides=sides, patch=patch)

"""Plain-language reasons (Thai) for a recommended hero, built from fixed sentence templates.

No LLM: every sentence is a rule over numbers the model already uses (feature row + pair counts),
so each reason can be checked against the data.
"Facing" counts any game where the two heroes were on opposite teams (not only the same lane),
so the text says "won often against", never "counters". Thresholds below decide when a number is worth saying.

explain(...) returns a list of dicts: {"type": "plus" | "warn" | "info", "text": "..."}
  plus = a reason for this pick/ban, warn = a reason against it, info = context.
"""
import numpy as np

LANE_TH = ['ออฟ', 'ป่า', 'กลาง', 'แครี่', 'โรม']
CHANGE_TEXT = {1: ('plus', 'เพิ่งถูกบัฟในแพตช์นี้'), 2: ('warn', 'เพิ่งโดนเนิร์ฟในแพตช์นี้'),
               3: ('info', 'มีการปรับสมดุลในแพตช์นี้'), 4: ('info', 'เพิ่งถูกรีเวิร์กในแพตช์นี้'), 5: ('info', 'ฮีโร่ใหม่ในแพตช์นี้')}

MIN_PAIR = 8          # games together / against before a pair is mentioned
PAIR_GOOD, PAIR_BAD = 0.55, 0.40
FACE_GOOD, FACE_BAD = 0.58, 0.40
TEAM_RATE = 0.25      # team picks / bans the hero in at least 25% of its games
MIN_TEAM_GAMES = 5
HOT_BAN = 0.30        # banned in 30%+ of the last 150 matches
META_PICK = 0.30
MIN_WR_GAMES = 20
WR_GOOD, WR_BAD = 0.55, 0.43
MAX_REASONS = 4
MIN_PATCH_GAMES = 10   # games in the current patch before its rates are mentioned
PATCH_HOT, PATCH_RISE = 0.25, 0.10


def pct(x):
    return f'{round(100 * x)}%'


def _best_pair(counts, wins, names, good, bad):
    """Most telling partner/opponent: the best win rate if it is good, else the worst if it is bad."""
    rows = [(n, w / n, name) for n, w, name in zip(counts, wins, names) if n >= MIN_PAIR]
    if not rows:
        return None, None
    hi = max(rows, key=lambda r: (r[1], r[0]))
    lo = min(rows, key=lambda r: (r[1], -r[0]))
    return (hi if hi[1] >= good else None), (lo if lo[1] <= bad else None)


def explain(*, action, x, col, h, H, ho, hp, own_free, opp_free, rs, pairs, team_name, opp_name, team_stats, opp_stats, ult, dolia,
            block=None, proj=None, anti_fast=None, fast=None):
    """x: feature row of hero h. ho / hp: hero ids picked by the acting team / the other team.
    own_free / opp_free: 0/1 per lane still open. rs: lane shares (heroes x 5). pairs: (S, SW, F, FW).
    team_stats / opp_stats: (pick counts, ban counts, games) of the acting / other team. ult: 0/1 per hero.
    block / proj: 0/1 per hero, user tags "deflects projectiles" / "key skill is a projectile" (read directly, any model).
    anti_fast / fast: 0/1 per hero, user tags "beats fast basic attackers" / "fast basic attacker"."""
    S, SW, F, FW = pairs
    plus, warn, info = [], [], []
    g = lambda c: float(x[col[c]]) if c in col else 0.0

    tp, tb, tg = team_stats
    op, ob, og = opp_stats
    lane_scores = rs[h] * (own_free if action == 'pick' else opp_free)
    best_lane = int(np.argmax(lane_scores))

    if action == 'pick':
        if g('used_my_team'):
            warn.append('ทีมนี้ใช้ตัวนี้ไปแล้วในซีรีส์ เลือกซ้ำไม่ได้ตามกติกา Global Ban')
        if team_name and tg >= MIN_TEAM_GAMES and tp[h] / tg >= TEAM_RATE:
            plus.append(f'ตัวถนัดของทีม {team_name}: เลือก {int(tp[h])} จาก {tg} เกม ({pct(tp[h] / tg)})')
        if lane_scores[best_lane] >= 0.5:
            plus.append(f'ลงเลน{LANE_TH[best_lane]}ได้ ({pct(rs[h, best_lane])} ของเกม) และเลนนี้ของทีมยังว่าง')
        elif ho and rs[h].sum() > 0 and lane_scores.max() < 0.2:
            warn.append(f'เลนหลักของตัวนี้ ({LANE_TH[int(np.argmax(rs[h]))]}) ทีมมีคนลงแล้ว')
        if ho:
            good, bad = _best_pair(S[h, ho], SW[h, ho], [H[p] for p in ho], PAIR_GOOD, PAIR_BAD)
            if good: plus.append(f'เข้าคู่กับ {good[2]}: เล่นด้วยกันในเกมโปร {int(good[0])} เกม ชนะ {pct(good[1])}')
            if bad: warn.append(f'เล่นคู่ {bad[2]} ชนะแค่ {pct(bad[1])} ({int(bad[0])} เกม)')
        if hp:
            good, bad = _best_pair(F[h, hp], FW[h, hp], [H[p] for p in hp], FACE_GOOD, FACE_BAD)
            if good: plus.append(f'เจอ {good[2]} ฝั่งตรงข้ามแล้วชนะบ่อย: {int(good[0])} เกม ชนะ {pct(good[1])}')
            if bad: warn.append(f'เจอ {bad[2]} ฝั่งตรงข้ามแล้วแพ้บ่อย: {int(bad[0])} เกม ชนะแค่ {pct(bad[1])}')
        if block is not None:
            if block[h] and any(proj[p] for p in hp):
                plus.append(f'ปัดสกิลโปรเจกไทล์ของ {", ".join(H[p] for p in hp if proj[p])} ฝั่งตรงข้ามได้')
            if proj[h] and any(block[p] for p in hp):
                warn.append(f'{", ".join(H[p] for p in hp if block[p])} ฝั่งตรงข้ามปัดสกิลโปรเจกไทล์ของตัวนี้ได้')
        if anti_fast is not None:
            if anti_fast[h] and any(fast[p] for p in hp):
                plus.append(f'ชนะทางตัวตีไวฝั่งตรงข้าม ({", ".join(H[p] for p in hp if fast[p])})')
            if fast[h] and any(anti_fast[p] for p in hp):
                warn.append(f'{", ".join(H[p] for p in hp if anti_fast[p])} ฝั่งตรงข้ามชนะทางตัวตีไวแบบนี้')
        if g('ult_own_dolia'):
            plus.append('อัลติคุ้มให้ Dolia ในทีมรีสกิล')
        if g('dolia_own_ult'):
            names = ', '.join(H[p] for p in ho if ult[p])
            plus.append(f'ทีมมี {names} ที่อัลติคุ้มให้ Dolia รีสกิล')
        if g('br_rec') >= HOT_BAN:
            info.append(f'โดนแบนบ่อย ({pct(g("br_rec"))} ใน 150 เกมล่าสุด) ถ้ายังว่างอยู่ควรรีบเก็บ')
    else:
        if g('used_opp_team'):
            warn.append('ฝั่งตรงข้ามใช้ตัวนี้ไปแล้วในซีรีส์ เลือกไม่ได้อยู่แล้ว แบนไปก็ไม่ได้อะไร')
        if opp_name and og >= MIN_TEAM_GAMES and op[h] / og >= TEAM_RATE:
            plus.append(f'ตัวถนัดของ {opp_name}: เลือก {int(op[h])} จาก {og} เกม ({pct(op[h] / og)})')
        if team_name and tg >= MIN_TEAM_GAMES and tb[h] / tg >= TEAM_RATE:
            plus.append(f'ทีม {team_name} แบนตัวนี้บ่อย: {int(tb[h])} จาก {tg} เกม ({pct(tb[h] / tg)})')
        if g('br_rec') >= HOT_BAN:
            plus.append(f'ตัวแบนยอดนิยม: โดนแบน {pct(g("br_rec"))} ใน 150 เกมล่าสุด')
        if hp:
            good, _ = _best_pair(S[h, hp], SW[h, hp], [H[p] for p in hp], PAIR_GOOD, 0)
            if good: plus.append(f'คู่หู {good[2]} ฝั่งตรงข้าม ชนะ {pct(good[1])} ({int(good[0])} เกม)')
        if ho:
            good, _ = _best_pair(F[h, ho], FW[h, ho], [H[p] for p in ho], FACE_GOOD, 0)
            if good: plus.append(f'เจอ {good[2]} ของเราแล้วชนะบ่อย ({int(good[0])} เกม ชนะ {pct(good[1])})')
        if block is not None:
            if block[h] and any(proj[p] for p in ho):
                plus.append(f'ปัดสกิลโปรเจกไทล์ของ {", ".join(H[p] for p in ho if proj[p])} ของเราได้')
        if anti_fast is not None:
            if anti_fast[h] and any(fast[p] for p in ho):
                plus.append(f'แก้ทางตัวตีไวของเรา: {", ".join(H[p] for p in ho if fast[p])}')
        if g('ult_opp_dolia'):
            plus.append('ฝั่งตรงข้ามมี Dolia ตัวนี้จะถูกรีสกิลอัลติ')
        if g('dolia_opp_ult'):
            names = ', '.join(H[p] for p in hp if ult[p])
            plus.append(f'ฝั่งตรงข้ามมี {names} ที่อัลติคุ้มให้ Dolia รีสกิล')
        if hp and lane_scores[best_lane] >= 0.5:
            info.append(f'เลน{LANE_TH[best_lane]}ของฝั่งตรงข้ามยังว่าง และตัวนี้ลงเลนนั้นได้')

    # v2p only (columns missing in older models read as 0): how the hero does in the current patch
    pg = g('patch_games')
    if pg >= MIN_PATCH_GAMES:
        rate = g('pr_patch') if action == 'pick' else g('br_patch')
        before = g('pr_all') if action == 'pick' else g('br_all')
        word = 'ถูกเลือก' if action == 'pick' else 'ถูกแบน'
        if rate >= PATCH_HOT and rate >= before + PATCH_RISE:
            plus.append(f'มาแรงในแพตช์นี้: {word} {pct(rate)} จาก {int(pg)} เกม (เฉลี่ยทุกแพตช์ {pct(before)})')
        elif before >= PATCH_HOT and rate <= before - PATCH_RISE:
            info.append(f'แพตช์นี้{word}น้อยลง: {pct(rate)} จาก {int(pg)} เกม (เฉลี่ยทุกแพตช์ {pct(before)})')

    code = int(g('changed_this_patch')) if not np.isnan(g('changed_this_patch')) else 0
    if code in CHANGE_TEXT:
        t, txt = CHANGE_TEXT[code]
        (plus if t == 'plus' else warn if t == 'warn' else info).append(txt)
    n_picks = g('n_picks')
    if n_picks >= MIN_WR_GAMES:
        wr = g('wr')
        if wr >= WR_GOOD: plus.append(f'อัตราชนะในเกมโปร {pct(wr)} ({int(n_picks)} เกม)')
        elif wr <= WR_BAD and action == 'pick': warn.append(f'อัตราชนะในเกมโปรแค่ {pct(wr)} ({int(n_picks)} เกม)')
    if g('pr_rec') >= META_PICK:
        info.append(f'ตัวเมต้า: ถูกเลือก {pct(g("pr_rec"))} ใน 150 เกมล่าสุด')

    out = [dict(type='warn', text=t) for t in warn[:2]]
    room = max(MAX_REASONS - len(out), 1)
    out += [dict(type='plus', text=t) for t in plus[:room]]
    room = MAX_REASONS - len(out)
    out += [dict(type='info', text=t) for t in info[:max(room, 0)]]
    if not out:
        out.append(dict(type='info', text='ไม่มีจุดเด่นชัดเจนจากสถิติ โมเดลจัดอันดับจากภาพรวมของหลายปัจจัย'))
    return out


UNLOCK_MIN_GAMES = 8      # games against the banned hero before it counts
UNLOCK_MAX_WR = 0.40      # won at most 40% of those games
UNLOCK_MIN_PICK = 0.03    # still a real option: picked in 3%+ of the last 150 matches
UNLOCK_TOP = 5


def unlocked(*, banned, cand, H, pairs, pick_rate):
    """"Freed by bans": available heroes that usually lose against a hero that is now banned.
    banned: hero ids banned so far (both teams). cand: available hero ids. pick_rate: recent pick rate per hero.
    Returns [{"hero", "by": [{"hero", "games", "win_rate"}], "score"}], strongest first."""
    _, _, F, FW = pairs
    out = []
    for h in cand:
        if pick_rate[h] < UNLOCK_MIN_PICK:
            continue
        by = []
        for b in banned:
            n = F[h, b]
            if n >= UNLOCK_MIN_GAMES and FW[h, b] / n <= UNLOCK_MAX_WR:
                by.append(dict(hero=H[b], games=int(n), win_rate=round(float(FW[h, b] / n), 3)))
        if by:
            # how much was lost against the banned heroes, weighted by how often they met
            score = sum(x['games'] * (0.5 - x['win_rate']) for x in by)
            out.append(dict(hero=H[h], by=sorted(by, key=lambda x: x['win_rate']), score=round(score, 2)))
    out.sort(key=lambda x: -x['score'])
    return out[:UNLOCK_TOP]

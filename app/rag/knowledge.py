"""Knowledge base for "ask about the draft": turns drafting.db into short Thai documents with a source label.

Document = dict(id, type, title, text, heroes, patch, source)
  patch_change  one hero change in one patch      patch    all changes of one patch
  profile       lanes, style and crowd control    stats    pick / ban / win rates, all patches and the latest one
  partners      best / worst same-team pairs      matchup  best / worst opponents
  meta          most picked / banned now          tag      heroes that have one ability tag
  rank          highest / lowest win rate, most / least picked and banned, over all patches
Pair questions ("A with B", "A against B") are answered by pair_doc(), computed on demand.
Win rates are shown only with enough games, always next to the number of games.
"""
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / 'app' / 'database' / 'drafting.db'
MONTHS = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']
LANES = {'Dark Slayer Lane': 'ออฟ', 'Jungle': 'ป่า', 'Mid Lane': 'กลาง', 'Abyssal Dragon Lane': 'แครี่', 'Roaming': 'โรม'}
CHANGE = {'BUFF': 'บัฟ', 'NERF': 'เนิร์ฟ', 'ADJUST': 'ปรับสมดุล', 'REWORK': 'รีเวิร์ก', 'NEW': 'ฮีโร่ใหม่'}
TAGS = {'stun': 'สตัน', 'slow': 'สโลว์', 'knockup': 'ลอยตัว', 'knockback': 'ผลัก', 'silence': 'ปิดเสียง (ใบ้)', 'root': 'ตรึง', 'pull': 'ดึง',
        'taunt': 'ยั่วยุ', 'shield': 'โล่', 'heal': 'ฮีล', 'cc_immune': 'กัน CC', 'stealth': 'ล่องหน', 'dmg_true': 'ดาเมจจริง',
        'initiator': 'เปิดไฟต์', 'peel': 'ปกป้องเพื่อน', 'poke': 'จิกระยะไกล', 'splitpush': 'ตีแยก', 'blocks_projectile': 'ปัดโปรเจกไทล์'}
MIN_PAIR, MIN_WIN, MIN_PATCH = 10, 20, 10      # games needed before a win rate is shown
STATS = 'สถิติการแข่งในฐานข้อมูล'


def thai_date(p):
    y, m, d = p.split('-')
    return f'{int(d)} {MONTHS[int(m) - 1]} {y}'


def pct(a, b):
    return f'{round(100 * a / b)}%'


def pct1(a, b):      # one decimal, so that the order in a ranking can be seen
    return f'{100 * a / b:.1f}%'


def thai_skill(s):
    """Skill names in the patch notes in Thai, so the language model does not have to guess what S1 means."""
    s = re.sub(r'\bS([1-4])\b', r'สกิล \1', s)
    for a, b in (('passive', 'พาสซีฟ'), ('ult', 'อัลติ')):
        s = re.sub(rf'\b{a}\b', b, s)
    return s


class Knowledge:
    def __init__(self, db=DB):
        con = sqlite3.connect(f'file:{Path(db).as_posix()}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        q = lambda s: [dict(r) for r in con.execute(s)]
        self.heroes = [r['name'] for r in q('SELECT name FROM heroes ORDER BY name')]
        self.changes = q('SELECT patch, hero, type, summary FROM patch_changes ORDER BY patch, hero')
        self.profile = {r['hero']: r for r in q('SELECT * FROM hero_profile')}
        self.tags = {r['hero']: r for r in q('SELECT * FROM hero_tags')}
        self.games = {r['match_id']: r for r in q('SELECT match_id, winner, blue_team, patch FROM matches')}
        acts = q('SELECT match_id, side, action, hero, role FROM draft_actions WHERE hero IS NOT NULL')
        con.close()
        self.patches = sorted({c['patch'] for c in self.changes} | {g['patch'] for g in self.games.values()})
        self.patch = max(g['patch'] for g in self.games.values())      # latest patch that has games
        self._count(acts)
        self.docs = self._build()

    def _count(self, acts):
        self.N = len(self.games)
        self.NP = sum(g['patch'] == self.patch for g in self.games.values())
        self.pick, self.ban, self.win = Counter(), Counter(), Counter()
        self.ppick, self.pban, self.pwin = Counter(), Counter(), Counter()      # latest patch only
        self.lane, self.plane = defaultdict(Counter), defaultdict(Counter)      # hero -> lanes, lane -> heroes now
        self.together = defaultdict(lambda: [0, 0])      # (a, b) -> [games, wins of a]
        self.against = defaultdict(lambda: [0, 0])
        team = defaultdict(lambda: {'blue': [], 'red': []})
        banned = defaultdict(set)
        for a in acts:
            if a['action'] == 'pick':
                team[a['match_id']][a['side']].append((a['hero'], a['role']))
            else:
                banned[a['match_id']].add(a['hero'])
        for mid, g in self.games.items():
            new = g['patch'] == self.patch
            for h in banned[mid]:
                self.ban[h] += 1
                self.pban[h] += new
            for sd, ot in (('blue', 'red'), ('red', 'blue')):
                w = (g['winner'] == g['blue_team']) == (sd == 'blue')
                for h, r in team[mid][sd]:
                    self.pick[h] += 1
                    self.win[h] += w
                    self.lane[h][r] += 1
                    if new:
                        self.ppick[h] += 1
                        self.pwin[h] += w
                        self.plane[r][h] += 1
                    for tab, others in ((self.together, team[mid][sd]), (self.against, team[mid][ot])):
                        for b, _ in others:
                            if b != h:
                                tab[h, b][0] += 1
                                tab[h, b][1] += w

    def lanes_of(self, h):
        """[(lane, share of games)]; heroes with few games use the lanes written in the hero database (share None)."""
        n = self.pick[h]
        if n >= 10:
            return [(LANES[r], k / n) for r, k in self.lane[h].most_common() if r in LANES and k / n >= .05]
        return [(LANES[r], None) for r in (self.profile.get(h, {}).get('lane_in_db') or '').split('/') if r in LANES]

    def _build(self):
        D = []

        def add(id, type, title, text, heroes=(), patch=None, source=STATS):
            D.append(dict(id=id, type=type, title=title, text=text, heroes=list(heroes), patch=patch, source=source))

        by = defaultdict(list)
        for c in self.changes:
            by[c['patch']].append(c)
            d = thai_date(c['patch'])
            add(f"change:{c['patch']}:{c['hero']}", 'patch_change', f"{c['hero']} แพตช์ {d}",
                f"แพตช์ {d}: {c['hero']} {CHANGE[c['type']]} ({thai_skill(c['summary'])})", [c['hero']], c['patch'], f'แพตช์ {d}')
        for p in self.patches:
            d, parts = thai_date(p), []
            for t, th in CHANGE.items():
                cs = [f"{c['hero']} ({thai_skill(c['summary'])})" for c in by[p] if c['type'] == t]
                if cs:
                    parts.append(f'{th}: ' + ', '.join(cs))
            add(f'patch:{p}', 'patch', f'สรุปแพตช์ {d}', f'แพตช์ {d} ' + (' / '.join(parts) or 'ไม่มีบันทึกการปรับฮีโร่'),
                [c['hero'] for c in by[p]], p, f'แพตช์ {d}')
        now = thai_date(self.patch)
        for h in self.heroes:
            self._hero_docs(add, h, now)
        top = lambda c, n: ', '.join(f'{h} {pct(k, self.NP)}' for h, k in c.most_common(n))
        add('meta:pick', 'meta', 'ฮีโร่ที่ถูกเลือกบ่อยในแพตช์ล่าสุด', f'แพตช์ล่าสุด ({now}) ฮีโร่ที่ถูกเลือกบ่อย: {top(self.ppick, 10)}', patch=self.patch)
        add('meta:ban', 'meta', 'ฮีโร่ที่ถูกแบนบ่อยในแพตช์ล่าสุด', f'แพตช์ล่าสุด ({now}) ฮีโร่ที่ถูกแบนบ่อย: {top(self.pban, 10)}', patch=self.patch)
        for r, l in LANES.items():
            add(f'meta:lane:{l}', 'meta', f'ฮีโร่เลน{l}ในแพตช์ล่าสุด', f'แพตช์ล่าสุด ({now}) เลน{l} ฮีโร่ที่ถูกเลือกบ่อย: {top(self.plane[r], 8)}', patch=self.patch)
        self._rank_docs(add, now)
        for t, th in TAGS.items():
            g = defaultdict(list)
            for h in self.heroes:
                if self.tags.get(h, {}).get(t):
                    g[(self.lanes_of(h) or [('ไม่ระบุเลน', None)])[0][0]].append(h)
            add(f'tag:{t}', 'tag', f'ฮีโร่ที่มี{th}', f'ฮีโร่ที่มี{th} ทั้งหมด {sum(map(len, g.values()))} ตัว แยกตามเลนหลัก: ' + ' / '.join(f'{l}: {", ".join(v)}' for l, v in g.items()), source='ข้อมูลฮีโร่')
        return D

    def _rank_docs(self, add, now):
        def wins(win, pick, least, heroes, n=8):
            rows = sorted((h for h in heroes if pick[h] >= least), key=lambda h: (-win[h] / pick[h], -pick[h]))
            show = lambda hs: ', '.join(f'{i}. {h} (ชนะ {pct1(win[h], pick[h])} จาก {pick[h]} เกม)' for i, h in enumerate(hs, 1))
            n = min(n, len(rows) // 2)      # a hero is never in both lists
            return f'อัตราชนะสูงสุด: {show(rows[:n])}. อัตราชนะต่ำสุด: {show(rows[::-1][:n])}' if n else None
        note = lambda k: f'(นับเฉพาะฮีโร่ที่ถูกเลือกอย่างน้อย {k} เกม)'
        add('rank:win', 'rank', 'อันดับอัตราชนะ (วินเรต) ของฮีโร่ รวมทุกแพตช์', f'อันดับอัตราชนะรวมทุกแพตช์ {note(MIN_WIN)} ' + wins(self.win, self.pick, MIN_WIN, self.heroes))
        t = wins(self.pwin, self.ppick, MIN_PATCH, self.heroes, 5)
        if t:
            add('rank:win:patch', 'rank', 'อันดับอัตราชนะ (วินเรต) ในแพตช์ล่าสุด', f'อันดับอัตราชนะในแพตช์ล่าสุด ({now}) {note(MIN_PATCH)} {t}', patch=self.patch)
        for l in LANES.values():
            t = wins(self.win, self.pick, MIN_WIN, [h for h in self.heroes if self.pick[h] and (self.lanes_of(h) or [('', 0)])[0][0] == l], 5)
            if t:
                add(f'rank:win:lane:{l}', 'rank', f'อันดับอัตราชนะ (วินเรต) เลน{l}', f'อันดับอัตราชนะของฮีโร่ที่เล่นเลน{l}เป็นหลัก รวมทุกแพตช์ {note(MIN_WIN)} {t}')
        for k, th, tab in (('pick', 'ถูกเลือก', self.pick), ('ban', 'ถูกแบน', self.ban)):
            rows = sorted(self.heroes, key=lambda h: -tab[h])
            show = lambda hs: ', '.join(f'{i}. {h} {pct1(tab[h], self.N)}' for i, h in enumerate(hs, 1))
            zero = [h for h in rows if not tab[h]]
            low = [h for h in rows[::-1] if tab[h]][:8]
            add(f'rank:{k}', 'rank', f'อันดับฮีโร่ที่{th}มากและน้อย รวมทุกแพตช์', f'รวมทุกแพตช์ ฮีโร่ที่{th}บ่อยสุด: {show(rows[:10])}. '
                + (f'ไม่เคย{th}เลย: {", ".join(zero)}. ' if zero else '') + f'เคย{th}แต่น้อยสุด: {show(low)}')

    def _hero_docs(self, add, h, now):
        r, none = self.profile.get(h, {}), 'ไม่มีข้อมูล'
        lane = ', '.join(f'{l} {round(100 * s)}%' if s is not None else l for l, s in self.lanes_of(h)) or none
        add(f'profile:{h}', 'profile', f'ข้อมูลฮีโร่ {h}', f"{h} เล่นเลน: {lane}. สไตล์: {r.get('style') or none}. "
            f"CC (สกิลควบคุม): {r.get('cc') or 'ไม่มีบันทึก'}. จุดเด่น: {r.get('highlight') or none}", [h], source='ข้อมูลฮีโร่')
        n, k = self.pick[h], self.ppick[h]
        t = f'{h} รวมทุกแพตช์: ถูกเลือก {pct(n, self.N)} ของเกมทั้งหมด ถูกแบน {pct(self.ban[h], self.N)} ของเกมทั้งหมด'
        if n >= MIN_WIN:
            t += f'. ลงเล่น {n} เกม ชนะ {pct(self.win[h], n)}'
        else:
            t += f'. ลงเล่น {n} เกม ' + ('ยังไม่เคยถูกเลือกในเกมแข่งที่มีข้อมูล จึงไม่มีอัตราชนะ' if not n else f'น้อยกว่า {MIN_WIN} เกม จึงยังไม่บอกอัตราชนะ')
        t += f'. แพตช์ล่าสุด ({now}): ถูกเลือก {pct(k, self.NP)} ถูกแบน {pct(self.pban[h], self.NP)}'
        if k >= MIN_PATCH:
            t += f'. แพตช์ล่าสุดลงเล่น {k} เกม ชนะ {pct(self.pwin[h], k)}'
        add(f'stats:{h}', 'stats', f'สถิติ {h}', t, [h])
        for kind, tab, title, good, bad in (
                ('partners', self.together, f'คู่หูของ {h}', 'เล่นทีมเดียวกันแล้วชนะบ่อย', 'เล่นทีมเดียวกันแล้วชนะน้อย'),
                ('matchup', self.against, f'{h} เจอใครแล้วเป็นอย่างไร', f'{h} ชนะบ่อยเมื่อเจอ', f'{h} แพ้บ่อยเมื่อเจอ')):
            who = f'{h} ' if kind == 'matchup' else ''      # whose win rate it is
            rows = [(b, *tab[h, b]) for b in self.heroes if (h, b) in tab and tab[h, b][0] >= MIN_PAIR]
            show = lambda rs: ', '.join(f'{b} ({who}ชนะ {pct(w, g)} จาก {g} เกม)' for b, g, w in rs) or 'ไม่มีคู่ที่ข้อมูลพอ'
            up = sorted((x for x in rows if x[2] / x[1] >= .55), key=lambda x: (-x[2] / x[1], -x[1]))[:5]
            dn = sorted((x for x in rows if x[2] / x[1] <= .45), key=lambda x: (x[2] / x[1], -x[1]))[:5]
            add(f'{kind}:{h}', kind, title, f'{title}. {good}: {show(up)}. {bad}: {show(dn)}', [h])

    def lane_doc(self, h, lane, kind):
        """Made on demand: partners or opponents of h that play this lane as their main lane (e.g. counters of Y'bneth in roam)."""
        tab = self.together if kind == 'partners' else self.against
        rows = [(b, *tab[h, b]) for b in self.heroes if (h, b) in tab and tab[h, b][0] >= MIN_PAIR
                and (self.lanes_of(b) or [('', 0)])[0][0] == lane]
        en = {v: k for k, v in LANES.items()}[lane]      # the English name too: visitors write 'Roaming' as well as โรม
        who = f'{h} ' if kind == 'matchup' else ''
        show = lambda rs: ', '.join(f'{b} ({who}ชนะ {pct(w, g)} จาก {g} เกม)' for b, g, w in rs) or 'ไม่มีคู่ที่ข้อมูลพอ'
        up = sorted((x for x in rows if x[2] / x[1] >= .55), key=lambda x: (-x[2] / x[1], -x[1]))[:5]      # same limits as the main documents
        dn = sorted((x for x in rows if x[2] / x[1] <= .45), key=lambda x: (x[2] / x[1], -x[1]))[:5]
        if kind == 'partners':
            title, good, bad = f'คู่หูเลน{lane} ({en}) ของ {h}', f'ฮีโร่เลน{lane}ที่เล่นทีมเดียวกับ {h} แล้วชนะบ่อย', f'ฮีโร่เลน{lane}ที่เล่นทีมเดียวกับ {h} แล้วชนะน้อย'
        else:
            title, good, bad = f'{h} เจอฮีโร่เลน{lane} ({en})', f'{h} ชนะบ่อยเมื่อเจอฮีโร่เลน{lane}', f'{h} แพ้บ่อยเมื่อเจอฮีโร่เลน{lane}'
        return dict(id=f'{kind}:{h}:lane:{lane}', type=kind, title=title, heroes=[h], patch=None, source=STATS,
                    text=f'{title} (นับเฉพาะคู่ที่มีอย่างน้อย {MIN_PAIR} เกม). {good}: {show(up)}. {bad}: {show(dn)}')

    def pair_doc(self, a, b):
        def line(tab, where, both):
            g, w = tab.get((a, b), (0, 0))
            if not g:
                return f'{where} ไม่มีเกมในฐานข้อมูล'
            return f'{where} {g} เกม ' + (f'ทีมที่มีทั้งคู่ชนะ {pct(w, g)}' if both else f'{a} ชนะ {pct(w, g)} {b} ชนะ {pct(g - w, g)}') + (' (เกมน้อย ยังสรุปไม่ได้)' if g < MIN_PAIR else '')
        return dict(id=f'pair:{a}:{b}', type='pair', title=f'{a} กับ {b}', heroes=[a, b], patch=None, source=STATS,
                    text=f"{a} กับ {b}: {line(self.together, 'อยู่ทีมเดียวกัน', True)}. {line(self.against, 'อยู่คนละทีม (เจอกัน)', False)}")


if __name__ == '__main__':
    k = Knowledge()
    print(len(k.docs), dict(Counter(d['type'] for d in k.docs)))

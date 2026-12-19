"""Finds the documents that can answer a Thai question. No language model and no API key needed.

    python app/rag/search.py ใครชนะ Florentino บ่อย

1. understand(): hero names (English, Thai, small typos), patch dates, lanes, ability tags, question type.
2. search(): keeps documents about those heroes / patches and ranks them by question type + BM25 over character
   trigrams (Thai has no spaces between words). Nothing recognised = empty list = "no information".
"""
import difflib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from knowledge import Knowledge  # noqa: E402

NAMES_TH = json.loads((Path(__file__).parent / 'hero_names_th.json').read_text(encoding='utf-8'))
MONTHS = ['มกราคม|ม.ค.', 'กุมภาพันธ์|ก.พ.', 'มีนาคม|มี.ค.', 'เมษายน|เม.ย.', 'พฤษภาคม|พ.ค.', 'มิถุนายน|มิ.ย.',
          'กรกฎาคม|ก.ค.', 'สิงหาคม|ส.ค.', 'กันยายน|ก.ย.', 'ตุลาคม|ต.ค.', 'พฤศจิกายน|พ.ย.', 'ธันวาคม|ธ.ค.']
INTENT = {   # question type -> (words, document types, best first)
    'patch': (r'แพ[ตท]?ช|แพ[ตท](?=ล่าสุด|นี้)|บัฟ|บัพ|เนิ[รส]์?ฟ|เนิฟ|ปรับ|รีเวิร|รีเวิค|ฮีโร่ใหม่|ตัวใหม่|buff|nerf|patch|rework', ['patch_change', 'patch']),
    'win': (r'วิน ?เร[ทต]|win ?rate|อัตรา(?:การ)?ชนะ|ชนะ(?:บ่อย|มาก|เยอะ|น้อย)|แพ้(?:บ่อย|มาก|เยอะ|น้อย)', ['stats', 'rank']),
    'partner': (r'คู่หู|คู่กับ|เข้ากับ|เข้าคู่|คอมโบ|เล่นด้วยกัน|เล่นกับ|ทีมเดียวกัน|จับคู่|combo', ['partners']),
    'matchup': (r'แก้ทาง|แพ้ทาง|ชนะทาง|แพ้ใคร|ชนะใคร|ใครชนะ|เจอ|สู้(?:กับ|ได้|ใคร|ไหว)|เคาน์เตอร|เคาท์เตอร|เค[า้]*[ทต]เตอ|เค้าเตอ|counter|\bvs\b', ['matchup']),
    'lane': (r'เลนไหน|เลนอะไร|ตำแหน่ง|ลงเลน|เล่นเลน', ['profile']),
    'profile': (r'\bcc\b|สกิล|สไตล์|จุดเด่น|เก่งอะไร|เป็นตัวแบบ|ทำอะไรได้|เล่นยังไง|เล่นอย่างไร', ['profile']),
    'ban': (r'แบน|\bban', ['stats', 'meta']),
    'stats': (r'ฮิต|มาแรง|เมต้า|meta|นิยม|บ่อย|ใช้เยอะ|คนใช้|เล่นเยอะ|ยอดฮิต|สถิติ|อัตรา|กี่เปอร|โปรเลือก|ดีไหม|น่าเล่น|น่าเลือก', ['stats', 'meta']),
}
CHANGED = r'บัฟ|บัพ|เนิ|ปรับ|รีเวิ|ใหม่|เปลี่ยน|โดน|buff|nerf|rework'      # asks what a patch changed, not who is popular in it
LANE_WORDS = {'ออฟ': r'ออฟ|ดาร์ค|ดาร์ก|dark', 'ป่า': r'ป่า|jungle', 'กลาง': r'กลาง|เลนกาง|\bmid|เมจ', 'แครี่': r'แครี่|แครี|carry|มังกร', 'โรม': r'โรม|ซัพ|roam|support'}
TAG_WORDS = {'stun': r'สตัน|สตั[๊้]น|stun', 'slow': r'สโลว|slow', 'knockup': r'ลอยตัว', 'knockback': r'ผลัก', 'silence': r'ใบ้|ปิดเสียง|silence|ใช้สกิลไม่ได้', 'root': r'ตรึง',
             'pull': r'ดึง|ฮุก', 'taunt': r'ยั่วยุ|taunt', 'shield': r'โล่|เกราะ', 'heal': r'ฮีล|heal', 'cc_immune': r'กัน ?cc|ไม่ติด ?cc|ต้าน ?cc',
             'stealth': r'ล่องหน|หายตัว', 'dmg_true': r'ดาเมจจริง|true ?dam', 'initiator': r'เปิดไฟ|เปิดทีม', 'peel': r'ปกป้อง', 'poke': r'จิก|poke',
             'splitpush': r'ตีแยก|ดันเลน|split', 'blocks_projectile': r'โปรเจก|ปัดสกิล|กระสุน|projectile'}
# English words that are not hero names (a typo check would otherwise read 'mid' as Mina or 'ban' as Bijan)
NOT_NAMES = set('''vs ban bans pick picks mid jungle roam roaming carry dark slayer lane lanes patch meta buff nerf rework combo counter
stun slow heal win rate winrate ai rov cc ok the and for who what how why best good team hero heroes support tank mage
marksman fighter assassin top new now is it to of in on me my you your please can should first play game games'''.split())
# Thai words after which a hero name usually comes ("กับ Tachi", "ตัวแก้ทาง Y'bneth")
BEFORE_NAME = r'กับ|เจอ|ของ|ทาง|แบน|เลือก|ชนะ|แพ้|ตัว|คู่|และ|หรือ'
# everyday words that look like parts of names (ทอโรเล่น ~ อัลเลน, มาจาก ~ Marja): never part of a misspelled name
NOT_NAME_TH = 'ควร|การเรียน|นักเรียน|เล่น|ไหน|อะไร|ใคร|บ้าง|ยังไง|เท่าไหร่|เท่าไร|แพ้ทาง|แก้ทาง|ชนะ|เจอ'
DROP = {ord(c): None for c in '่้๊๋็์'}
DROP.update({ord('ี'): 'ิ', ord('ู'): 'ุ'})


def norm(s):
    """Lower case, no tone marks, long i/u = short i/u: spelling variants of a hero name become the same text."""
    return s.lower().replace('ำ', 'ัม').translate(DROP)


# letters that sound alike share one letter, so ฟลอเลนติโน่ = ฟลอเรนติโน่ and ไวโอเลท = ไวโอเล็ต
SOUND = str.maketrans('รทธถดฏฐขฆภผศษซใณญ', 'ลตตตตตตคคพพสสสไนย')


def sound(s):
    return norm(s).translate(SOUND)


def skeleton(s):
    """Consonants only, sound-alike letters merged: มาโลค and มาล็อค both become มลค, โทเลน and ทูเลน both ตลน."""
    s = re.sub('[ะ-ฺเ-ๅ็-๎]', '', sound(s))
    return s[:1] + s[1:].replace('อ', '')


def distance(a, b):
    """Edit distance: letters to add, remove or change."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def grams(s):
    return [w[i:i + 3] for w in re.findall(r"[a-z0-9'%]+|[ก-๙]+", norm(s)) for i in range(max(1, len(w) - 2))]


class Search:
    def __init__(self, kb=None):
        self.kb = kb or Knowledge()
        names = {(norm(h), h) for h in self.kb.heroes} | {(norm(a), h) for h, v in NAMES_TH.items() for a in v}
        self.alias = sorted(names, key=lambda t: (-len(t[0]), t))
        self.latin = {re.sub(r'[^a-z]', '', h.lower()): h for h in self.kb.heroes}
        self.tf = [Counter(grams(d['title'] + ' ' + d['text'])) for d in self.kb.docs]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / len(self.len)
        df, n = Counter(g for t in self.tf for g in t), len(self.tf)
        self.idf = {g: math.log(1 + (n - k + .5) / (k + .5)) for g, k in df.items()}
        self.last_change = max(c['patch'] for c in self.kb.changes)

    def bm25(self, gs, i):
        t, k = self.tf[i], 1.5 * (.25 + .75 * self.len[i] / self.avg)
        return sum(self.idf[g] * t[g] * 2.5 / (t[g] + k) for g in gs if g in t)

    def _dates(self, low):
        """Patch dates in the question; they are blanked out so that มีนาคม is never read as a hero name."""
        found = set(p for p in self.kb.patches if p in low)
        for m, words in enumerate(MONTHS, 1):
            full, short = words.split('|')
            pat = rf'(?:(\d{{1,2}})\s*)?(?:{full}|{re.escape(short)}|{re.escape(short[:-1])}(?![ก-๙]))'
            for mt in re.finditer(pat, low):
                found |= {p for p in self.kb.patches if int(p[5:7]) == m and (not mt[1] or int(p[8:]) == int(mt[1]))}
            low = re.sub(pat, ' ', low)
        if re.search(r'(แพ[ตท]ช์?|อัปเดต|อัพเดท)\s*(นี้|ปัจจุบัน)|ล่าสุด', low):
            found.add(self.last_change)
        return low, found

    def _misspelled(self, low):
        """Thai names written almost right: (start, end, hero). Short names (4-5 letters) may only differ by
        sound-alike letters, otherwise มาจาก would be Marja; one wrong letter from 6 letters on, two from 9 on."""
        text, hits = sound(norm(re.sub(NOT_NAME_TH, lambda m: ' ' * len(norm(m[0])), low))), []
        for a, h in self.alias:
            a = sound(a)
            if a[0].isascii() or len(a) < 4 or h.startswith('Flowborn'):
                continue
            most = 0 if len(a) < 6 else 1 if len(a) < 9 else 2
            for m in re.finditer(re.escape(a[0]), text):
                for n in range(len(a) - most, len(a) + most + 1):
                    w = text[m.start():m.start() + n]
                    if len(w) == n and not re.search(r'[^ก-๙]', w):
                        d = distance(a, w)
                        if d <= most:
                            hits.append((2 * d - len(a), abs(n - len(a)), m.start(), m.start() + n, h))
        out = []
        for *_, s, e, h in sorted(hits):
            if all(e <= s2 or s >= e2 for s2, e2, _ in out):
                out.append((s, e, h))
        # another hero that fits the same letters about as well: not sure which one is meant
        self_len = {(s, e): min(k for k, _, s2, e2, _ in hits if (s2, e2) == (s, e)) for s, e, _ in out}
        rivals = {h: {h2 for k, _, s2, e2, h2 in hits if h2 != h and s2 < e and e2 > s and k <= self_len[s, e]} for s, e, h in out}
        return out, rivals

    def _heroes(self, low):
        text, found = norm(low), []
        near, rivals = self._misspelled(low)
        for a, h in self.alias:
            pat = rf'(?<![a-z]){re.escape(a)}(?![a-z])' if a[0].isascii() else re.escape(a) + ('(?![กดบ])' if len(a) < 3 else '')      # ฉี, not ฉีก / ฉีด
            m = re.search(pat, text)
            if m and any(s < m.end() and m.start() < e and e - s >= m.end() - m.start() + 3 for s, e, _ in near):
                continue      # a short name inside or across a longer, slightly misspelled one (อลิสเตอ|เล่น ~ อเลน)
            if m:
                found.append((m.start(), h))
                text = text[:m.start()] + '\0' * (m.end() - m.start()) + text[m.end():]
        near = [(s, h) for s, e, h in near if '\0' not in text[s:e]]
        guessed = [h for _, h in near]      # the page can say "did you mean"
        unsure = [[h, *sorted(rivals[h])] for h in guessed if rivals[h]]
        found += near
        for m in re.finditer(r"[a-z][a-z']+(?: [a-z]+)?", text):      # small typos / missing ' in English names
            for w in (m[0], m[0].split()[0]):
                w = re.sub(r'[^a-z]', '', w)
                c = difflib.get_close_matches(w, self.latin, 3, .7) if len(w) >= 4 else []
                fit = [difflib.SequenceMatcher(None, n, w).ratio() for n in c]
                if c and fit[0] >= .8:
                    h = self.latin[c[0]]
                    found.append((m.start(), h))
                    guessed.append(h)
                    close = [self.latin[n] for n, f in zip(c, fit) if f >= fit[0] - .08]
                    if len(close) > 1:
                        unsure.append(close)
                    break
        if not found and re.search('flowborn|โฟล', text):
            return [h for h in self.kb.heroes if h.startswith('Flowborn')], [], []
        return list(dict.fromkeys(h for _, h in sorted(found))), guessed, unsure

    def _suggest(self, low):
        """No hero name found: heroes whose names look like a word in the question, for the visitor to choose from.
        Never used as an answer by itself, only as buttons, so a wrong suggestion costs one click."""
        out = []
        for w in re.findall(r"[a-z][a-z']+", low):
            w = w.replace("'", '')
            if len(w) < 3 or w in NOT_NAMES:
                continue
            fit = sorted(((difflib.SequenceMatcher(None, n, w).ratio(), n[:3] == w[:3], h) for n, h in self.latin.items()), reverse=True)
            near = [(same, f, h) for f, same, h in fit[:4] if f >= .6 and f >= fit[0][0] - .1]
            near = [h for *_, h in sorted(near, reverse=True)][:3]      # names that start the same way first: elan -> Eland'orr
            if near:
                out.append(near)
        text = sound(norm(re.sub(NOT_NAME_TH + r'|ทีม|เพื่อน|เรา|ผม|ฉัน|คน|ตำแหน่ง|เลน(?=\s|$|ไหน|อะไร|กลาง|ป่า|ออฟ|แครี่|โรม|มังกร)', lambda m: ' ' * len(norm(m[0])), low)))
        starts = {0} | {m.end() for m in re.finditer(rf'\s+|{sound(BEFORE_NAME)}', text)}
        whole = lambda s, n: not re.search(r'[^ก-๙]', text[s:s + n]) and len(text[s:s + n]) == n and (s + n == len(text) or text[s + n] == ' ')      # a whole word
        words = {text[s:s + n] for s in starts for n in range(2, 13) if whole(s, n)}
        same = [h for a, h in self.alias if not a[0].isascii() and len(skeleton(a)) >= 2 and skeleton(a) in {skeleton(w) for w in words}]
        if same:      # the same consonants: much stronger than a near spelling; the closest spelling first (ทอโร -> Toro)
            gap = {h: min(distance(sound(a), w) for w in words) for a, h in self.alias if h in same and not a[0].isascii()}
            out.append(sorted(set(same), key=lambda h: (gap[h], h))[:3])
            return out
        best = {}
        for a, h in self.alias:
            a = sound(a)
            if a[0].isascii() or len(a) < 4 or h.startswith('Flowborn'):
                continue
            most = 1 if len(a) < 7 else 2      # one letter more than the normal check allows
            for s in starts:
                for n in range(len(a) - most, len(a) + most + 1):
                    w = text[s:s + n]
                    if len(w) == n and whole(s, n):
                        d = distance(a, w)
                        if d <= most and d / len(a) < best.get(h, (1,))[0]:
                            best[h] = (d / len(a), s)
        if best:
            low_d = min(v[0] for v in best.values())
            out.append([h for h, v in sorted(best.items(), key=lambda x: x[1]) if v[0] <= low_d + .05][:3])
        return out

    def understand(self, q, meant=None):
        """meant: the hero the visitor chose after we asked back (one of the names in 'unsure')."""
        low, patches = self._dates(re.sub('ที่มี|ทีมมี(?!่)', ' มี', re.sub('โดนแบน', 'ถูกแบน', q.lower().replace('ไคร', 'ใคร'))))
        text = norm(low)
        hit = lambda table: [k for k, p in table.items() if re.search(norm(p), text)]
        heroes, guessed, unsure = self._heroes(low)
        intents = [k for k, (p, _) in INTENT.items() if re.search(norm(p), text)]
        if not heroes and not patches and set(intents) - {'patch', 'stats', 'win', 'ban'}:      # asks about one hero, but no name was found
            unsure = self._suggest(low)
        for g in [g for g in unsure if meant in g]:
            heroes = list(dict.fromkeys([meant if h in g else h for h in heroes] + [meant]))
            guessed = [meant if h in g else h for h in guessed]
            unsure.remove(g)
        return dict(heroes=heroes, guessed=guessed, unsure=unsure, patches=sorted(patches), intents=intents, lanes=hit(LANE_WORDS), tags=[k for k, p in TAG_WORDS.items() if re.search(p, low)])

    def search(self, q, top=5, meant=None):
        """Returns (what was understood, best documents with a score)."""
        u, kb = self.understand(q, meant), self.kb
        hs, ps, its = set(u['heroes']), set(u['patches']), u['intents']
        if not its and not hs and re.search('น้อยสุด|น้อยที่สุด|ไม่มีใคร(?:เลือก|เล่น|ใช้)|ไม่เคย(?:ถูก)?(?:เลือก|เล่น|ใช้)', q):
            its = ['stats']
        if u['lanes'] and not (hs or its or u['tags']):
            its = ['stats']      # only a lane was named: show who is played there now
        if not (hs or ps or its or u['tags']):
            return u, []
        want = {}
        for k in its:
            for i, t in enumerate(INTENT[k][1]):
                want[t] = max(want.get(t, 0), 8 - 2 * i)
        about_patch = bool(re.search(CHANGED, q.lower().replace('โดนแบน', ''))) or not set(its) & {'ban', 'stats'}
        about_patch = about_patch and not re.search('ทุกแพ', q) and ('patch' in its or (bool(ps) and not hs))
        gs, out = set(grams(q)), []
        first = u['heroes'][:4]
        out += [(100 - i, kb.pair_doc(first[0], b)) for i, b in enumerate(first[1:]) if not (b.startswith('Flowborn') and first[0].startswith('Flowborn'))]
        if len(first) == 1 and u['lanes']:      # "ตัวแก้ทาง Y'bneth เลนโรม": only opponents / partners of that lane
            for k in ('matchup', 'partner'):
                if k in its:
                    out += [(99 - j, kb.lane_doc(first[0], lane, 'partners' if k == 'partner' else 'matchup')) for j, lane in enumerate(u['lanes'])]
        for i, d in enumerate(kb.docs):
            t, s = d['type'], want.get(d['type'], 0)
            if hs:
                if not hs & set(d['heroes']):
                    continue
                s += 4 * (len(d['heroes']) == 1)
            elif t not in ('patch', 'meta', 'tag', 'rank'):      # documents about one hero, but no hero was asked for
                continue
            if t in ('patch', 'patch_change'):
                if not about_patch or (ps and d['patch'] not in ps):
                    continue
                s += 5 + kb.patches.index(d['patch']) / len(kb.patches)      # newer first
            elif t == 'meta':
                lane = d['id'].split(':')[2] if d['id'].startswith('meta:lane') else None
                s += (6 if lane in u['lanes'] else -20) if lane else 3 * ((d['id'] == 'meta:ban') == ('ban' in its))
                if about_patch and 'stats' not in its and 'ban' not in its:
                    s -= 6
            elif t == 'rank':
                if hs:
                    continue
                part = d['id'].split(':')      # rank:win, rank:win:patch, rank:win:lane:ป่า, rank:pick, rank:ban
                most = bool(re.search('สุด|อันดับ|น้อย|ไม่เคย|ไม่มีใคร', q))
                kind = 'win' if 'win' in its else 'ban' if 'ban' in its else 'pick'
                if part[1] != kind or not (kind == 'win' or most) or (part[-2] == 'lane' and part[-1] not in u['lanes']):
                    continue
                low = bool(re.search('น้อย|ไม่เคย|ไม่มีใคร|ต่ำ|แย่', q))      # only rankings know the bottom of the list
                s += 9 if kind == 'win' or low or re.search('รวม|ทั้งหมด|ทุกแพ', q) else 4
                s += 3 * (part[-2] == 'lane') + (2 if ps else -1) * (part[-1] == 'patch')
            elif t == 'tag':
                if hs or d['id'][4:] not in u['tags']:
                    continue
                s += 12
            if s > 0:
                out.append((s + self.bm25(gs, i) / 12, d))
        out.sort(key=lambda x: -x[0])
        return u, [dict(d, score=round(s, 2)) for s, d in out[:top]]


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    u, r = Search().search(' '.join(sys.argv[1:]))
    print(u)
    for d in r:
        print(f"{d['score']:6.2f} {d['id']:32s} {d['text'][:260]}  [{d['source']}]")

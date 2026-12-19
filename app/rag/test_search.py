"""Does the search find the right document?   python app/rag/test_search.py

Each question lists the accepted document ids (any one counts); [] = the search must find nothing.
DEV questions may be used to tune the rules; HOLD questions were written before the first run and are only for measuring.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from search import Search  # noqa: E402

P = '2026-11-26'
DEV = [
    ('แพตช์ล่าสุดใครโดนเนิร์ฟบ้าง', [f'patch:{P}']),
    ('แพทช์ 29 ก.ย. ปรับใครบ้าง', ['patch:2026-09-29']),
    ('เดือนกุมภาพันธ์มีฮีโร่ไหนโดนบัฟ', ['patch:2026-02-05', 'patch:2026-02-14', 'patch:2026-02-27']),
    ('Preyta โดนอะไรในแพตช์ล่าสุด', [f'change:{P}:Preyta']),
    ('Aoi โดนบัฟไหม', [f'change:{P}:Aoi']),
    ('Zip เล่นเลนไหน', ['profile:Zip']),
    ('zip มี CC อะไรบ้าง', ['profile:Zip']),
    ('ใครชนะ Florentino บ่อย', ['matchup:Florentino']),
    ('ฟลอเรนติโน่แพ้ทางใคร', ['matchup:Florentino']),
    ('ทำไมคนชอบแบน Rouie', ['stats:Rouie']),
    ('รูอี้ถูกแบนบ่อยแค่ไหน', ['stats:Rouie']),
    ('คู่หูของ Hayate มีใครบ้าง', ['partners:Hayate']),
    ('Dolia เข้ากับใคร', ['partners:Dolia']),
    ('Hayate กับ Toro เล่นด้วยกันดีไหม', ['pair:Hayate:Toro']),
    ('Florentino เจอ Qi เป็นยังไง', ['pair:Florentino:Qi']),
    ('แพตช์นี้ฮีโร่ไหนฮิต', ['meta:pick']),
    ('ตอนนี้ควรแบนใคร', ['meta:ban']),
    ('เลนกลางตัวไหนมาแรง', ['meta:lane:กลาง']),
    ('ป่าตัวไหนนิยมในแพตช์ล่าสุด', ['meta:lane:ป่า']),
    ('ตัวไหนมีฮีลบ้าง', ['tag:heal']),
    ('โรมตัวไหนมีสตัน', ['tag:stun']),
    ('ฮีโร่ตัวไหนวินเรตน้อยสุด', ['rank:win']),
    ('ใครอัตราชนะสูงที่สุด', ['rank:win']),
    ('แพตช์นี้ใครวินเรทเยอะสุด', ['rank:win:patch', 'rank:win']),
    ('ป่าตัวไหนวินเรตสูงสุด', ['rank:win:lane:ป่า']),
    ('ฮีโร่ไหนไม่เคยถูกเลือกเลย', ['rank:pick']),
    ('ตัวไหนโดนแบนมากสุดรวมทุกแพตช์', ['rank:ban']),
    ('วินเรต Rouie เท่าไร', ['stats:Rouie']),
    ("ตัวแก้ทาง Y'bneth ในตำแหน่ง Roaming", ["matchup:Y'bneth:lane:โรม"]),
    ('คู่หูเลนป่าของ Hayate', ['partners:Hayate:lane:ป่า']),
    ('florentinno เล่นตำแหน่งอะไร', ['profile:Florentino']),
    ('วันนี้อากาศเป็นยังไง', []),
    ('ช่วยเขียนโค้ด python ให้หน่อย', []),
]
HOLD = [
    ('วินเรท Nakroth เท่าไหร่', ['stats:Nakroth']),
    ('นาครอธเล่นป่าหรือออฟ', ['profile:Nakroth']),
    ('อยากได้ตัวปัดกระสุน มีใครบ้าง', ['tag:blocks_projectile']),
    ('Marja กับ Evita ใครชนะ', ['pair:Marja:Evita']),
    ('แครี่ที่คนใช้เยอะตอนนี้', ['meta:lane:แครี่']),
    ('Keera แพ้ใคร', ['matchup:Keera']),
    ('ลิเลียน่าควรจับคู่กับใคร', ['partners:Liliana']),
    ('แพตช์มีนาคมมีอะไรเปลี่ยน', ['patch:2026-03-11']),
    ("Y'bneth เก่งอะไร", ["profile:Y'bneth"]),
    ('ซัพตัวไหนน่าเล่น', ['meta:lane:โรม']),
    ('ตัวไหนล่องหนได้', ['tag:stealth']),
    ('eland orr ดีไหม', ["stats:Eland'orr"]),
    ('เอลันดอร์แก้ทางใครได้', ["matchup:Eland'orr"]),
    ('ฮีโร่ที่โดนรีเวิร์กเดือนมกราคม', ['patch:2026-01-21', 'patch:2026-01-23']),
    ('ใครเป็นนายกคนปัจจุบัน', []),
    ('เมสซี่ยิงกี่ประตู', []),
]


def run(S, rows, name):
    a1 = a3 = 0
    for q, exp in rows:
        u, r = S.search(q)
        ids = [d['id'] for d in r]
        ok1 = bool(ids) and ids[0] in exp if exp else not ids
        ok3 = bool(set(ids[:3]) & set(exp)) if exp else not ids
        a1 += ok1
        a3 += ok3
        if not ok1:
            print(f"  {'top3' if ok3 else 'MISS'}  {q} -> {ids[:3]}, expected {exp}; understood {u}")
    print(f'{name}: first document right {a1}/{len(rows)}, in the first three {a3}/{len(rows)}')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    S = Search()
    print(len(S.kb.docs), 'documents')
    run(S, DEV, 'development questions')
    run(S, HOLD, 'hold-out questions')

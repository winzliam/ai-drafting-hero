"""Build app/database/drafting.db from the reviewed files in Data/.

Data/ is read only. Run from anywhere:
    python app/database/build_db.py
The old database file is replaced on every run (it is a generated copy).
"""
import csv
import datetime
import glob
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'Data'
HERE = Path(__file__).resolve().parent
DB = HERE / 'drafting.db'


def rows(path):
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def main():
    tmp = DB.with_suffix('.db.tmp')
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.executescript((HERE / 'schema.sql').read_text(encoding='utf-8'))

    # heroes
    db = json.load(open(DATA / 'hero_database.json', encoding='utf-8'))
    names = sorted(db)
    con.executemany('INSERT INTO heroes VALUES (?,?,?)', [(i, h, json.dumps(db[h])) for i, h in enumerate(names)])

    # hero tags (wide table, columns follow the CSV)
    tags = rows(DATA / 'hero_tags.csv')
    # SPECIAL_TAGS are stored in the table but kept out of meta.tag_columns, so they only reach
    # the models through feature sets that ask for them by name (ult_value: v2u+, counter-pair tags: v2x)
    SPECIAL_TAGS = ('ult_value', 'blocks_projectile', 'projectile_reliant', 'anti_fast_attacker', 'fast_attacker',
                    'frontline_roam')   # frontline_roam: rule in the web ranking only (Rouie wants a tank/initiator roam)
    all_cols = [c for c in tags[0] if c not in ('hero', 'confirmed', 'differs_from_ai')]
    tag_cols = [c for c in all_cols if c not in SPECIAL_TAGS]
    con.execute('CREATE TABLE hero_tags (hero TEXT PRIMARY KEY REFERENCES heroes(name), '
                + ', '.join(f'"{c}" INTEGER' for c in all_cols) + ')')
    con.executemany(f'INSERT INTO hero_tags VALUES ({",".join("?" * (len(all_cols) + 1))})',
                    [[r['hero']] + [1 if r[c] == 'y' else 0 for c in all_cols] for r in tags])

    prof = rows(DATA / 'hero_profile.csv')
    con.executemany('INSERT INTO hero_profile VALUES (?,?,?,?,?,?,?,?)',
                    [(r['hero'], r['lane_in_db'], r['lane_played'], int(r['picks']), r['style'], r['cc'], r['skill_note_ai'], r['highlight']) for r in prof])

    # matches + draft actions
    info = {r['json_file']: r for r in rows(DATA / 'match_info.csv')}
    n_act = 0
    for f in sorted(glob.glob(str(DATA / 'matches' / '*.json'))):
        fn = os.path.basename(f)
        d = json.load(open(f, encoding='utf-8'))
        i = info[fn]
        date_key = i['date'] or i['date_range'].split('..')[0]
        con.execute('INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (fn, d['category'], d['tournament'], d['stage'], d['week'], d['day'], d['team1'], d['team2'], d['game'],
                     d['winner'], d['duration'], d['blue_side'], d['red_side'], d['draft_mode'], d['source_image'],
                     date_key, i['date_basis'], i['patch'], i['patch_basis'], int('AIC' in i['source_image'])))
        for side in ('blue', 'red'):
            for b in d[side + '_bans']:
                con.execute('INSERT INTO draft_actions VALUES (?,?,?,?,?,?)',
                            (fn, side, 'ban', b['order'], b['hero'] if b['hero'] in db else None, None)); n_act += 1
            for p in d[side + '_picks']:
                con.execute('INSERT INTO draft_actions VALUES (?,?,?,?,?,?)',
                            (fn, side, 'pick', p['order'], p['hero'], p['role'])); n_act += 1

    pc = rows(DATA / 'patch_cumulative.csv')
    con.executemany('INSERT INTO patch_cumulative VALUES (?,?,?,?,?,?,?,?,?,?)',
                    [(r['patch'], r['hero'], *(float(r[c]) if r[c] != '' else None for c in ('cum_buff', 'cum_nerf', 'cum_adjust', 'cum_rework', 'net_score')),
                      r['changed_this_patch'], float(r['patches_since_change']) if r['patches_since_change'] != '' else None,
                      float(r['released_in_2026']) if r['released_in_2026'] != '' else None) for r in pc])
    ch = rows(DATA / 'patch_changes.csv')
    con.executemany('INSERT INTO patch_changes VALUES (?,?,?,?,?,?)',
                    [(r['patch'], r['hero'], r['type'], r['summary'], r['name_on_site'], r['in_hero_database']) for r in ch])

    con.executemany('INSERT INTO meta VALUES (?,?)', [
        ('built_at', datetime.datetime.now().isoformat(timespec='seconds')),
        ('source', str(DATA)),
        ('tag_columns', json.dumps(tag_cols)),
        ('special_tag_columns', json.dumps([c for c in SPECIAL_TAGS if c in all_cols])),
    ])
    con.commit()

    # sanity checks
    n_m = con.execute('SELECT COUNT(*) FROM matches').fetchone()[0]
    bad = con.execute("SELECT COUNT(*) FROM draft_actions WHERE action='pick' AND hero NOT IN (SELECT name FROM heroes)").fetchone()[0]
    con.close()
    if bad:
        sys.exit(f'{bad} picks reference unknown heroes; database not replaced')
    if DB.exists():
        DB.unlink()
    tmp.rename(DB)
    print(f'built {DB}: heroes {len(names)}, tags {len(tag_cols)}, matches {n_m}, draft actions {n_act}, '
          f'patch rows {len(pc)}, patch changes {len(ch)}')


if __name__ == '__main__':
    main()

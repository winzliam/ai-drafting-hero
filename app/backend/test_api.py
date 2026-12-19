"""End-to-end test of the running web API (start it first: python app/backend/main.py).

    python app/backend/test_api.py
Plays a full 18-slot draft by always choosing the model's first recommendation, checks the rules,
replays two recorded matches and checks the error handling.
"""
import json
import sys
import urllib.error
import urllib.request

BASE = 'http://127.0.0.1:8000'
fails = []


def call(path, body=None):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'}, method='GET' if body is None else 'POST')
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read() or b'null') if r.headers.get('content-type', '').startswith('application/json') else r.read()
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def check(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        fails.append(msg)


# --- meta + static files
st, meta = call('/api/meta')
check(st == 200 and len(meta['heroes']) == 123 and len(meta['slots']) == 18, f'meta: {len(meta["heroes"])} heroes, {len(meta["slots"])} slots)')
check('version' not in meta and 'eval' not in meta and 'n_trees' not in meta, 'meta hides model details')
st, page = call('/')
check(st == 200 and b'DraftVictory' in page, 'index.html served')
st, tr = call('/api/trending')
check(st == 200 and len(tr['heroes']) == 8 and all(h in meta['heroes'] for h in tr['heroes']), f'trending: {tr["heroes"][:3]}...')
for f in ('/app.js', '/style.css'):
    st, _ = call(f); check(st == 200, f'{f} served')
st, img = call('/api/hero-image/Airi'); check(st == 200 and img[:4] == b'\x89PNG', 'hero image')
st, _ = call('/api/hero-image/..%2F..%2Fhero_database.json'); check(st == 404, 'hero image path traversal refused')
st, _ = call('/api/team-image/bmg'); check(st in (200, 404), 'team image endpoint')

# --- full draft, always taking the first recommendation
state = dict(blue_team='bmg', red_team='gam', game_no=1, bans={'blue': [], 'red': []}, picks={'blue': [], 'red': []}, top=10)
order = []
for step in range(19):
    st, r = call('/api/recommend', state)
    if st != 200:
        check(False, f'recommend failed at step {step}: {r}'); break
    if r['done']:
        break
    order.append((r['slot'], r['side'], r['action']))
    names = [x['hero'] for x in r['recommendations']]
    taken = {h for sd in ('blue', 'red') for h in state['bans'][sd]} | {p['hero'] for sd in ('blue', 'red') for p in r['state']['picks'][sd]}
    if taken & set(names):
        check(False, f'slot {r["slot"]}: recommended an unavailable hero {taken & set(names)}')
    hero = names[0]
    if r['action'] == 'ban':
        state['bans'][r['side']].append(hero)
    else:
        state['picks'] = {sd: [dict(p) for p in r['state']['picks'][sd]] for sd in ('blue', 'red')}
        state['picks'][r['side']].append({'hero': hero})
expected = [(1, 'blue', 'ban'), (2, 'red', 'ban'), (3, 'blue', 'ban'), (4, 'red', 'ban'), (5, 'blue', 'pick'), (6, 'red', 'pick'),
            (7, 'red', 'pick'), (8, 'blue', 'pick'), (9, 'blue', 'pick'), (10, 'red', 'pick'), (11, 'red', 'ban'), (12, 'blue', 'ban'),
            (13, 'red', 'ban'), (14, 'blue', 'ban'), (15, 'red', 'pick'), (16, 'blue', 'pick'), (17, 'blue', 'pick'), (18, 'red', 'pick')]
check(order == expected, 'slots follow the official Global Ban Pick order (18 slots)')
check(r['done'], 'draft finished after 18 slots')
for sd in ('blue', 'red'):
    lanes = [p['role'] for p in r['state']['picks'][sd]]
    check(len(set(lanes)) == 5, f'{sd} got 5 different lanes: {lanes}')
print('final draft:', json.dumps(r['state'], ensure_ascii=False))

# --- rules / errors
s2 = dict(bans={'blue': ['Airi'], 'red': ['Airi']}); st, e = call('/api/recommend', s2); check(st == 400, f'duplicate hero refused: {e.get("detail")}')
s2 = dict(bans={'blue': ['NotAHero']}); st, e = call('/api/recommend', s2); check(st == 400, f'unknown hero refused: {e.get("detail")}')
s2 = dict(bans={'blue': ['Airi']}, picks={'blue': ['Dolia']}); st, e = call('/api/recommend', s2); check(st == 400, f'skipping slots refused: {e.get("detail")}')
s2 = dict(bans={'blue': ['Airi', 'Aoi'], 'red': ['Amily', 'Arum']}, picks={'blue': [{'hero': 'Dolia', 'role': 'Roaming'}], 'red': [{'hero': 'Baldum', 'role': 'Roaming'}, {'hero': 'Krizzix', 'role': 'Roaming'}]})
st, e = call('/api/recommend', s2); check(st == 400, f'two heroes in one lane refused: {e.get("detail")}')
s2 = dict(game_no=2, used_blue=['Dolia'], bans={'blue': ['Airi', 'Aoi'], 'red': ['Amily', 'Arum']})
st, r2 = call('/api/recommend', dict(s2, top=0))
flag = [x for x in r2['recommendations'] if x['hero'] == 'Dolia']
check(st == 200 and flag and flag[0]['used_by_team_earlier'], 'hero used earlier in the series is flagged for that team')
s3 = dict(bans={'blue': ['Airi', 'Aoi'], 'red': ['Amily', 'Arum']}, top=0)
st, r3 = call('/api/recommend', s3)
rank_free = [x['hero'] for x in r3['recommendations']].index('Dolia') + 1
rank_used = [x['hero'] for x in r2['recommendations']].index('Dolia') + 1
check(rank_used > rank_free, f'Dolia ranks lower when blue already used it (rank {rank_free} -> {rank_used})')

# --- replay
st, ms = call('/api/matches'); check(st == 200 and len(ms) == 1177, f'match list {len(ms)}')
aic = [m for m in ms if m['is_aic']][0]
st, rp = call(f'/api/matches/{aic["match_id"]}/replay')
check(st == 200 and len(rp['steps']) == 18, f'replay {aic["match_id"]}: top-10 {rp["summary"]["top10"]}/{rp["summary"]["slots"]}, top-1 {rp["summary"]["top1"]}')
normal = [m for m in ms if m['mode'] != 'global_ban_pick'][0]
st, e = call(f'/api/matches/{normal["match_id"]}/replay'); check(st == 400, 'replay of normal ban pick refused')
st, e = call('/api/matches/nope.json/replay'); check(st == 404, 'unknown match 404')

# --- Flowborn: one team cannot have both, the two teams can
st0 = dict(bans={'blue': ['Rouie', 'Tamyn'], 'red': ['Dolia', 'Marja']}, picks={'blue': ['Flowborn(Mage)']}, top=0)
st, r = call('/api/recommend', st0)
check(st == 200 and 'Flowborn(Carry)' in [x['hero'] for x in r['recommendations']], 'Flowborn: red may pick Carry when blue has Mage')
st, r = call('/api/recommend', dict(st0, picks={'blue': ['Flowborn(Mage)'], 'red': ['Billow', 'Lorion']}))
check(st == 200 and r['side'] == 'blue' and 'Flowborn(Carry)' not in [x['hero'] for x in r['recommendations']], 'Flowborn: blue is not offered Carry after Mage')
st, r = call('/api/recommend', dict(st0, picks={'blue': ['Flowborn(Mage)', 'Flowborn(Carry)'], 'red': ['Billow']}))
check(st == 400, 'Flowborn: both in one team refused')

# --- ask (only questions that never reach Gemini, so the test uses no quota)
st, lf = call('/api/ask/left'); check(st == 200 and lf['left'] <= lf['per_day'], f'ask: {lf["left"]} questions left today')
st, r = call('/api/ask', {'question': 'teemi เล่นเลนไหน'})
check(st == 200 and r['status'] == 'ask_back' and set(r['options']) == {'Teemee', 'Teeri'} and r['left'] == lf['left'], 'ask: unclear name asks back, not counted')
st, r = call('/api/ask', {'question': ''}); check(st == 422, 'ask: empty question refused')
st, r = call('/api/ask', {'question': 'ก' * 301}); check(st == 422, 'ask: too long question refused')
check('raw' not in json.dumps(r) and 'understood' not in call('/api/ask', {'question': 'teemi เล่นเลนไหน'})[1], 'ask: internal fields not sent')

print('\nALL PASSED' if not fails else f'\n{len(fails)} FAILED')
sys.exit(1 if fails else 0)

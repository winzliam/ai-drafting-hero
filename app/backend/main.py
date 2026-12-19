"""Web API + static frontend for AI Drafting Hero.

    python app/backend/main.py            -> http://127.0.0.1:8000   (this computer only)

Hosting (Render, see make_deploy.py): HOST=0.0.0.0, PORT is set by the host, DRAFTHERO_PUBLIC=1 hides the
API docs page and the raw match-data endpoints (/api/matches...), which the web pages do not use.
"""
import hashlib
import os
import re
import sqlite3
import sys
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Optional, Union

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from recommender import DraftError, Recommender, ROLE_NAMES, SLOTS, TL  # noqa: E402
import analyze as analyzer  # noqa: E402
sys.path.insert(0, str(ROOT / 'app' / 'rag'))
import ask as rag  # noqa: E402

DATA = ROOT / 'Data'
FRONTEND = ROOT / 'app' / 'frontend'
DB_PATH = ROOT / 'app' / 'database' / 'drafting.db'

PUBLIC = os.environ.get('DRAFTHERO_PUBLIC') == '1'
app = FastAPI(title='AI Drafting Hero', docs_url=None if PUBLIC else '/api/docs', redoc_url=None, openapi_url=None if PUBLIC else '/openapi.json')
rec = Recommender()


def _hero_info():
    con = sqlite3.connect(DB_PATH)
    prof = {r[0]: dict(lane_played=r[1], style=r[2], cc=r[3], highlight=r[4], picks=r[5])
            for r in con.execute('SELECT hero, lane_played, style, cc, highlight, picks FROM hero_profile')}
    teams = {}
    for t, n, last, tour, cat in con.execute(
            "SELECT team, COUNT(*), MAX(date_key), MAX(tournament), MAX(category) FROM ("
            " SELECT blue_team AS team, date_key, tournament, category FROM matches UNION ALL"
            " SELECT red_team, date_key, tournament, category FROM matches) GROUP BY team"):
        teams[t] = dict(games=n, last_date=last, tournament=tour, category=cat,
                        has_image=(DATA / 'teams_dataset_picture' / t / '1.png').exists())
    # games in the Thai pro league only (Feature 1 "AI team" list shows pro-league teams)
    for t, n, last in con.execute(
            "SELECT team, COUNT(*), MAX(date_key) FROM ("
            " SELECT blue_team AS team, date_key FROM matches WHERE category = 'Pro League' UNION ALL"
            " SELECT red_team, date_key FROM matches WHERE category = 'Pro League') GROUP BY team"):
        teams[t].update(pro_games=n, pro_last_date=last)
    # Thai league teams: played a domestic RPL season (summer / winter). The 'Pro League' category also holds the
    # international events APL and AIC, where foreign teams (fpt, dcg, one, ank, fl, bmg, ...) appear.
    for (t,) in con.execute(
            "SELECT DISTINCT team FROM ("
            " SELECT blue_team AS team, stage FROM matches WHERE category = 'Pro League' UNION ALL"
            " SELECT red_team, stage FROM matches WHERE category = 'Pro League')"
            " WHERE stage NOT LIKE 'APL%' AND stage NOT LIKE 'AIC%'"):
        teams[t]['thai_league'] = True
    # pro-league games in the latest patch: the "AI team" list shows only teams active in the current patch
    latest = con.execute('SELECT MAX(patch) FROM matches').fetchone()[0]
    for t, n in con.execute(
            "SELECT team, COUNT(*) FROM ("
            " SELECT blue_team AS team FROM matches WHERE category = 'Pro League' AND patch = ? UNION ALL"
            " SELECT red_team FROM matches WHERE category = 'Pro League' AND patch = ?) GROUP BY team", (latest, latest)):
        teams[t]['pro_games_latest_patch'] = n
    con.close()
    return prof, teams


HERO_PROFILE, TEAM_INFO = _hero_info()


# ---------- request models
class PickIn(BaseModel):
    hero: str
    role: Optional[str] = None


class DraftState(BaseModel):
    patch: Optional[str] = None
    blue_team: Optional[str] = None
    red_team: Optional[str] = None
    game_no: int = Field(1, ge=1, le=7)
    used_blue: list[str] = []
    used_red: list[str] = []
    bans: dict[str, list[Optional[str]]] = {}
    picks: dict[str, list[Union[PickIn, str]]] = {}
    top: int = Field(10, ge=0, le=200)    # 0 = return every available hero
    patch_weight: float = Field(0.0, ge=0, le=10)   # >0: lean the ranking towards this patch's pick/ban rates
    rules: bool = False   # apply the user's draft rules to the ranking (e.g. Rouie wants a tank/initiator roam)


def _state_dict(st: DraftState):
    d = st.model_dump()
    d['picks'] = {sd: [p if isinstance(p, str) else p for p in lst] for sd, lst in d.get('picks', {}).items()}
    return d


# ---------- API
@app.get('/api/meta')
def meta():
    m = rec.meta()
    m['hero_profile'] = HERO_PROFILE
    m['team_info'] = TEAM_INFO
    m['tags'] = {h: [c for c, v in zip(rec.store.TC, rec.store.T[i]) if v] for i, h in enumerate(rec.H)}
    return m


@app.post('/api/recommend')
def recommend(st: DraftState):
    try:
        top = st.top if st.top > 0 else 10_000
        return rec.recommend(_state_dict(st), top=top, patch_weight=st.patch_weight, rules=st.rules)
    except DraftError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get('/api/trending')
def trending(n: int = 8):
    """Heroes most often picked or banned in the latest patch (home page strip). Names only, no numbers."""
    from collections import Counter
    p = max(rec.store.patches)
    c = Counter()
    for m in rec.store.M:
        if m['patch'] != p:
            continue
        for sd in ('blue', 'red'):
            c.update(rec.H[h] for h in m['banord'][sd] if h is not None)
            c.update(rec.H[h] for h, _ in m['picks'][sd])
    top = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:max(1, min(n, 20))]
    return dict(patch=p, heroes=[h for h, _ in top])


@app.get('/api/hero-image/{name}')
def hero_image(name: str):
    if name not in rec.HI:
        raise HTTPException(404, 'unknown hero')
    # square icons matched to the in-game hero select (sources in Data/hero_icons/sources.csv)
    p = DATA / 'hero_icons' / (re.sub(r'[^A-Za-z0-9()]', '_', name) + '.png')
    if p.exists():
        return FileResponse(p, headers={'Cache-Control': 'max-age=86400'})
    p = DATA / 'hero_dataset_picture' / name / '1.png'
    if not p.exists():   # folders on disk replace the apostrophe, e.g. Eland_orr
        p = DATA / 'hero_dataset_picture' / name.replace("'", '_') / '1.png'
    if not p.exists():
        raise HTTPException(404, 'no image')
    return FileResponse(p, headers={'Cache-Control': 'max-age=86400'})


@app.get('/api/team-image/{code}')
def team_image(code: str):
    if code not in TEAM_INFO or not TEAM_INFO[code]['has_image']:
        raise HTTPException(404, 'no image')
    return FileResponse(DATA / 'teams_dataset_picture' / code / '1.png', headers={'Cache-Control': 'max-age=86400'})


@app.get('/api/matches', include_in_schema=not PUBLIC)
def matches():
    _private()
    M = rec.store.M
    out = []
    for m in reversed(M):
        out.append(dict(match_id=m['fn'], date=m['date'], tournament=m['series'][0], stage=m['series'][1], week=m['series'][2],
                        day=m['series'][3], blue=m['team']['blue'], red=m['team']['red'], game=m['game'], mode=m['mode'],
                        is_aic=m['test'], winner=m['team']['blue'] if m['bluewin'] else m['team']['red']))
    return out


def _match_state(m):
    """Full draft of a recorded match in API format, plus heroes each team used earlier in the series."""
    H = rec.H
    used = {m['team']['blue']: set(), m['team']['red']: set()}
    for q in rec.fb.ser[m['series']]:
        mq = rec.store.M[q]
        if mq['game'] < m['game']:
            for sd in ('blue', 'red'):
                if mq['team'][sd] in used:
                    used[mq['team'][sd]].update(H[h] for h, _ in mq['picks'][sd])
    return dict(patch=m['patch'], blue_team=m['team']['blue'], red_team=m['team']['red'], game_no=m['game'],
                used_blue=sorted(used[m['team']['blue']]), used_red=sorted(used[m['team']['red']]),
                bans={sd: [H[h] if h is not None else None for h in m['banord'][sd]] for sd in ('blue', 'red')},
                picks={sd: [dict(hero=H[h], role=ROLE_NAMES[r]) for h, r in m['picks'][sd]] for sd in ('blue', 'red')})


def _private():
    if PUBLIC:   # raw match data stays off the public site
        raise HTTPException(404, 'not found')


def _find(match_id):
    _private()
    for m in rec.store.M:
        if m['fn'] == match_id:
            return m
    raise HTTPException(404, 'unknown match')


@app.get('/api/matches/{match_id}')
def match(match_id: str):
    m = _find(match_id)
    return dict(match_id=match_id, mode=m['mode'], is_aic=m['test'], winner=m['team']['blue'] if m['bluewin'] else m['team']['red'],
                tournament=m['series'][0], stage=m['series'][1], date=m['date'], state=_match_state(m))


@app.get('/api/matches/{match_id}/replay')
def replay(match_id: str):
    """For every slot of a recorded draft: the hero actually chosen and its rank in the model's list at that moment."""
    m = _find(match_id)
    if m['mode'] != 'global_ban_pick':
        raise HTTPException(400, 'replay needs a global ban pick game (the slot order of normal ban pick is unknown)')
    full = _match_state(m)
    steps = []
    for (sd, ac, n) in SLOTS:
        t = TL[(sd, ac, n)]
        st = dict(full)
        st['bans'] = {s: [] for s in ('blue', 'red')}
        st['picks'] = {s: [] for s in ('blue', 'red')}
        for (s2, a2, n2) in SLOTS:
            if TL[(s2, a2, n2)] >= t:
                continue
            if a2 == 'ban':
                st['bans'][s2].append(full['bans'][s2][n2 - 1])
            else:
                st['picks'][s2].append(full['picks'][s2][n2 - 1])
        actual = full['bans'][sd][n - 1] if ac == 'ban' else full['picks'][sd][n - 1]['hero']
        if actual is None:
            steps.append(dict(slot=t, side=sd, action=ac, n=n, actual=None, rank=None, of=None, top=[]))
            continue
        try:
            out = rec.recommend(st, top=10_000)
        except DraftError as e:
            steps.append(dict(slot=t, side=sd, action=ac, n=n, actual=actual, rank=None, of=None, top=[], error=str(e)))
            continue
        names = [r['hero'] for r in out['recommendations']]
        steps.append(dict(slot=t, side=sd, action=ac, n=n, actual=actual, rank=names.index(actual) + 1 if actual in names else None,
                          of=len(names), top=names[:10]))
    ranked = [s['rank'] for s in steps if s['rank']]
    return dict(match_id=match_id, steps=steps, in_training_data=True,
                summary=dict(slots=len(ranked), top1=sum(r <= 1 for r in ranked), top5=sum(r <= 5 for r in ranked), top10=sum(r <= 10 for r in ranked)))


@app.post('/api/analyze')
def analyze_draft(st: DraftState):
    """Feature 2: analyse a finished draft (both sides, every slot, what each side could change)."""
    d = _state_dict(st)
    if sum(1 for sd in ('blue', 'red') for _ in d['picks'].get(sd, [])) < 10:
        raise HTTPException(400, 'the draft must have 5 picks per side')
    try:
        return analyzer.analyze(rec, d)
    except DraftError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get('/api/matches/{match_id}/analyze')
def analyze_match(match_id: str):
    m = _find(match_id)
    out = analyzer.analyze(rec, _match_state(m))
    out.update(match_id=match_id, mode=m['mode'], winner=m['team']['blue'] if m['bluewin'] else m['team']['red'],
               state=_match_state(m), in_training_data=True,
               note=None if m['mode'] == 'global_ban_pick' else 'normal ban pick: slot order is assumed, ranks are approximate')
    return out


# ---------- ถาม-ตอบ AI (RAG): questions go to Gemini, so each visitor gets a small daily number
ASK_PER_DAY = int(os.environ.get('ASK_PER_DAY', '15'))        # per visitor
ASK_PER_MIN = 5                                                # per visitor, against fast repeated clicks
ASK_ALL_DAY = int(os.environ.get('ASK_ALL_DAY', '300'))       # whole site, keeps us inside the free quota
_ask = {'bot': None, 'day': None, 'all': 0, 'seen': defaultdict(deque)}
_ask_lock = threading.Lock()


class AskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=rag.MAX_QUESTION)
    meant: Optional[str] = Field(None, max_length=40)      # hero chosen after we asked back


def _visitor(request: Request):
    """A one-way hash of the address (Render puts the real one first in X-Forwarded-For), kept in memory only."""
    ip = (request.headers.get('x-forwarded-for') or '').split(',')[0].strip() or (request.client.host if request.client else '')
    return hashlib.sha256(ip.encode()).hexdigest()[:16]


def _left(who, now):
    """(questions left today for this visitor, seconds to wait or 0). Drops counts from earlier days."""
    day = time.strftime('%Y-%m-%d', time.gmtime(now + 7 * 3600))      # Thai day
    if _ask['day'] != day:
        _ask.update(day=day, all=0, seen=defaultdict(deque))
    seen = _ask['seen'][who]
    left = max(0, min(ASK_PER_DAY - len(seen), ASK_ALL_DAY - _ask['all']))
    recent = [t for t in seen if now - t < 60]
    wait = int(60 - (now - recent[0])) + 1 if len(recent) >= ASK_PER_MIN else 0
    return left, wait


@app.get('/api/ask/left')
def ask_left(request: Request):
    with _ask_lock:
        left, _ = _left(_visitor(request), time.time())
    return {'left': left, 'per_day': ASK_PER_DAY, 'ready': bool(rag.load_key())}


@app.post('/api/ask')
def ask_question(q: AskIn, request: Request):
    """The question is not stored or logged. Only the count per visitor is kept, in memory, for today."""
    who, now = _visitor(request), time.time()
    with _ask_lock:
        left, wait = _left(who, now)
        if not left:
            raise HTTPException(429, 'วันนี้ถามครบจำนวนแล้ว ลองใหม่พรุ่งนี้')
        if wait:
            raise HTTPException(429, f'ถามเร็วเกินไป รออีก {wait} วินาที')
        if _ask['bot'] is None:
            _ask['bot'] = rag.Ask()
    rag.USED.n = 0
    try:
        r = _ask['bot'].ask(q.question, meant=q.meant)
    except rag.AskError as e:
        raise HTTPException(503, 'ระบบถามตอบยังไม่เปิดใช้' if 'GEMINI_API_KEY' in str(e) else str(e)) from None
    finally:
        if rag.USED.n:      # only questions that reached Gemini are counted
            with _ask_lock:
                _left(who, now)
                _ask['seen'][who].append(now)
                _ask['all'] += 1
    with _ask_lock:
        left, _ = _left(who, time.time())
    guessed = r['understood']['guessed'] if r['status'] == 'ok' and not q.meant else []
    answer = re.sub(r'^\(เข้าใจว่าหมายถึง [^)]*\)\s*', '', r['answer'])
    return dict(status=r['status'], answer=answer, guessed=guessed, options=r.get('options', []), left=left,
                sources=[dict(no=s['no'], title=s['title'], source=s['source'], text=s['text']) for s in r['sources']])


@app.get('/', include_in_schema=False)
@app.get('/index.html', include_in_schema=False)
def index_page():
    """index.html with app.js / style.css URLs stamped with their file time (app.js?v=...),
    so browsers can never keep running an old cached copy after a code change."""
    html = (FRONTEND / 'index.html').read_text(encoding='utf-8')
    for f in ('app.js', 'style.css'):
        v = int((FRONTEND / f).stat().st_mtime)
        html = html.replace(f'"{f}"', f'"{f}?v={v}"')
    return HTMLResponse(html, headers={'Cache-Control': 'no-cache'})


@app.middleware('http')
async def no_stale_frontend(request, call_next):
    """Make browsers revalidate index.html / app.js / style.css on every load (cheap 304 via ETag),
    so a code update shows up without Ctrl+F5."""
    resp = await call_next(request)
    if not request.url.path.startswith('/api/'):
        resp.headers['Cache-Control'] = 'no-cache'
    return resp


app.mount('/', StaticFiles(directory=FRONTEND, html=True), name='frontend')

if __name__ == '__main__':
    uvicorn.run(app, host=os.environ.get('HOST', '127.0.0.1'), port=int(os.environ.get('PORT', '8000')))

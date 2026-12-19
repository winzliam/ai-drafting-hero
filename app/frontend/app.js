'use strict';
// ---------------------------------------------------------------- state
const S = {
  meta: null,
  series: null,   // the series on the board: S.f1 (ดราฟต์แข่ง) or S.review (วิเคราะห์ดราฟต์)
};
const SIDE_TH = { blue: 'น้ำเงิน', red: 'แดง' };
const ACT_TH = { ban: 'แบน', pick: 'เลือก' };
const LANE_TH = { 'Dark Slayer Lane': 'ออฟ', 'Jungle': 'ป่า', 'Mid Lane': 'กลาง', 'Abyssal Dragon Lane': 'แครี่', 'Roaming': 'โรม' };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const heroImg = (h) => `/api/hero-image/${encodeURIComponent(h)}`;
const teamImg = (t) => `/api/team-image/${encodeURIComponent(t)}`;
const DISCLAIMER = 'ดราฟต์เป็นเพียงปัจจัยส่วนหนึ่งของผลแพ้ชนะ ไม่ใช่ทั้งหมด ผลจริงยังขึ้นอยู่กับปัจจัยและสภาพแวดล้อมอื่น ๆ อีกด้วย';

async function api(path, body) {
  const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail ? (typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)) : `HTTP ${r.status}`);
  return j;
}
let toastTimer = null;
// kind: 'error' (red, something to fix) · 'info' (accent colour, done / just letting you know)
function toast(msg, kind = 'error') {
  const t = $('toast'); t.textContent = msg; t.classList.remove('hidden');
  t.classList.toggle('info', kind === 'info');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.add('hidden'), 3500);
}

// ---------------------------------------------------------------- setup
async function init() {
  S.meta = await api('/api/meta');
  const m = S.meta;
  initHome();
  initSetup();
  initAset();
  initPlay();
  initAsk();
  loadSeries();
  loadReview();
  await openFromHash();
  window.addEventListener('hashchange', openFromHash);
}

// ---------------------------------------------------------------- home page + theme
function initHome() {
  const btn = $('themeBtn'), root = document.documentElement;
  const icon = () => { btn.textContent = root.dataset.theme === 'dark' ? '☀️' : '🌙'; };
  btn.onclick = () => { root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark'; localStorage.setItem('theme', root.dataset.theme); icon(); };
  icon();
  $('homeDisc').textContent = DISCLAIMER;
  api('/api/trending?n=8').then((t) => {
    $('trendRow').innerHTML = t.heroes.map((h) =>
      `<div class="trend-h"><img src="/api/hero-image/${encodeURIComponent(h)}" alt="${esc(h)}" loading="lazy"><span>${esc(h)}</span></div>`).join('');
  }).catch(() => { $('trendRow').closest('.trend').classList.add('hidden'); });
}

// routes:  #home (default) · #draft · #analyze · #history
async function openFromHash() {
  const raw = location.hash.slice(1);
  const p = new URLSearchParams(raw);
  // #draft = Feature 1 setup · #play = series in progress · #analyze = Feature 2 setup · #review = Feature 2 entry
  if (raw === 'play' && !S.series) { location.replace('#draft'); return; }
  if (p.get('hist')) { showTab('history'); renderHistory(p.get('hist')); return; }
  if (raw === 'review' && !S.review) { location.replace('#analyze'); return; }
  if (raw === 'play' && !S.f1) { location.replace('#draft'); return; }
  const page = { draft: 'setup', play: 'play', analyze: 'aset', review: 'play', history: 'history', ask: 'ask' }[raw] || 'home';
  const nav = raw === 'review' ? 'analyze' : ({ setup: 'draft', play: 'draft', aset: 'analyze' }[page] || page);
  if (page === 'play') {   // the board shows the F1 series on #play and the F2 review on #review
    const want = raw === 'review' ? S.review : S.f1;
    if (S.series !== want) { S.series = want; PL.resp = null; PL.edit = null; PL.seq++; PL.usedView = null; }
  }
  if (page === 'setup') renderSetup();
  if (page === 'aset') renderAset();
  showTab(page, nav);
  if (page === 'play') openPlay();
  if (page === 'history') renderHistory();
  if (page === 'ask') openAsk();
}

// ---------------------------------------------------------------- Feature 1 · step 1.1: series setup
const SETUP_KEY = 'f1_setup';
const SETUP_DEFAULT = { opponent: 'pro', team: null, p1: '', p2: '', bo: '1', timer: 'free', hints: 'on', side: 'blue' };
const MIN_TEAM_GAMES = 30;
let SETUP = null;

function loadSetup() {
  try { return { ...SETUP_DEFAULT, ...JSON.parse(localStorage.getItem(SETUP_KEY) || '{}') }; }
  catch { return { ...SETUP_DEFAULT }; }
}

// Thai pro league (RPL) teams that played in the latest patch and have enough pro-league games, most recently active first
// (semi-pro teams, foreign APL/AIC teams and teams not active this patch are left out)
function aiTeams() {
  return Object.entries(S.meta.team_info)
    .filter(([, i]) => i.thai_league && (i.pro_games || 0) >= MIN_TEAM_GAMES && (i.pro_games_latest_patch || 0) > 0)
    .sort((a, b) => b[1].pro_last_date.localeCompare(a[1].pro_last_date) || b[1].pro_games - a[1].pro_games);
}

function fmtDate(d) {   // '2026-12-06' -> '6 ธ.ค. 2026'
  if (!d) return '';
  const M = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.'];
  const [y, m, dd] = d.split('-');
  return `${+dd} ${M[+m - 1]} ${y}`;
}

function initSetup() {
  document.querySelectorAll('#tab-setup .seg').forEach((seg) => seg.addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    const key = seg.dataset.key;
    if (key === 'opponent' && b.dataset.v !== SETUP.opponent) SETUP.hints = b.dataset.v === 'friend' ? 'off' : 'on';
    SETUP[key] = b.dataset.v;
    renderSetup(false);
  }));
  $('teamPick').addEventListener('click', (e) => {
    const b = e.target.closest('[data-team]'); if (!b) return;
    SETUP.team = b.dataset.team; renderSetup(false);
  });
  $('p1Name').addEventListener('input', () => { SETUP.p1 = $('p1Name').value; });
  $('p2Name').addEventListener('input', () => { SETUP.p2 = $('p2Name').value; });
  $('resetSetup').onclick = (e) => { e.preventDefault(); SETUP = { ...SETUP_DEFAULT }; renderSetup(false); toast('คืนค่าเริ่มต้นแล้ว', 'info'); };
  $('startSeries').onclick = startSeries;
  $('teamPick').innerHTML = aiTeams().map(([t, i]) => `
    <button data-team="${esc(t)}" class="team-btn" title="${esc(t.toUpperCase())} · ROV Pro League ${i.pro_games} เกม · แข่งล่าสุด ${fmtDate(i.pro_last_date)}">
      ${i.has_image ? `<img src="/api/team-image/${encodeURIComponent(t)}" alt="" loading="lazy">` : `<span class="team-ph">${esc(t.slice(0, 3).toUpperCase())}</span>`}
      <span class="team-txt"><span class="team-code">${esc(t.toUpperCase())}</span>
      <span class="team-meta">ล่าสุด ${fmtDate(i.pro_last_date)}</span></span>
    </button>`).join('');
}

function renderSetup(reload = true) {
  if (reload || !SETUP) SETUP = loadSetup();
  const teams = aiTeams().map(([t]) => t);
  if (SETUP.team && !teams.includes(SETUP.team)) SETUP.team = null;
  document.querySelectorAll('#tab-setup .seg').forEach((seg) => {
    for (const b of seg.children) b.classList.toggle('on', b.dataset.v === SETUP[seg.dataset.key]);
  });
  const opp = SETUP.opponent;
  $('teamPick').classList.toggle('hidden', opp !== 'team');
  $('friendNames').classList.toggle('hidden', opp !== 'friend');
  renderSideLabels();
  for (const b of $('teamPick').children) b.classList.toggle('on', b.dataset.team === SETUP.team);
  $('p1Name').value = SETUP.p1; $('p2Name').value = SETUP.p2;
  $('oppNote').textContent = {
    pro: 'เลือกแบบที่ทีมโปรส่วนใหญ่เลือกในแพตช์นี้',
    team: `เลียนแบบสไตล์ของทีมไทยใน ROV Pro League ที่แข่งในแพตช์ล่าสุด`,
    friend: 'สองคนดราฟต์แข่งกันบนจอเดียว คนที่แชร์จอเป็นคนกดให้ทั้งสองฝั่ง',
  }[opp];
  $('boNote').textContent = SETUP.bo === '7' ? 'ฮีโร่ที่ใช้ไปแล้วเลือกซ้ำไม่ได้ เกมที่ 7 กลับมาเลือกได้ทุกตัว'
    : SETUP.bo === '1' ? 'เล่นเกมเดียวจบ' : 'ฮีโร่ที่ทีมใช้ไปแล้วในซีรีส์ เลือกซ้ำไม่ได้';
  $('timerNote').textContent = SETUP.timer === 'timed'
    ? 'แบน 40 วินาที เลือก 60 วินาทีต่อตา กดหยุดเวลาได้'
    : 'ไม่จับเวลา คิดได้นานเท่าที่ต้องการ';
  $('patchNote').textContent = `แพตช์ล่าสุด ${S.meta.default_patch}`;
}

// side buttons: vs AI "น้ำเงิน / แดง"; friend mode "ผู้เล่น 1 น้ำเงิน · ผู้เล่น 2 แดง" and the reverse
function renderSideLabels() {
  const [b, r] = [$('sideOpt').querySelector('[data-v=blue]'), $('sideOpt').querySelector('[data-v=red]')];
  const friend = SETUP.opponent === 'friend';
  $('sideOpt').querySelector('.seg').classList.toggle('seg-col', friend);   // long labels: stack the two choices
  b.innerHTML = '<i class="dot"></i>' + (friend ? 'ผู้เล่น 1 น้ำเงิน · ผู้เล่น 2 แดง' : 'น้ำเงิน');
  r.innerHTML = '<i class="dot"></i>' + (friend ? 'ผู้เล่น 1 แดง · ผู้เล่น 2 น้ำเงิน' : 'แดง');
}

function startSeries() {
  if (SETUP.opponent === 'team' && !SETUP.team) { toast('เลือกทีมที่จะให้ AI เลียนแบบก่อน'); return; }
  SETUP.p1 = SETUP.p1.trim(); SETUP.p2 = SETUP.p2.trim();
  localStorage.setItem(SETUP_KEY, JSON.stringify(SETUP));
  const friend = SETUP.opponent === 'friend';
  S.series = {
    opponent: SETUP.opponent,
    team: SETUP.opponent === 'team' ? SETUP.team : null,
    names: friend ? [SETUP.p1 || 'ผู้เล่น 1', SETUP.p2 || 'ผู้เล่น 2'] : null,
    bo: +SETUP.bo,
    timer: SETUP.timer,
    hints: SETUP.hints === 'on',
    side: SETUP.side,   // vs AI: the user's side · friend mode: player 1's side
    patch: S.meta.default_patch,
    games: [],
    used: { me: {}, opp: {} },   // hero -> game no. 'me' = the user (friend mode: player 1)
    cur: newGame(1, SETUP.side),
    started_at: new Date().toISOString(),
  };
  S.f1 = S.series;
  saveSeries(); PL.resp = null;
  location.hash = '#play';
}

// ---------------------------------------------------------------- Feature 2 · step 2.1: analyse a real draft · setup
// The match date picks the patch (the newest patch that started on or before that day), so the AI judges by that patch's meta.
const ASET_KEY = 'f2_setup', REVIEW_KEY = 'f2_series';
const ASET_DEFAULT = { date: '', bo: '1', a: '', b: '' };
let ASET = null;
const todayStr = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
// team names are not remembered: every analysis starts with empty names
function loadAset() { try { return { ...ASET_DEFAULT, ...JSON.parse(localStorage.getItem(ASET_KEY) || '{}'), a: '', b: '' }; } catch (e) { return { ...ASET_DEFAULT }; } }
function patchOfDate(d) {   // -> patch id; a day before our first patch uses the first patch (with a warning in dateCheck)
  const ps = S.meta.patches.slice().sort();
  let out = ps[0]; for (const p of ps) if (p <= d) out = p;
  return out;
}
// -> { ok, text, warn } for the note under the date box
function dateCheck(d) {
  const m = S.meta, first = m.patches.slice().sort()[0];
  if (!d) return { ok: true, text: `ไม่ใส่ก็ได้ จะวิเคราะห์ตามแพตช์ล่าสุด (เริ่ม ${fmtDate(m.default_patch)}) · ถ้าเป็นเกมเก่า ใส่วันที่เพื่อให้ตรงเมต้าช่วงนั้น` };
  if (d > todayStr()) return { ok: false, warn: true, text: 'วันที่แข่งต้องไม่เกินวันนี้' };
  const p = patchOfDate(d);
  if (d < first) return { ok: true, warn: true, text: `เก่ากว่าข้อมูลที่มี (เริ่ม ${fmtDate(first)}) จะใช้ข้อมูลแพตช์แรกสุดแทน ผลวิเคราะห์อาจไม่ตรงกับเมต้าในช่วงนั้น` };
  if (p !== m.default_patch) return { ok: true, warn: true, text: `อยู่ในแพตช์ ${fmtDate(p)} ซึ่งเก่ากว่าแพตช์ล่าสุด AI จะวิเคราะห์ตามเมต้าของแพตช์นั้น` };
  if (m.last_match_date && d > m.last_match_date) return { ok: true, text: `แพตช์ล่าสุด (เริ่ม ${fmtDate(p)}) · ข้อมูลแข่งล่าสุดถึง ${fmtDate(m.last_match_date)} ถ้ามีแพตช์ใหม่หลังจากนั้น ผลอาจไม่ตรงเมต้าล่าสุด` };
  return { ok: true, text: `แพตช์ล่าสุด (เริ่ม ${fmtDate(p)})` };
}
function initAset() {
  ASET = loadAset();
  $('aDate').max = todayStr();
  $('aDate').addEventListener('input', () => { ASET.date = $('aDate').value; renderAset(false); });
  document.querySelector('#tab-aset .seg').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    ASET.bo = b.dataset.v; renderAset(false);
  });
  $('aTeamA').addEventListener('input', () => { ASET.a = $('aTeamA').value; });
  $('aTeamB').addEventListener('input', () => { ASET.b = $('aTeamB').value; });
  $('aReset').onclick = (e) => { e.preventDefault(); ASET = { ...ASET_DEFAULT }; renderAset(false); toast('คืนค่าเริ่มต้นแล้ว', 'info'); };
  $('aStart').onclick = startReview;
}
function renderAset(reload = true) {
  if (reload || !ASET) ASET = loadAset();
  $('aDate').value = ASET.date;
  $('aTeamA').value = ASET.a; $('aTeamB').value = ASET.b;
  const c = dateCheck(ASET.date);
  $('aDateNote').textContent = c.text;
  $('aDateNote').classList.toggle('warn-note', !!c.warn && !c.ok);
  $('aDateNote').classList.toggle('caution-note', !!c.warn && c.ok);
  $('aDate').classList.toggle('bad', !!ASET.date && !c.ok);
  for (const b of document.querySelector('#tab-aset .seg').children) b.classList.toggle('on', b.dataset.v === ASET.bo);
  $('aBoNote').textContent = ASET.bo === '1' ? 'วิเคราะห์เกมเดียว'
    : `กรอกทีละเกม แล้วดูสรุปทั้งซีรีส์ตอนจบ · ฮีโร่ที่ทีมใช้ไปแล้วเลือกซ้ำไม่ได้${ASET.bo === '7' ? ' (เกมที่ 7 เลือกได้ทุกตัว)' : ''}`;
}
function startReview() {
  const c = dateCheck(ASET.date);
  if (!c.ok) { toast(c.text); $('aDate').focus(); return; }
  localStorage.setItem(ASET_KEY, JSON.stringify({ date: ASET.date, bo: ASET.bo }));
  // same shape as a Feature 1 series, so the draft board can be reused: first team = 'me' (blue in game 1), second = 'opp'
  const nA = ASET.a.trim() || 'ทีม A', nB = ASET.b.trim() || 'ทีม B';
  S.review = {
    opponent: 'review', team: null, names: [nA, nB === nA ? nB + ' (2)' : nB], bo: +ASET.bo, timer: 'free', hints: false, side: 'blue',
    date: ASET.date || null, patch: ASET.date ? patchOfDate(ASET.date) : S.meta.default_patch,
    games: [], used: { me: {}, opp: {} }, cur: newGame(1, 'blue'), started_at: new Date().toISOString(),
  };
  S.series = S.review; PL.resp = null; PL.edit = null;
  saveSeries();
  ASET.a = ''; ASET.b = '';   // the next analysis starts with empty names
  location.hash = '#review';
}
function loadReview() {
  try { const r = JSON.parse(sessionStorage.getItem(REVIEW_KEY) || 'null'); if (r && r.cur && r.opponent === 'review') S.review = r; } catch (e) { /* ignore */ }
}

// ---------------------------------------------------------------- Feature 1 · step 1.2: draft board (vs AI / friend)
// S.series.cur = the game being drafted. phase: 'side' (choose side) · 'draft' · 'lanes' (check lanes) · 'done'
// "me" = the user (friend mode: player 1), "opp" = the AI (friend mode: player 2). Sides change per game.
const PLAY_KEY = 'f1_series';
const PL = { resp: null, seq: 0, busy: false, lane: null, flash: null, flashTimer: null };
const otherSide = (sd) => (sd === 'blue' ? 'red' : 'blue');

function newGame(no, side) {
  return { no, side, phase: no === 1 ? 'draft' : 'side', bans: { blue: [], red: [] }, picks: { blue: [], red: [] }, hinted: false };
}
function saveSeries() {   // the board saves whichever series is on screen: F1 play or F2 review
  try { sessionStorage.setItem(S.series.opponent === 'review' ? REVIEW_KEY : PLAY_KEY, JSON.stringify(S.series)); } catch (e) { /* storage full or blocked */ }
}
function loadSeries() {
  try { const s = JSON.parse(sessionStorage.getItem(PLAY_KEY) || 'null'); if (s && s.cur && s.used) S.series = S.f1 = s; } catch (e) { /* ignore */ }
}

const isReview = () => S.series.opponent === 'review';   // Feature 2: both sides entered by the user, no AI
const isFriend = () => S.series.opponent === 'friend' || isReview();
const isAI = (sd) => !isFriend() && sd !== S.series.cur.side;
const ownerOf = (sd) => (sd === S.series.cur.side ? 'me' : 'opp');
function whoName(sd) {   // full label for a side in this game
  const s = S.series;
  if (s.names) return s.names[ownerOf(sd) === 'me' ? 0 : 1];
  return ownerOf(sd) === 'me' ? 'เรา' : (s.opponent === 'team' ? `AI ทีม ${s.team.toUpperCase()}` : 'AI');
}
function badgeName(owner) {   // short label for pool badges
  if (isReview()) return owner === 'me' ? 'A' : 'B';
  if (isFriend()) return owner === 'me' ? 'P1' : 'P2';
  return owner === 'me' ? 'เรา' : 'AI';
}
const freshGame = () => S.series.bo === 7 && S.series.cur.no === 7;   // last game of Bo7: everyone can pick everything again
function usedBy(owner) { return freshGame() ? {} : S.series.used[owner]; }
const usedOfSide = (sd) => usedBy(ownerOf(sd));

function playBody() {
  const s = S.series, g = s.cur;
  const team = (sd) => (s.opponent === 'team' && isAI(sd) ? s.team : null);
  return {
    patch: s.patch, blue_team: team('blue'), red_team: team('red'), game_no: g.no,
    used_blue: Object.keys(usedOfSide('blue')), used_red: Object.keys(usedOfSide('red')),
    bans: g.bans, picks: g.picks.blue.length + g.picks.red.length === 10 && g.phase !== 'draft' ? g.picks
      : { blue: g.picks.blue.map((p) => ({ hero: p.hero, role: null })), red: g.picks.red.map((p) => ({ hero: p.hero, role: null })) },
    top: 0, patch_weight: PATCH_WEIGHT, rules: true,
  };
}
// Game rule: one team cannot have both Flowborn heroes. -> the Flowborn this side may no longer pick, or null.
// skipSlot: the pick slot being replaced (review edit), so swapping one Flowborn for the other is allowed.
const FLOWBORN = ['Flowborn(Mage)', 'Flowborn(Carry)'];
function flowbornBlock(sd, skipSlot = -1) {
  const own = S.series.cur.picks[sd].filter((p, i) => i !== skipSlot).map((p) => p.hero);
  const have = FLOWBORN.find((h) => own.includes(h));
  return have ? FLOWBORN[1 - FLOWBORN.indexOf(have)] : null;
}
function takenNow() {
  const g = S.series.cur, out = new Set();
  for (const sd of ['blue', 'red']) { g.bans[sd].forEach((h) => h && out.add(h)); g.picks[sd].forEach((p) => out.add(p.hero)); }
  return out;
}
// heroes this side should not get: already taken in this game, plus series-used heroes that make no sense for the action
function skipFor(r) {
  const off = takenNow();
  const used = r.action === 'pick' ? usedOfSide(r.side) : usedOfSide(otherSide(r.side));   // banning a hero the opponent can no longer pick is wasted
  const fb = r.action === 'pick' ? flowbornBlock(r.side) : null;
  return (h) => off.has(h) || !!used[h] || h === fb;
}

function openPlay() {
  const g = S.series.cur;
  if (g.phase === 'draft' && !PL.resp) playStep(); else renderBoard();
}

async function playStep() {
  const g = S.series.cur, seq = ++PL.seq;
  PL.busy = true;
  let r;
  try { r = await api('/api/recommend', playBody()); }
  catch (e) { PL.busy = false; toast(e.message); return; }
  if (seq !== PL.seq) return;
  PL.busy = false; PL.resp = r;
  if (r.done) {
    if (g.phase === 'draft') {   // all 10 picks in: keep the lanes the model guessed, the user checks them next
      g.phase = 'lanes';
      for (const sd of ['blue', 'red']) g.picks[sd] = r.state.picks[sd].map((p) => ({ hero: p.hero, role: p.role }));
      saveSeries();
    }
    renderBoard(); return;
  }
  if (S.series.hints && !isAI(r.side)) { g.hinted = true; saveSeries(); }
  renderBoard();
  if (isAI(r.side)) setTimeout(() => aiMove(seq), 450);
}

// AI move: one of the model's top 3, chosen at random weighted by the model's confidence (softmax of the scores)
const PATCH_WEIGHT = 2;   // server leans the ranking towards this patch's pick/ban rates (tuned on the latest patch's games)
const AI_MARGIN = 0.6;   // max score gap from the best hero that can still be chosen
function aiMove(seq) {
  if (seq !== PL.seq) return;
  const r = PL.resp, skip = skipFor(r);
  // only heroes scored close to the best one: a clear favourite (e.g. the patch's must-ban) is always taken,
  // near-ties are still picked at random so drafts don't repeat
  const ok = r.recommendations.filter((x) => !skip(x.hero));
  if (!ok.length) { toast('AI หาฮีโร่ที่เลือกได้ไม่เจอ'); return; }
  const top = ok.slice(0, 3).filter((x) => x.score >= ok[0].score - AI_MARGIN);
  const mx = Math.max(...top.map((x) => x.score));
  const w = top.map((x) => Math.exp(x.score - mx));
  let t = Math.random() * w.reduce((a, b) => a + b, 0), k = 0;
  while (k < w.length - 1 && (t -= w[k]) > 0) k++;
  place(top[k].hero, true);
}

function place(hero, byAI = false) {
  const r = PL.resp, g = S.series.cur;
  if (r.action === 'ban') g.bans[r.side].push(hero); else g.picks[r.side].push({ hero, role: null });
  if (byAI) {
    PL.flash = r.slot; clearTimeout(PL.flashTimer);
    PL.flashTimer = setTimeout(() => { PL.flash = null; document.querySelectorAll('.flash').forEach((el) => el.classList.remove('flash')); }, 1100);
  }
  saveSeries(); playStep();
}

function humanPick(hero) {
  const r = PL.resp, g = S.series.cur;
  if (PL.edit) { editSlot(hero); return; }
  if (PL.busy || clockPaused() || !r || r.done || g.phase !== 'draft' || isAI(r.side)) return;
  // Global Ban: a team cannot PICK a hero it used earlier in the series, but it may still ban it (the other team can pick it)
  if (takenNow().has(hero) || (r.action === 'pick' && usedOfSide(r.side)[hero])) return;
  if (r.action === 'pick' && hero === flowbornBlock(r.side)) { toast('ทีมเดียวกันมี Flowborn ได้ตัวเดียว'); return; }
  $('plSearch').value = '';   // search done: the pool goes back to the lane tab the user had chosen
  g.redo = [];
  place(hero);
}

// Feature 2: click a filled slot, then a hero (or "ไม่แบน") to replace it. Esc or clicking the slot again cancels.
function editTarget() {   // -> {side, action, n} being edited, or null
  const e = PL.edit; if (!e) return null;
  return S.meta.slots.find((x) => x.slot === e) || null;
}
function startEdit(slot) {
  const g = S.series.cur;
  if (!isReview() || g.phase !== 'draft' || PL.busy) return;
  PL.edit = PL.edit === slot ? null : slot;
  renderBoard();
}
function editSlot(hero) {
  const t = editTarget(), g = S.series.cur;
  if (!t) return;
  const list = t.action === 'ban' ? g.bans[t.side] : g.picks[t.side];
  const cur = t.action === 'ban' ? list[t.n - 1] : list[t.n - 1].hero;
  if (hero === cur) { PL.edit = null; renderBoard(); return; }
  if (hero && takenNow().has(hero)) { toast(`${hero} ถูกแบนหรือเลือกไปแล้วในเกมนี้`); return; }
  if (hero && t.action === 'pick' && usedOfSide(t.side)[hero]) { toast(`${whoName(t.side)} ใช้ ${hero} ไปแล้วในเกม ${usedOfSide(t.side)[hero]} เลือกซ้ำไม่ได้`); return; }
  if (hero && t.action === 'pick' && hero === flowbornBlock(t.side, t.n - 1)) { toast(`${whoName(t.side)} มี ${FLOWBORN.find((f) => f !== hero)} แล้ว ทีมเดียวกันมี Flowborn ได้ตัวเดียว`); return; }
  if (!hero && t.action !== 'ban') return;
  if (t.action === 'ban') list[t.n - 1] = hero; else list[t.n - 1] = { hero, role: null };
  PL.edit = null; g.redo = []; $('plSearch').value = '';
  saveSeries(); playStep();
}

// ---- rendering
// back-to-back picks of one side (red 1+2, blue 2+3, blue 4+5): '' or 'ตัวที่ 1 จาก 2' / 'ตัวที่ 2 จาก 2'
function pairPart(r) {
  if (!r || r.done || r.action !== 'pick') return '';
  const same = (n) => S.meta.slots.some((x) => x.slot === n && x.side === r.side && x.action === 'pick');
  return same(r.slot + 1) ? 'ตัวที่ 1 จาก 2' : same(r.slot - 1) ? 'ตัวที่ 2 จาก 2' : '';
}
function slotLabel(s) { return `${ACT_TH[s.action]} ${s.n}`; }
function slotHero(g, s) {
  const list = s.action === 'ban' ? g.bans[s.side] : g.picks[s.side];
  const v = list[s.n - 1];
  return v === undefined ? undefined : (s.action === 'ban' ? v : v.hero);
}

function renderBoard() {
  const s = S.series, g = s.cur, r = PL.resp, m = S.meta;
  const sum = g.phase === 'summary';   // step 1.6: the series summary takes the whole page
  $('plSum').classList.toggle('hidden', !sum);
  document.querySelector('#tab-play .pl-head').classList.toggle('hidden', sum);
  document.querySelector('#tab-play .pl-board').classList.toggle('hidden', sum);
  if (sum) {
    if (isReview()) renderSummary(s, $('plSum'), { again: 'วิเคราะห์ซีรีส์ใหม่', back: ['#history', 'ไปหน้าประวัติ'] });
    else renderSummary();
    clockSync(); navDraw(); return;
  }
  const drafting = g.phase === 'draft' && r && !r.done;
  // header
  const score = { me: 0, opp: 0 };
  s.games.forEach((x) => { if (x.winner) score[x.winner]++; });
  const scoreTxt = isFriend() ? `${esc(s.names[0])} ${score.me} – ${score.opp} ${esc(s.names[1])}` : `เรา ${score.me} – ${score.opp} ${esc(whoName(otherSide(g.side)))}`;
  $('plInfo').innerHTML = `<b>เกม ${g.no}</b><span class="muted">/ Bo${s.bo}</span><span class="pl-score" title="${scoreTxt}">${scoreTxt}</span>
    ${freshGame() ? '<span class="pl-fresh">เกมสุดท้าย เลือกได้ทุกตัว</span>' : ''}`;
  let turn = '';
  if (drafting) {
    const mine = !isAI(r.side);
    turn = `<i class="dot ${r.side}"></i>${mine ? `ตาของ${isFriend() ? ' ' + esc(whoName(r.side)) : 'เรา'}` : `${esc(whoName(r.side))} กำลังคิด`}
      <span class="muted">· ${pairPart(r) ? `เลือก 2 ตัว ${pairPart(r)}` : `${ACT_TH[r.action]}ตัวที่ ${r.n}`}</span>`;
  } else if (g.phase === 'side') turn = `เลือกฝั่งสำหรับเกม ${g.no}`;
  else if (g.phase === 'lanes') turn = 'ตรวจเลนก่อนจบดราฟต์';
  else if (g.phase === 'done') turn = 'ดราฟต์เสร็จ';
  const et = editTarget();
  if (et) turn = `เปลี่ยน${ACT_TH[et.action]} ${et.n} ของ${esc(whoName(et.side))} <span class="muted">· เลือกฮีโร่ใหม่ หรือกด Esc เพื่อยกเลิก</span>`;
  $('plTurn').innerHTML = turn;
  const banNow = isReview() && g.phase === 'draft' && ((et && et.action === 'ban') || (!et && drafting && r.action === 'ban'));
  $('noBanBtn').classList.toggle('hidden', !banNow);
  $('hintBtn').classList.toggle('on', s.hints);
  $('hintWrap').classList.toggle('hidden', isReview());
  if (isReview()) $('plInfo').insertAdjacentHTML('beforeend', `<span class="pl-mode">บันทึกเกมจริง</span><span class="pl-patch" title="${s.date ? 'วันที่แข่ง ' + fmtDate(s.date) + ' · ' : ''}วิเคราะห์ตามเมต้าของแพตช์นี้">แพตช์ ${fmtDate(s.patch)}</span>`);
  // team columns
  // "used in the series" strip: jump to the latest game when a new game starts, otherwise keep where the user scrolled
  const newGameView = PL.usedView !== `${s.started_at}#${g.no}`;
  for (const sd of ['blue', 'red']) {
    const col = $(sd === 'blue' ? 'plBlue' : 'plRed');
    const old = col.querySelector('.pt-used'), top = old ? old.scrollTop : 0;
    col.innerHTML = teamColumn(sd);
    const u = col.querySelector('.pt-used');
    if (u) u.scrollTop = newGameView ? u.scrollHeight : top;
  }
  PL.usedView = `${s.started_at}#${g.no}`;
  document.querySelectorAll('#tab-play [data-edit]').forEach((el) => el.addEventListener('click', () => startEdit(+el.dataset.edit)));
  document.querySelectorAll('.lane-sel').forEach((el) => el.addEventListener('change', () => setLane(el.dataset.side, +el.dataset.idx, el.value)));
  // centre
  const picking = g.phase === 'draft';
  $('plPick').classList.toggle('hidden', !picking);
  $('plHints').classList.toggle('hidden', !picking || !s.hints);
  $('plPanel').classList.toggle('hidden', picking);
  if (picking) { renderHints(); renderPlayPool(); } else renderPanel();
  clockSync(); navDraw();
}

function teamColumn(sd) {
  const s = S.series, g = s.cur, r = PL.resp, m = S.meta;
  const drafting = g.phase === 'draft' && r && !r.done;
  const owner = ownerOf(sd);
  const logo = s.opponent === 'team' && isAI(sd) && m.team_info[s.team] && m.team_info[s.team].has_image ? `<img class="tlogo" src="${teamImg(s.team)}" alt="">` : '';
  let h = `<div class="pt-head ${sd}">${logo}<div><div class="pt-name">${esc(whoName(sd))}</div><div class="pt-side">ฝั่ง${SIDE_TH[sd]}</div></div></div>`;
  h += '<div class="pt-lbl">แบน</div><div class="pt-bans">';
  for (let i = 0; i < 4; i++) {
    const slot = m.slots.find((x) => x.side === sd && x.action === 'ban' && x.n === i + 1).slot;
    const v = g.bans[sd][i];
    const now = drafting && r.side === sd && r.action === 'ban' && r.n === i + 1;
    const ed = isReview() && g.phase === 'draft' && v !== undefined;
    h += `<div class="pt-ban ${now ? 'now' : ''} ${PL.flash === slot ? 'flash' : ''} ${ed ? 'editable' : ''} ${PL.edit === slot ? 'editing' : ''}" ${ed ? `data-edit="${slot}" title="คลิกเพื่อเปลี่ยน"` : ''}>${v ? `<img src="${heroImg(v)}" title="${esc(v)}" alt="">` : (v === null ? '<span class="pt-noban">ไม่แบน</span>' : '')}</div>`;
  }
  h += '</div><div class="pt-lbl">เลือก</div>';
  const editable = g.phase === 'lanes' && !isAI(sd);
  for (let i = 0; i < 5; i++) {
    const slot = m.slots.find((x) => x.side === sd && x.action === 'pick' && x.n === i + 1).slot;
    const p = g.picks[sd][i];
    const now = drafting && r.side === sd && r.action === 'pick' && r.n === i + 1;
    let lane = '';
    if (p && p.role) {
      lane = editable
        ? `<select class="lane-sel" data-side="${sd}" data-idx="${i}">${m.roles.map((ro) => `<option value="${esc(ro)}" ${ro === p.role ? 'selected' : ''}>${LANE_TH[ro]}</option>`).join('')}</select>`
        : `<span class="pt-lane">${LANE_TH[p.role]}</span>`;
    }
    const ed = isReview() && g.phase === 'draft' && p;
    h += `<div class="pt-pick ${now ? 'now' : ''} ${PL.flash === slot ? 'flash' : ''} ${ed ? 'editable' : ''} ${PL.edit === slot ? 'editing' : ''}" ${ed ? `data-edit="${slot}" title="คลิกเพื่อเปลี่ยน"` : ''}>
      ${p ? `<img src="${heroImg(p.hero)}" alt=""><div class="pt-pn">${esc(p.hero)}</div>${lane}` : `<span class="pt-empty">${now ? (isAI(sd) ? 'กำลังเลือก' : 'ถึงตาเลือก') : ''}</span>`}</div>`;
  }
  // heroes this player used in earlier games of the series
  // one row per earlier game (top = game 1), the 5 heroes in lane order ออฟ ป่า กลาง แครี่ โรม
  const who = owner === 'me' && !isFriend() ? 'คุณ' : whoName(sd);
  const li = (p) => { const k = m.roles.indexOf(p.role); return k < 0 ? 9 : k; };
  const rows = freshGame() ? [] : s.games.map((x) => {
    const side = owner === 'me' ? x.side : otherSide(x.side);   // where this player sat in that game
    return x.picks[side].slice().sort((a, b) => li(a) - li(b)).map((p) =>
      `<img src="${heroImg(p.hero)}" alt="${esc(p.hero)}" title="${esc(p.hero)} · ${esc(who)}ใช้ไปแล้วในเกม ${x.no}">`).join('');
  });
  h += `<div class="pt-lbl">ใช้แล้วในซีรีส์</div><div class="pt-used">${rows.length
    ? rows.map((r) => `<div class="pt-urow">${r}</div>`).join('')
    : `<span class="pt-none">${freshGame() ? 'เกมนี้เลือกได้ทุกตัว' : 'ยังไม่มี'}</span>`}</div>`;
  return h;
}

function renderHints() {
  const r = PL.resp, box = $('plHints');
  if (!r || r.done) { box.innerHTML = ''; return; }
  if (isAI(r.side)) { box.innerHTML = '<div class="hint-wait">คำแนะนำจะขึ้นเมื่อถึงตาของเรา</div>'; return; }
  const skip = skipFor(r);
  const top = r.recommendations.filter((x) => !skip(x.hero)).slice(0, 5);
  box.innerHTML = `<div class="hint-t">แนะนำให้${ACT_TH[r.action]}${pairPart(r) ? ` · ${pairPart(r)}` : ''} · เรียงจากเหมาะที่สุด</div><div class="hint-row">${top.map((x, i) =>
    `<button class="hint r${i + 1}" data-hero="${esc(x.hero)}"><i class="hint-no">${i + 1}</i><img src="${heroImg(x.hero)}" alt=""><b>${esc(x.hero)}</b></button>`).join('')}</div>`;
  box.querySelectorAll('.hint').forEach((el) => el.addEventListener('click', () => humanPick(el.dataset.hero)));
}

function renderPlayPool() {
  const m = S.meta, g = S.series.cur, et = editTarget();
  let r = PL.resp;
  if (!r) return;
  if (et) r = { ...r, done: false, side: et.side, action: et.action };   // editing a filled slot: that slot's side and action
  const off = takenNow();
  const myTurn = !r.done && !isAI(r.side);
  const actor = r.done ? g.side : (isFriend() || !isAI(r.side) ? r.side : g.side);   // whose point of view the pool shows
  const mine = usedOfSide(actor), theirs = usedOfSide(otherSide(actor));
  const hide = $('plHide').checked, q = $('plSearch').value.trim().toLowerCase();
  $('plLane').classList.toggle('paused', !!q);   // searching looks through every lane; the chosen tab comes back when the search is cleared
  $('plHideLbl').textContent = isFriend() ? 'ซ่อนตัวที่ฝั่งนี้ใช้แล้ว' : 'ซ่อนตัวที่เราใช้แล้ว';
  const mineB = badgeName(ownerOf(actor)), theirB = badgeName(ownerOf(otherSide(actor)));
  const fb = r.action === 'pick' && !r.done ? flowbornBlock(r.side, et && et.action === 'pick' ? et.n - 1 : -1) : null;
  $('plPool').innerHTML = m.heroes.filter((h) => (!q || h.toLowerCase().includes(q)) && (q || !PL.lane || (m.lanes[h] || [m.main_lane[h]]).includes(PL.lane)) && !(hide && mine[h])).map((h) => {
    const taken = off.has(h), usedMe = !!mine[h], usedThem = !!theirs[h];
    const dim = taken || (usedMe && r.action === 'pick') || h === fb;
    const tips = [h];
    if (h === fb) tips.push(`ทีมนี้มี ${FLOWBORN.find((f) => f !== h)} แล้ว ทีมเดียวกันมี Flowborn ได้ตัวเดียว`);
    if (usedMe) tips.push(`${isFriend() ? whoName(actor) : 'คุณ'}ใช้ไปแล้วในเกม ${mine[h]}${r.action === 'ban' ? ' (เลือกซ้ำไม่ได้ แต่แบนได้)' : ''}`);
    if (usedThem) tips.push(`${whoName(otherSide(actor))} ใช้ไปแล้วในเกม ${theirs[h]} ไม่ต้องแบน`);
    const badges = (usedMe ? `<em class="bd ${actor}"><b>${mineB}</b>ใช้แล้ว</em>` : '') + (usedThem ? `<em class="bd ${otherSide(actor)}"><b>${theirB}</b>ใช้แล้ว</em>` : '');
    return `<div class="pp ${dim ? 'off' : ''} ${taken ? 'taken' : ''} ${myTurn && !dim ? 'can' : ''}" data-hero="${esc(h)}" title="${esc(tips.join(' · '))}">
      <img src="${heroImg(h)}" loading="lazy" alt=""><div class="pp-n">${esc(h)}</div>${badges ? `<div class="pp-b">${badges}</div>` : ''}</div>`;
  }).join('');
  $('plPool').querySelectorAll('.pp.can').forEach((el) => el.addEventListener('click', () => humanPick(el.dataset.hero)));
}

function setLane(sd, idx, role) {
  if (clockPaused()) { renderBoard(); return; }
  const picks = S.series.cur.picks[sd];
  const old = picks[idx].role, other = picks.findIndex((p, i) => i !== idx && p.role === role);
  picks[idx].role = role;
  if (other >= 0) picks[other].role = old;   // swap lanes so each lane stays filled once
  saveSeries(); renderBoard();
}

function renderPanel() {
  const s = S.series, g = s.cur, box = $('plPanel');
  box.classList.remove('an-mode');
  if (g.phase === 'side') {
    const opts = isFriend()
      ? [['blue', `${s.names[0]} น้ำเงิน · ${s.names[1]} แดง`], ['red', `${s.names[0]} แดง · ${s.names[1]} น้ำเงิน`]]
      : [['blue', 'เราอยู่ฝั่งน้ำเงิน'], ['red', 'เราอยู่ฝั่งแดง']];
    const chooser = g.chooser ? (isFriend() ? s.names[g.chooser === 'me' ? 0 : 1] : 'เรา') : null;
    box.innerHTML = `<h2>เกม ${g.no} · เลือกฝั่ง</h2><p class="muted">${isReview() ? `ในเกมนี้ ${esc(s.names[0])} อยู่ฝั่งไหน · ` : ''}${chooser ? `${esc(chooser)}แพ้เกมที่แล้ว จึงได้เลือกฝั่ง · ` : ''}ฝั่งน้ำเงินได้แบนและเลือกก่อน</p>
      <div class="side-pick">${opts.map(([sd, t]) => `<button class="sp-btn ${sd}" data-side="${sd}"><i class="dot ${sd}"></i>${esc(t)}</button>`).join('')}</div>
      ${freshGame() ? '<p class="pl-fresh-note">เกมสุดท้ายของ Bo7 ฮีโร่ที่ใช้ไปแล้วกลับมาเลือกได้ทุกตัว</p>' : ''}`;
    box.querySelectorAll('.sp-btn').forEach((b) => b.addEventListener('click', () => {
      g.side = b.dataset.side; g.phase = 'draft'; PL.resp = null; saveSeries(); playStep();
    }));
    return;
  }
  if (g.phase === 'lanes') {
    box.innerHTML = `<h2>ตรวจเลน</h2><p class="muted">AI เดาเลนให้แล้ว แก้ได้ที่ช่องเลือกของ${isFriend() ? 'แต่ละฝั่ง' : 'ฝั่งเรา'} ถ้าเลือกเลนซ้ำ ตัวที่อยู่เลนนั้นจะสลับให้อัตโนมัติ</p>
      <button id="lanesOk" class="pl-primary">ยืนยันเลน</button>`;
    $('lanesOk').onclick = () => { if (!clockPaused()) finishGame(); };
    return;
  }
  if (isReview()) { reviewDonePanel(box); return; }
  // ---- step 1.5: end of game · draft evaluation + who won
  const gi = s.games[s.games.length - 1];
  const ev = gi && gi.eval;
  const meSide = g.side, oppSide = otherSide(g.side);
  const meName = isFriend() ? s.names[0] : 'เรา', oppName = isFriend() ? s.names[1] : whoName(oppSide);
  let evHtml = '<p class="muted">กำลังประเมินดราฟต์...</p>';
  if (ev) {
    const pm = ev[meSide] * 100, po = ev[oppSide] * 100;
    const nameOf = { [meSide]: meName, [oppSide]: oppName };   // blue always on the left, like the team columns
    const lead = Math.abs(pm - po) < 1 ? null : (pm > po ? 'me' : 'opp');
    const why = lead ? ev.factors.filter((x) => x.favours === (lead === 'me' ? meSide : oppSide)).map((x) => x.text) : [];
    evHtml = `<div class="ev-t">ประเมินดราฟต์</div>
      <div class="ev-n"><span class="blue">${esc(nameOf.blue)} ${(ev.blue * 100).toFixed(1)}%</span><span class="red">${(ev.red * 100).toFixed(1)}% ${esc(nameOf.red)}</span></div>
      <div class="ev-bar"><i class="blue" style="width:${ev.blue * 100}%"></i><i class="red" style="width:${ev.red * 100}%"></i></div>
      <div class="ev-s">${lead ? `ดราฟต์ของ${lead === 'me' && !isFriend() ? 'เรา' : ' ' + esc(lead === 'me' ? meName : oppName) + ' '}ดีกว่า${Math.abs(pm - po) < 6 ? 'เล็กน้อย' : ''}${why.length ? ': ' + esc(why.join(', ')) : ''}` : 'ดราฟต์สองฝั่งสูสีกัน'}</div>
      <div class="ev-d">${DISCLAIMER}</div>`;
  } else if (gi && gi.evalError) evHtml = '<p class="muted">ประเมินดราฟต์ไม่สำเร็จ</p>';
  const need = Math.floor(s.bo / 2) + 1;
  const sc = { me: 0, opp: 0 }; s.games.forEach((x) => { if (x.winner) sc[x.winner]++; });
  const over = sc.me >= need || sc.opp >= need;
  const winBtn = (who, label) => `<button class="win-btn ${gi && gi.winner === who ? 'on' : ''}" data-win="${who}">${esc(label)}</button>`;
  box.innerHTML = `<h2>ดราฟต์เสร็จ · เกม ${g.no}</h2>
    <div class="ev-card">${evHtml}</div>
    <div class="win-q">ใครชนะเกมนี้?</div>
    <div class="win-note">ใส่ผลจากเกมที่เล่นจริง ใช้นับสกอร์ซีรีส์ และทีมที่แพ้จะได้เลือกฝั่งในเกมถัดไป</div>
    <div class="win-row">${winBtn('me', isFriend() ? `${meName} ชนะ` : 'เราชนะ')}${winBtn('opp', `${oppName} ชนะ`)}</div>
    ${g.hinted ? '<p><span class="tag-hint">เกมนี้ใช้คำแนะนำ AI</span></p>' : ''}
    ${!gi || !gi.winner ? '' : over ? '<button id="seriesEndBtn" class="pl-primary">ดูสรุปซีรีส์</button>' : `<button id="nextGameBtn" class="pl-primary">ไปเกม ${g.no + 1}</button>`}`;
  box.querySelectorAll('.win-btn').forEach((b) => b.addEventListener('click', () => { gi.winner = b.dataset.win; saveSeries(); renderBoard(); }));
  if ($('nextGameBtn')) $('nextGameBtn').onclick = () => nextGamePlay(gi.winner === 'me' ? 'opp' : 'me');
  if ($('seriesEndBtn')) $('seriesEndBtn').onclick = () => { g.phase = 'summary'; saveSeries(); histAdd(s); renderBoard(); };
}

// ---------------------------------------------------------------- step 1.6: series summary
// friend-mode names / "เรา" + the AI's label, for any series object (in play or saved in the history)
function seriesNames(s) {
  if (s.names) return [s.names[0], s.names[1]];
  return ['เรา', s.opponent === 'team' && s.team ? `AI ทีม ${s.team.toUpperCase()}` : 'AI'];
}
// box: where to draw · opts.again: button text for "play again with these settings" · opts.back: [href, text]
function renderSummary(s = S.series, box = $('plSum'), opts = { again: 'เล่นซีรีส์ใหม่ (ตั้งค่าเดิม)', back: ['#draft', 'กลับไปหน้าตั้งค่า'] }) {
  const m = S.meta, friend = !!s.names;
  const isFriend = () => friend;   // shadows the play-board helper: this series may not be the one in play
  const [meName, oppName] = seriesNames(s);
  const sc = { me: 0, opp: 0 }; s.games.forEach((x) => { if (x.winner) sc[x.winner]++; });
  const champ = sc.me > sc.opp ? (isFriend() ? `${meName} ชนะซีรีส์` : 'เราชนะซีรีส์') : `${oppName} ชนะซีรีส์`;
  const order = (p) => m.roles.indexOf(p.role);
  const team = (x, sd) => {
    const picks = x.picks[sd].slice().sort((a, b) => order(a) - order(b))
      .map((p) => `<img src="${heroImg(p.hero)}" title="${esc(p.hero)}${p.role ? ' · ' + LANE_TH[p.role] : ''}" alt="">`).join('');
    const bans = x.bans[sd].map((h) => (h ? `<img src="${heroImg(h)}" title="แบน ${esc(h)}" alt="">` : '<span class="sm-noban" title="ไม่แบน"></span>')).join('');
    const nm = sd === x.side ? meName : oppName;   // name label, shown only on phones where the column headers are hidden
    return `<div class="sm-team"><span class="sm-tn"><i class="dot ${sd}"></i>${esc(nm)}</span><div class="sm-picks">${picks}</div><div class="sm-bans">${bans}</div></div>`;
  };
  // games where one draft was rated clearly better (gap >= 1%), and how many of those it won
  let rated = 0, held = 0;
  const rows = s.games.map((x) => {
    const meSd = x.side, oppSd = otherSide(x.side), ev = x.eval;
    let evTxt = '<span class="muted">ไม่มีผลประเมิน</span>', why = '';
    if (ev) {
      const pm = ev[meSd] * 100, po = ev[oppSd] * 100;
      evTxt = `<span class="${meSd}">${pm.toFixed(1)}%</span> – <span class="${oppSd}">${po.toFixed(1)}%</span>`;
      if (Math.abs(pm - po) >= 1 && x.winner) { rated++; if ((pm > po) === (x.winner === 'me')) held++; }
      const fav = (sd) => (ev.factors || []).filter((f) => f.favours === sd).map((f) => `<li>${esc(f.text)}</li>`).join('');
      const fm = fav(meSd), fo = fav(oppSd);
      why = fm || fo ? `<div class="sm-why"><div><b>จุดเด่นดราฟต์${isFriend() ? ' ' + esc(meName) : 'ของเรา'}</b><ul>${fm || '<li class="muted">-</li>'}</ul></div>
        <div><b>จุดเด่นดราฟต์ ${esc(oppName)}</b><ul>${fo || '<li class="muted">-</li>'}</ul></div></div>` : '';
    }
    if (s.opponent === 'review' && x.analysis && x.analysis.sides) {   // Feature 2: the full findings of both teams + the slot table on demand
      const hd = (nm, sd) => `<div class="sm-anh"><i class="dot ${sd}"></i>${esc(nm)}</div>`;   // team heading: phones only (desktop has the columns)
      why = `<div class="sm-why sm-an"><div>${hd(meName, meSd)}${sideFindingsHtml(x.analysis.sides[meSd])}</div><div>${hd(oppName, oppSd)}${sideFindingsHtml(x.analysis.sides[oppSd])}</div></div>
        <details class="an-slots sm-slots" data-g="${x.no}"><summary>ดูทีละช่อง</summary><div class="sm-slot-box"></div></details>`;
    }
    const win = x.winner ? `<span class="sm-win ${x.winner === 'me' ? meSd : oppSd}">${esc(x.winner === 'me' ? meName : oppName)} ชนะ</span>` : '<span class="muted">-</span>';
    const head = `<span class="sm-no">เกม ${x.no}</span>
      <span class="sm-side"><i class="dot ${meSd}"></i>${SIDE_TH[meSd]}</span>
      ${team(x, meSd)}${team(x, oppSd)}
      <span class="sm-ev">${evTxt}</span>
      <span class="sm-res">${win}${x.used_hints ? '<span class="tag-hint">ใช้คำแนะนำ AI</span>' : ''}</span>`;
    return why ? `<details class="sm-row"><summary>${head}</summary>${why}</details>` : `<div class="sm-row"><div class="sm-line">${head}</div></div>`;
  }).join('');
  const hinted = s.games.filter((x) => x.used_hints).length;
  box.innerHTML = `<div class="sm-top">
      <div class="sm-score"><span>${esc(meName)}</span><b>${sc.me} – ${sc.opp}</b><span>${esc(oppName)}</span></div>
      <div class="sm-champ">${esc(champ)} <span class="muted">· Bo${s.bo}</span></div>
      <div class="sm-stats">ดราฟต์ที่ประเมินว่าดีกว่าชนะจริง ${held} จาก ${rated} เกม${s.opponent === 'review' ? '' : ` · ใช้คำแนะนำ AI ${hinted} จาก ${s.games.length} เกม`}</div>
    </div>
    ${s.opponent === 'review' && s.games.length > 1 ? seriesOverviewHtml(s) : ''}
    <div class="sm-list">
      <div class="sm-cols"><span>เกม</span><span>ฝั่ง${isFriend() ? ' ' + esc(meName) : 'เรา'}</span><span>${esc(meName)}</span><span>${esc(oppName)}</span><span>ประเมินดราฟต์</span><span>ผล</span></div>
      ${rows}
    </div>
    <p class="sm-note">กดที่แถวเพื่อดู${s.opponent === 'review' ? 'ผลวิเคราะห์ของแต่ละเกม' : 'จุดเด่นของดราฟต์แต่ละฝั่ง'} · ${DISCLAIMER}</p>
    <div class="sm-btns"><button class="pl-primary sum-again">${esc(opts.again)}</button><a class="sm-back" href="${opts.back[0]}">${esc(opts.back[1])}</a></div>`;
  box.querySelectorAll('.sm-slots').forEach((d) => d.addEventListener('toggle', () => {
    const gi = s.games.find((g) => g.no === +d.dataset.g);
    if (d.open && gi && !d.dataset.loaded) { d.dataset.loaded = '1'; loadSlotTable(s, gi, d.querySelector('.sm-slot-box')); }
  }));
  if (s.opponent === 'review') { box.querySelector('.sum-again').onclick = () => { location.hash = '#analyze'; }; return; }
  box.querySelector('.sum-again').onclick = () => {   // same settings as the series that just ended (works after a page reload too)
    SETUP = { ...(SETUP || loadSetup()), opponent: s.opponent, team: s.team, p1: s.names ? s.names[0] : '', p2: s.names ? s.names[1] : '',
      bo: String(s.bo), timer: s.timer, hints: s.hints ? 'on' : 'off', side: s.side };
    startSeries(); PL.resp = null;
    if (location.hash === '#play') openPlay();   // otherwise the hash change opens it
  };
}

// ---------------------------------------------------------------- Feature 3: history (finished series, kept in this browser)
const HIST_KEY = 'f1_history', HIST_MAX = 50;
const HIST = { tab: 'play', filter: 'all', armed: null, armTimer: null };   // tab: 'play' = ดราฟต์แข่ง · 'review' = วิเคราะห์ดราฟต์
function histLoad() { try { return JSON.parse(localStorage.getItem(HIST_KEY) || '[]'); } catch (e) { return []; } }
function histStore(list) {
  try { localStorage.setItem(HIST_KEY, JSON.stringify(list)); return true; }
  catch (e) { toast('บันทึกประวัติไม่สำเร็จ พื้นที่ในเบราว์เซอร์อาจเต็ม'); return false; }
}
function histAdd(s) {   // newest first; the same series (same start time) is replaced, not added twice
  const { cur, ...keep } = s;
  // the per-slot tables are left out (they are fetched again when opened), the findings are kept
  const games = s.games.map(({ anBusy, anError, analysis, ...g }) => (analysis && analysis.sides ? { ...g, analysis: { sides: analysis.sides } } : g));
  const entry = { ...keep, games, id: s.started_at, ended_at: new Date().toISOString() };
  const list = [entry, ...histLoad().filter((x) => x.id !== entry.id)].slice(0, HIST_MAX);
  histStore(list);
}
const histScore = (x) => { const sc = { me: 0, opp: 0 }; x.games.forEach((g) => { if (g.winner) sc[g.winner]++; }); return sc; };
function histDate(iso) {
  const d = new Date(iso);
  return d.toLocaleDateString('th-TH-u-ca-gregory', { day: 'numeric', month: 'short', year: 'numeric' }) + ' · ' +
    d.toLocaleTimeString('th-TH', { hour: '2-digit', minute: '2-digit' });
}
function renderHistory(id) {
  const box = $('histBox'), list = histLoad();
  if (id) {
    const x = list.find((e) => e.id === id);
    if (!x) { box.innerHTML = '<div class="hs-empty"><p>ไม่พบซีรีส์นี้ในประวัติ อาจถูกลบไปแล้ว</p><a class="pl-primary" href="#history">กลับไปประวัติ</a></div>'; return; }
    const rv = x.opponent === 'review';
    HIST.tab = rv ? 'review' : 'play';   // "back to history" opens the tab this series is in
    box.innerHTML = `<div class="hs-when">${rv ? `${x.date ? 'แข่ง ' + fmtDate(x.date) + ' · ' : ''}แพตช์ ${fmtDate(x.patch)} · บันทึก ${histDate(x.ended_at)}` : histDate(x.ended_at)}</div><div class="pl-sum hs-sum"></div>`;
    renderSummary(x, box.querySelector('.hs-sum'), { again: rv ? 'วิเคราะห์ซีรีส์ใหม่' : 'เล่นซีรีส์ใหม่ด้วยตั้งค่านี้', back: ['#history', 'กลับไปประวัติ'] });
    return;
  }
  // two separate tabs: drafts played on the site and real games entered for analysis are never mixed
  const rv = HIST.tab === 'review';
  const tabs = `<div class="hs-tabs">${[['play', 'ดราฟต์แข่ง'], ['review', 'วิเคราะห์ดราฟต์']].map(([k, t]) =>
    `<button data-t="${k}" class="${HIST.tab === k ? 'on' : ''}">${t}</button>`).join('')}</div>`;
  const head = `<h1>ประวัติ</h1><p class="hs-lead">ซีรีส์ที่จบแล้ว เก็บไว้ในเบราว์เซอร์นี้เท่านั้น (สูงสุด ${HIST_MAX} ซีรีส์)</p>${tabs}`;
  const mine = list.filter((x) => (x.opponent === 'review') === rv);
  const wire = () => box.querySelectorAll('.hs-tabs button').forEach((bt) => bt.addEventListener('click', () => { HIST.tab = bt.dataset.t; HIST.armed = null; renderHistory(); }));
  if (!mine.length) {
    box.innerHTML = `${head}<div class="hs-empty"><p>${rv ? 'ยังไม่มีซีรีส์ที่วิเคราะห์จบ' : 'ยังไม่มีซีรีส์ที่เล่นจบ'}</p><a class="pl-primary" href="${rv ? '#analyze' : '#draft'}">${rv ? 'วิเคราะห์ดราฟต์' : 'เริ่มดราฟต์'}</a></div>`;
    wire(); return;
  }
  const kinds = [['all', 'ทั้งหมด'], ['ai', 'vs AI'], ['friend', 'เล่นกับเพื่อน']];
  const shown = rv ? mine : mine.filter((x) => HIST.filter === 'all' || (HIST.filter === 'friend') === !!x.names);
  const rows = shown.map((x) => {
    const sc = histScore(x), [a, b] = seriesNames(x), meWon = sc.me > sc.opp;
    return `<div class="hs-row" data-id="${esc(x.id)}">
      <span class="hs-date">${rv ? (x.date ? 'แข่ง ' + fmtDate(x.date) : histDate(x.ended_at)) : histDate(x.ended_at)}</span>
      <span class="hs-vs">${esc(a)} <span class="muted">vs</span> ${esc(b)}</span>
      <span class="hs-score"><span class="muted">Bo${x.bo}</span> <b>${sc.me} – ${sc.opp}</b> <span class="hs-res ${meWon ? 'win' : ''}">${esc(meWon ? (x.names ? `${a} ชนะ` : 'เราชนะ') : `${b} ชนะ`)}</span></span>
      <span>${rv ? `<span class="hs-patch">แพตช์ ${fmtDate(x.patch)}</span>` : x.games.some((g) => g.used_hints) ? '<span class="tag-hint">ใช้คำแนะนำ AI</span>' : ''}</span>
      <button class="hs-del ${HIST.armed === x.id ? 'armed' : ''}" data-id="${esc(x.id)}">${HIST.armed === x.id ? 'ยืนยันลบ' : 'ลบ'}</button>
    </div>`;
  }).join('');
  box.innerHTML = `${head}
    ${rv ? '' : `<div class="seg hs-filter">${kinds.map(([k, t]) => `<button data-k="${k}" class="${HIST.filter === k ? 'on' : ''}">${t}</button>`).join('')}</div>`}
    <div class="hs-list">${rows || '<p class="muted hs-none">ไม่มีซีรีส์ในหมวดนี้</p>'}</div>`;
  wire();
  box.querySelectorAll('.hs-filter button').forEach((bt) => bt.addEventListener('click', () => { HIST.filter = bt.dataset.k; renderHistory(); }));
  box.querySelectorAll('.hs-row').forEach((r) => r.addEventListener('click', () => { location.hash = '#hist=' + encodeURIComponent(r.dataset.id); }));
  box.querySelectorAll('.hs-del').forEach((bt) => bt.addEventListener('click', (e) => {
    e.stopPropagation();
    clearTimeout(HIST.armTimer);
    if (HIST.armed === bt.dataset.id) {   // second click within 3 s deletes
      HIST.armed = null; histStore(histLoad().filter((x) => x.id !== bt.dataset.id)); toast('ลบแล้ว', 'info');
    } else {
      HIST.armed = bt.dataset.id; HIST.armTimer = setTimeout(() => { HIST.armed = null; renderHistory(); }, 3000);
    }
    renderHistory();
  }));
}

// Feature 2 · end of an entered game: who won (the analysis itself comes in step 2.3)
function reviewDonePanel(box) {
  const s = S.series, g = s.cur, gi = s.games[s.games.length - 1];
  const need = Math.floor(s.bo / 2) + 1;
  const sc = { me: 0, opp: 0 }; s.games.forEach((x) => { if (x.winner) sc[x.winner]++; });
  const over = sc.me >= need || sc.opp >= need;
  const name = (who) => s.names[who === 'me' ? 0 : 1];
  const side = (who) => (who === 'me' ? g.side : otherSide(g.side));
  const winBtn = (who) => `<button class="win-btn ${gi && gi.winner === who ? 'on' : ''}" data-win="${who}"><i class="dot ${side(who)}"></i>${esc(name(who))} ชนะ</button>`;
  // who won: a highlighted box right under the title until it is answered (the next game needs it)
  const noWin = !gi || !gi.winner;
  const head = `<div class="an-top"><h2>ผลวิเคราะห์ดราฟต์ · เกม ${g.no}</h2></div>
    <div class="an-winbox ${noWin ? 'need' : ''}">
      <div class="an-winq">${noWin ? '<b>เลือกทีมที่ชนะก่อน แล้วไปเกมถัดไปได้</b><span>ทีมไหนชนะเกมนี้?</span>' : '<span>ผลจริงของเกมนี้ (กดเปลี่ยนได้)</span>'}</div>
      <div class="an-win">${winBtn('blue' === g.side ? 'me' : 'opp')}${winBtn('blue' === g.side ? 'opp' : 'me')}</div>
      NEXT_SLOT
    </div>`;
  const next = noWin ? '' : over ? '<button id="seriesEndBtn" class="pl-primary">ดูสรุปซีรีส์</button>'
    : `<button id="nextGameBtn" class="pl-primary">กรอกเกม ${g.no + 1}</button>`;
  analysisPanel(box, s, gi, head.replace('NEXT_SLOT', next ? `<div class="an-next">${next}</div>` : ''), '');
  box.querySelectorAll('.win-btn').forEach((b) => b.addEventListener('click', () => { gi.winner = b.dataset.win; saveSeries(); renderBoard(); }));
  if ($('nextGameBtn')) $('nextGameBtn').onclick = () => nextGamePlay(null);
  if ($('seriesEndBtn')) $('seriesEndBtn').onclick = () => { g.phase = 'summary'; saveSeries(); histAdd(s); renderBoard(); };
}

// ---------------------------------------------------------------- step 2.3: detailed draft analysis (Feature 2, and Feature 1 on request)
// heroes the team on side sd had already used before game gi (Global Ban), as the server needs them for the ranks
function usedBefore(s, gi, sd) {
  if (s.bo === 7 && gi.no === 7) return [];
  const owner = sd === gi.side ? 'me' : 'opp';
  return Object.entries(s.used[owner] || {}).filter(([, n]) => n < gi.no).map(([h]) => h);
}
const sideName = (s, gi, sd) => seriesNames(s)[sd === gi.side ? 0 : 1];
async function loadAnalysis(s, gi) {
  if (gi.analysis || gi.anBusy) return;
  gi.anBusy = true; gi.anError = false;
  try {
    const a = await api('/api/analyze', {
      patch: s.patch, game_no: gi.no, used_blue: usedBefore(s, gi, 'blue'), used_red: usedBefore(s, gi, 'red'),
      bans: gi.bans, picks: gi.picks, patch_weight: PATCH_WEIGHT, rules: true,
    });
    // keep only what the page shows (the series is stored in the browser)
    gi.analysis = {
      sides: a.sides,
      slots: a.slots.map((x) => ({ slot: x.slot, side: x.side, action: x.action, n: x.n, hero: x.hero, rank: x.rank, of: x.of,
        alts: (x.alternatives || []).map((y) => ({ hero: y.hero, why: y.reasons[0] || '' })) })),
    };
    if (!gi.eval && a.evaluation) gi.eval = { blue: a.evaluation.blue, red: a.evaluation.red, factors: a.evaluation.factors || [] };
  } catch (e) { gi.anError = true; }
  gi.anBusy = false;
  saveSeries();
  if (S.series === s) renderBoard();
}
function evalBlock(s, gi) {
  const ev = gi.eval;
  if (!ev) return '';
  const nb = sideName(s, gi, 'blue'), nr = sideName(s, gi, 'red');
  const gap = Math.abs(ev.blue - ev.red) * 100, lead = gap < 1 ? null : (ev.blue > ev.red ? 'blue' : 'red');
  const winSide = gi.winner ? (gi.winner === 'me' ? gi.side : otherSide(gi.side)) : null;
  return `<div class="ev-t">ประเมินดราฟต์</div>
    <div class="ev-n"><span class="blue">${esc(nb)} ${(ev.blue * 100).toFixed(1)}%</span><span class="red">${(ev.red * 100).toFixed(1)}% ${esc(nr)}</span></div>
    <div class="ev-bar"><i class="blue" style="width:${ev.blue * 100}%"></i><i class="red" style="width:${ev.red * 100}%"></i></div>
    <div class="ev-s">${lead ? `ดราฟต์ของ ${esc(lead === 'blue' ? nb : nr)} ดีกว่า${gap < 6 ? 'เล็กน้อย' : ''}` : 'ดราฟต์สองฝั่งสูสีกัน'}${winSide ? ` · ผลจริง: <b class="${winSide}">${esc(winSide === 'blue' ? nb : nr)} ชนะ</b>` : ''}</div>`;
}
function analysisHtml(s, gi) {
  const a = gi.analysis;
  if (!a) return gi.anError ? '<p class="muted">วิเคราะห์ไม่สำเร็จ <button class="clock-btn" id="anRetry">ลองอีกครั้ง</button></p>' : '<p class="muted">กำลังวิเคราะห์ดราฟต์...</p>';
  const list = (xs, cls) => (xs.length ? `<ul class="an-list ${cls}">${xs.map((t) => `<li>${esc(t)}</li>`).join('')}</ul>` : '<p class="an-none">ไม่มี</p>');
  const col = (sd) => {
    const x = a.sides[sd], pm = x.pro_match;
    return `<div class="an-col">
      <div class="an-head ${sd}"><i class="dot ${sd}"></i>${esc(sideName(s, gi, sd))} <span class="muted">· ฝั่ง${SIDE_TH[sd]}</span></div>
      <div class="an-sec good">จุดดี</div>${list(x.good, 'good')}
      <div class="an-sec warn">จุดเสี่ยง</div>${list(x.warn, 'warn')}
      <div class="an-sec fix">ข้อเสนอแก้</div>${list(x.fixes, 'fix')}
      <div class="an-match">เลือกและแบนตรงกับ 5 อันดับแรกที่ AI แนะนำ ${pm.top5} จาก ${pm.slots} ช่อง</div>
    </div>`;
  };
  return `<div class="an-cols">${col('blue')}${col('red')}</div>
    <details class="an-slots"><summary>ดูทีละช่อง: ตัวที่เลือกจริงอยู่อันดับเท่าไหร่ และ AI แนะนำตัวไหนแทน</summary>${slotsTableHtml(a.slots)}</details>`;
}
function slotsTableHtml(slots) {
  const rows = slots.filter((x) => x.hero || x.action === 'ban').map((x) => {
    const rk = x.rank ? `<span class="an-rk ${x.rank <= 5 ? 'ok' : x.rank <= 10 ? 'mid' : 'far'}">${x.rank}</span>` : '<span class="muted">-</span>';
    const alts = x.alts.slice(0, 3).map((y) => `<span class="an-alt" title="${esc(y.hero)}${y.why ? ' · ' + esc(y.why) : ''}"><img src="${heroImg(y.hero)}" alt="">${esc(y.hero)}</span>`).join('');
    return `<tr><td class="muted">${x.slot}</td><td><i class="dot ${x.side}"></i>${ACT_TH[x.action]} ${x.n}</td>
      <td>${x.hero ? `<span class="an-alt"><img src="${heroImg(x.hero)}" alt="">${esc(x.hero)}</span>` : '<span class="muted">ไม่แบน</span>'}</td>
      <td>${x.hero ? rk : ''}</td><td class="an-alts">${x.hero ? alts : ''}</td></tr>`;
  }).join('');
  return `<table><tr><th>ช่อง</th><th></th><th>ตัวที่เลือก</th><th>อันดับ</th><th>AI แนะนำแทน</th></tr>${rows}</table>
      <p class="an-note">อันดับ 1–5 = ตรงกับที่ AI แนะนำ · 6–10 = พอใช้ · เกิน 10 = ต่างจากที่ AI แนะนำ ไม่ได้แปลว่าเล่นไม่ได้ · เอาเมาส์ชี้ตัวที่แนะนำเพื่อดูเหตุผล</p>`;
}
// short lists of one side's findings (summary rows)
function sideFindingsHtml(x) {
  const li = (xs) => (xs.length ? `<ul>${xs.map((t) => `<li>${esc(t)}</li>`).join('')}</ul>` : '<p class="an-none">ไม่มี</p>');
  return `<div class="an-sec good">จุดดี</div>${li(x.good)}<div class="an-sec warn">จุดเสี่ยง</div>${li(x.warn)}<div class="an-sec fix">ข้อเสนอแก้</div>${li(x.fixes)}`;
}
// the per-slot table of a saved game is not stored (space): fetch it again when opened
async function loadSlotTable(s, gi, el) {
  if (gi.analysis && gi.analysis.slots) { el.innerHTML = slotsTableHtml(gi.analysis.slots); return; }
  el.innerHTML = '<p class="muted">กำลังโหลด...</p>';
  try {
    const a = await api('/api/analyze', {
      patch: s.patch, game_no: gi.no, used_blue: usedBefore(s, gi, 'blue'), used_red: usedBefore(s, gi, 'red'),
      bans: gi.bans, picks: gi.picks, patch_weight: PATCH_WEIGHT, rules: true,
    });
    const slots = a.slots.map((x) => ({ slot: x.slot, side: x.side, action: x.action, n: x.n, hero: x.hero, rank: x.rank, of: x.of,
      alts: (x.alternatives || []).map((y) => ({ hero: y.hero, why: y.reasons[0] || '' })) }));
    gi.analysis = { ...(gi.analysis || {}), slots };   // memory only; the history copy stays small
    el.innerHTML = slotsTableHtml(slots);
  } catch (e) { el.innerHTML = '<p class="muted">โหลดไม่สำเร็จ ลองเปิดใหม่อีกครั้ง</p>'; }
}
// Feature 2: what kept happening over the series, per team (from each game's analysis)
function seriesOverviewHtml(s) {
  const [nA, nB] = seriesNames(s);
  const team = (owner) => {
    let slots = 0, top5 = 0, better = 0, betterWon = 0, games = 0, offLane = 0, badFace = 0, badPair = 0;
    const missed = {};
    for (const gi of s.games) {
      const sd = owner === 'me' ? gi.side : otherSide(gi.side), x = gi.analysis && gi.analysis.sides && gi.analysis.sides[sd];
      if (gi.eval && gi.eval[sd] - gi.eval[otherSide(sd)] >= 0.01) { better++; if (gi.winner === owner) betterWon++; }
      if (!x) continue;
      games++; slots += x.pro_match.slots; top5 += x.pro_match.top5;
      for (const w of x.warn) {
        const m = w.match(/^ปล่อย (.+?) ให้ฝั่งตรงข้าม/); if (m) missed[m[1]] = (missed[m[1]] || 0) + 1;
        if (w.includes(' ลงเลน')) offLane++;
        if (w.includes('แพ้บ่อย')) badFace++;
        if (w.startsWith('คู่ ')) badPair++;
      }
    }
    const out = [`ดราฟต์ดีกว่าอีกฝั่ง ${better} จาก ${s.games.length} เกม${better ? ` (ชนะจริง ${betterWon} ใน ${better} เกมนั้น)` : ''}`];
    if (slots) out.push(`เลือกและแบนตรงกับ 5 อันดับแรกที่ AI แนะนำ ${Math.round((100 * top5) / slots)}% ของช่อง`);
    const ms = Object.entries(missed).sort((a, b) => b[1] - a[1]);
    if (ms.length) out.push(`ปล่อยตัวที่นิยมแบนให้อีกฝั่ง: ${ms.map(([h, n]) => `${h} (${n} เกม)`).join(', ')}`);
    if (offLane) out.push(`ลงเลนที่ไม่ถนัด ${offLane} ครั้ง`);
    if (badFace) out.push(`เจอคู่ที่แพ้ทางบ่อย ${badFace} ครั้ง`);
    if (badPair) out.push(`จับคู่ในทีมที่สถิติชนะน้อย ${badPair} ครั้ง`);
    return out;
  };
  const col = (owner, name) => `<div class="an-col"><div class="an-head">${esc(name)}</div><ul class="an-list">${team(owner).map((t) => `<li>${esc(t)}</li>`).join('')}</ul></div>`;
  return `<div class="sm-over"><div class="sm-over-t">ภาพรวมทั้งซีรีส์</div><div class="an-cols">${col('me', nA)}${col('opp', nB)}</div></div>`;
}
// the analysis view inside the centre panel. foot = buttons under it
function analysisPanel(box, s, gi, head, foot) {
  box.classList.add('an-mode');
  box.innerHTML = `${head}<div class="ev-card an-ev">${evalBlock(s, gi) || '<p class="muted">กำลังประเมินดราฟต์...</p>'}</div>
    ${analysisHtml(s, gi)}<div class="ev-d an-disc">${DISCLAIMER}</div>${foot}`;
  if ($('anRetry')) $('anRetry').onclick = () => loadAnalysis(s, gi);
  if (!gi.analysis && !gi.anBusy && !gi.anError) loadAnalysis(s, gi);
}

// the team that lost the last game chooses the side. The AI always takes blue (it picks first).
function nextGamePlay(chooser) {
  const s = S.series, g = s.cur;
  s.cur = newGame(g.no + 1, g.side);
  s.cur.chooser = chooser;
  PL.resp = null;
  if (!isFriend() && chooser === 'opp') {
    s.cur.side = 'red'; s.cur.phase = 'draft';
    toast(`${whoName('blue')} แพ้เกมที่แล้ว เลือกฝั่งน้ำเงิน เราอยู่ฝั่งแดง`, 'info');
    saveSeries(); playStep(); return;
  }
  saveSeries(); renderBoard();
}

async function finishGame() {
  const s = S.series, g = s.cur;
  for (const sd of ['blue', 'red']) for (const p of g.picks[sd]) { const u = s.used[ownerOf(sd)]; if (!(p.hero in u)) u[p.hero] = g.no; }
  const gi = { no: g.no, side: g.side, bans: g.bans, picks: g.picks, used_hints: g.hinted, winner: null, eval: null };
  s.games.push(gi);
  g.phase = 'done'; saveSeries(); renderBoard();
  try {
    const r = await api('/api/recommend', { ...playBody(), top: 1 });
    gi.eval = r.evaluation ? { blue: r.evaluation.blue, red: r.evaluation.red, factors: r.evaluation.factors || [] } : null;
    if (!gi.eval) gi.evalError = true;
  } catch (e) { gi.evalError = true; }
  saveSeries();
  if (S.series === s && s.cur === g) renderBoard();
}

// ---------------------------------------------------------------- step 1.4: back / forward (undo / redo) inside the current game
// back: remove the last move, and vs AI keep going until it is the user's turn again.
// forward: put back exactly what was removed (AI moves included) until it is the user's turn; any new move clears it.
// With the timer on, the turn you land on starts again from full time, paused.
function filledSlots(g) {
  return S.meta.slots.slice().sort((a, b) => a.slot - b.slot).filter((x) => slotHero(g, x) !== undefined);
}
function nextSlot(g) {
  return S.meta.slots.slice().sort((a, b) => a.slot - b.slot).find((x) => slotHero(g, x) === undefined) || null;
}
function canUndo() {
  const g = S.series && S.series.cur;
  if (!g || !['draft', 'lanes'].includes(g.phase) || PL.busy) return false;
  return filledSlots(g).some((x) => !isAI(x.side));   // something of ours to take back
}
function canRedo() {
  const g = S.series && S.series.cur;
  return !!(g && ['draft', 'lanes'].includes(g.phase) && !PL.busy && (g.redo || []).length);
}
function landOnOurTurn() {
  PL.pauseNext = true; CLOCK.key = null;   // restart the clock for the turn we land on, paused
  saveSeries(); playStep();
}
function undoPlay() {
  if (!canUndo()) return;
  PL.edit = null;
  const g = S.series.cur;
  if (g.phase === 'lanes') { g.phase = 'draft'; for (const sd of ['blue', 'red']) g.picks[sd].forEach((p) => { p.role = null; }); }
  g.redo = g.redo || [];
  do {
    const x = filledSlots(g).pop();
    const list = x.action === 'ban' ? g.bans[x.side] : g.picks[x.side];
    const v = list.pop();
    g.redo.push({ slot: x.slot, hero: x.action === 'ban' ? v : v.hero });
    const nx = nextSlot(g);
    if (!nx || !isAI(nx.side)) break;   // landed on our turn (friend mode: always one step)
  } while (filledSlots(g).length);
  $('plSearch').value = '';
  landOnOurTurn();
}
function redoPlay() {
  if (!canRedo()) return;
  PL.edit = null;
  const g = S.series.cur;
  do {
    const mv = g.redo.pop(), x = S.meta.slots.find((y) => y.slot === mv.slot);
    if (x.action === 'ban') g.bans[x.side].push(mv.hero); else g.picks[x.side].push({ hero: mv.hero, role: null });
    const nx = nextSlot(g);
    if (!nx || !isAI(nx.side)) break;
  } while (g.redo.length);
  landOnOurTurn();
}
function navDraw() {
  const g = S.series && S.series.cur, show = !!(g && ['draft', 'lanes'].includes(g.phase));
  $('plNav').classList.toggle('off', !show);   // hidden but keeps its place, so nothing in the bar moves
  $('undoPlay').disabled = !canUndo(); $('redoPlay').disabled = !canRedo();
}

// ---------------------------------------------------------------- step 1.3: timer (only when the series is set to "timed")
// ban 40 s · pick 60 s per turn (a side's two back-to-back picks share one turn) · check lanes 60 s. AI turns are instant: no clock.
// time out: ban -> no ban · pick -> the AI's top hint (not counted as "used hints") · lanes -> keep the guessed lanes
const CLOCK = { key: null, total: 0, deadline: 0, left: 0, paused: false, fired: false, last: 0 };
const clockPaused = () => !!(CLOCK.key && CLOCK.paused);

function clockWanted() {   // -> [key, seconds] for the turn on screen, or null when no clock should run
  const s = S.series; if (!s || s.timer !== 'timed') return null;
  const g = s.cur, r = PL.resp;
  if (g.phase === 'lanes') return [`${s.started_at}#${g.no}#lanes`, 60];
  if (g.phase !== 'draft' || !r || r.done || isAI(r.side)) return null;
  const first = pairPart(r) === 'ตัวที่ 2 จาก 2' ? r.slot - 1 : r.slot;   // second of a pair keeps the pair's clock
  return [`${s.started_at}#${g.no}#${first}`, r.action === 'ban' ? 40 : 60];
}

function clockSync() {
  const w = clockWanted();
  if (!w) { CLOCK.key = null; CLOCK.paused = false; if (!PL.busy) PL.pauseNext = false; clockDraw(); return; }
  if (w[0] !== CLOCK.key) {
    Object.assign(CLOCK, { key: w[0], total: w[1], deadline: Date.now() + w[1] * 1000, left: w[1] * 1000, paused: !!PL.pauseNext, fired: false });
    PL.pauseNext = false;
  }
  clockDraw();
}

function clockDraw() {
  const box = $('plClock'), on = !!CLOCK.key;
  box.classList.toggle('hidden', !on);
  $('tab-play').classList.toggle('paused', clockPaused());
  if (!on) return;
  const sec = Math.max(0, Math.ceil(CLOCK.left / 1000));
  $('clockTxt').textContent = sec >= 60 ? '1:00' : `0:${String(sec).padStart(2, '0')}`;
  $('clockBar').style.width = `${Math.max(0, CLOCK.left / (CLOCK.total * 1000)) * 100}%`;
  box.classList.toggle('low', sec <= 10);
  $('pauseBtn').textContent = CLOCK.paused ? 'เล่นต่อ' : 'หยุดเวลา';
}

function clockTick() {
  const now = Date.now(), dt = now - (CLOCK.last || now); CLOCK.last = now;
  if (!CLOCK.key || CLOCK.fired) return;
  // frozen while paused, while the play page is not on screen, and while the next turn is being fetched
  if (CLOCK.paused || !$('tab-play').classList.contains('active') || PL.busy) { CLOCK.deadline += dt; return; }
  CLOCK.left = CLOCK.deadline - now;
  if (CLOCK.left <= 0) { CLOCK.left = 0; CLOCK.fired = true; clockDraw(); clockTimeout(); return; }
  clockDraw();
}

function clockTimeout() {
  const g = S.series.cur, r = PL.resp;
  if (g.phase === 'lanes') { toast('หมดเวลา ใช้เลนที่ AI เดาไว้', 'info'); finishGame(); return; }
  if (!r || r.done || isAI(r.side)) return;
  g.redo = [];
  if (r.action === 'ban') { toast('หมดเวลา ช่องนี้ไม่แบน', 'info'); $('plSearch').value = ''; place(null); return; }
  const skip = skipFor(r), best = r.recommendations.find((x) => !skip(x.hero));
  if (!best) return;
  toast(`หมดเวลา ระบบเลือก ${best.hero} ให้`, 'info');
  $('plSearch').value = ''; place(best.hero);
}

function clockPause() {
  if (!CLOCK.key) return;
  if (CLOCK.paused) CLOCK.deadline = Date.now() + CLOCK.left;
  CLOCK.paused = !CLOCK.paused; clockDraw();
}

function initPlay() {
  $('plLane').innerHTML = ['ทั้งหมด', ...S.meta.roles].map((ro, i) => `<button data-lane="${i ? esc(ro) : ''}" class="${i ? '' : 'on'}">${i ? LANE_TH[ro] : ro}</button>`).join('');
  $('plLane').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    PL.lane = b.dataset.lane || null;
    $('plSearch').value = '';
    for (const x of $('plLane').children) x.classList.toggle('on', x === b);
    renderPlayPool();
  });
  $('plSearch').addEventListener('input', renderPlayPool);
  $('pauseBtn').onclick = clockPause;
  $('undoPlay').onclick = undoPlay; $('redoPlay').onclick = redoPlay;
  setInterval(clockTick, 200);
  $('plSearch').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.target.value = ''; renderPlayPool(); } });
  $('plHide').addEventListener('change', renderPlayPool);
  $('noBanBtn').onclick = () => {
    if (PL.edit) { editSlot(null); return; }
    const r = PL.resp, g = S.series.cur;
    if (!isReview() || PL.busy || !r || r.done || r.action !== 'ban' || g.phase !== 'draft') return;
    g.redo = []; place(null);
  };
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && PL.edit) { PL.edit = null; renderBoard(); } });
  $('hintBtn').onclick = () => {
    const s = S.series; if (!s) return;
    s.hints = !s.hints;
    if (s.hints && PL.resp && !PL.resp.done && s.cur.phase === 'draft' && !isAI(PL.resp.side)) s.cur.hinted = true;
    saveSeries(); renderBoard();
  };
}

// ---------------------------------------------------------------- ถาม-ตอบ AI (RAG)
// The answers stay in this browser tab only (sessionStorage); the server keeps no questions.
const ASK_KEY = 'ask_log';
const ASK_EXAMPLES = ['ฮีโร่ตัวไหนวินเรตสูงสุด', 'ใครชนะ Florentino บ่อย', 'แพตช์ล่าสุดใครโดนเนิร์ฟบ้าง', 'คู่หูของ Hayate มีใครบ้าง', 'ทำไมคนชอบแบน Rouie', 'โรมตัวไหนมีสตัน'];
const ASK = { log: [], busy: false };
function initAsk() {
  try { ASK.log = JSON.parse(sessionStorage.getItem(ASK_KEY) || '[]'); } catch (e) { ASK.log = []; }
  $('askDisc').textContent = DISCLAIMER;
  $('askEx').innerHTML = '<span class="ask-ex-l">ลองถาม</span>' + ASK_EXAMPLES.map((q) => `<button class="ask-chip">${esc(q)}</button>`).join('');
  $('askEx').querySelectorAll('.ask-chip').forEach((b) => { b.onclick = () => { $('askQ').value = b.textContent; askCount(); sendAsk(b.textContent); }; });
  const q = $('askQ');
  q.addEventListener('input', askCount);
  q.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendAsk(q.value); } });
  $('askBtn').onclick = () => sendAsk(q.value);
  $('askLog').addEventListener('click', (e) => {
    const opt = e.target.closest('.ask-opt');
    if (opt) { const x = ASK.log[+opt.dataset.i]; sendAsk(x.q, opt.dataset.h); return; }
    const c = e.target.closest('.ask-cite');
    if (c) { const d = c.closest('.ask-item').querySelector('details'); if (d) { d.open = true; const s = d.querySelector(`[data-no="${c.dataset.no}"]`); if (s) { s.classList.add('flash'); setTimeout(() => s.classList.remove('flash'), 1200); } } }
  });
}
function askCount() { $('askCount').textContent = `${$('askQ').value.length}/300`; }
async function openAsk() {
  renderAskLog();
  setTimeout(() => $('askQ').focus(), 0);
  try {
    const r = await api('/api/ask/left');
    askLeftText(r.ready ? r.left : null);
  } catch (e) { askLeftText(null); }
}
function askLeftText(left) {
  $('askLeft').textContent = left === null ? 'ระบบถามตอบยังไม่เปิดใช้' : `วันนี้ถามได้อีก ${left} คำถาม`;
  $('askBtn').disabled = left === 0 || left === null;
}
async function sendAsk(text, meant = null) {
  const q = String(text || '').trim();
  if (!q || ASK.busy) return;
  ASK.busy = true; $('askBtn').disabled = true;
  ASK.log.unshift({ q, meant, wait: true });
  renderAskLog();
  try {
    const r = await api('/api/ask', { question: q, meant });
    ASK.log[0] = { q, meant, ...r };
    askLeftText(r.left);
    if (!meant) $('askQ').value = '';
    askCount();
  } catch (e) {
    ASK.log.shift();
    toast(e.message);
  } finally {
    ASK.busy = false;
    if ($('askLeft').textContent.indexOf(' 0 ') < 0 && $('askLeft').textContent.indexOf('ยังไม่') < 0) $('askBtn').disabled = false;
    ASK.log = ASK.log.slice(0, 30);
    try { sessionStorage.setItem(ASK_KEY, JSON.stringify(ASK.log.filter((x) => !x.wait))); } catch (e) { /* storage full or blocked */ }
    renderAskLog();
  }
}
function renderAskLog() {
  $('askLog').innerHTML = ASK.log.map((x, i) => {
    const head = `<div class="ask-q">${esc(x.q)}${x.meant ? ` <span class="ask-meant">หมายถึง ${esc(x.meant)}</span>` : ''}</div>`;
    if (x.wait) return `<div class="ask-item">${head}<div class="ask-a ask-wait">กำลังหาคำตอบ…</div></div>`;
    let body = esc(x.answer).replace(/\[(\d+(?:\s*,\s*\d+)*)\]/g, (m, g) => g.split(',').map((n) => `<button class="ask-cite" data-no="${n.trim()}">${n.trim()}</button>`).join(''));
    if (x.status === 'ask_back') body = `${esc(x.answer)}<div class="ask-opts">${x.options.map((h) => `<button class="ask-opt" data-i="${i}" data-h="${esc(h)}">${esc(h)}</button>`).join('')}</div>`;
    const guess = x.guessed && x.guessed.length ? `<div class="ask-guess">เข้าใจว่าหมายถึง ${esc(x.guessed.join(', '))}</div>` : '';
    const src = x.sources && x.sources.length ? `<details${x.status === 'unchecked' ? ' open' : ''}><summary>แหล่งข้อมูล (${x.sources.length})</summary>${x.sources.map((s) =>
      `<div class="ask-src" data-no="${s.no}"><b>${s.no}. ${esc(s.title)}</b> <span class="muted">${esc(s.source)}</span><p>${esc(s.text)}</p></div>`).join('')}</details>` : '';
    return `<div class="ask-item ask-${x.status}">${head}${guess}<div class="ask-a">${body}</div>${src}</div>`;
  }).join('');
}

function showTab(name, nav = name) {
  document.querySelectorAll('.tabpane').forEach((p) => p.classList.toggle('active', p.id === `tab-${name}`));
  document.querySelectorAll('[data-nav]').forEach((a) => a.classList.toggle('on', a.dataset.nav === nav));
  document.body.classList.toggle('page-home', ['home', 'history', 'setup', 'play', 'aset', 'review', 'ask'].includes(name));
  window.scrollTo(0, 0);
}

init().catch((e) => toast('โหลดไม่สำเร็จ: ' + e.message));

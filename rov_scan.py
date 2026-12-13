"""ระบบสแกนภาพ draft RoV -> JSON ต่อแมตช์ (ใช้ใน AI_DRAFTING_HERO_ROV.ipynb)

ทุก path อ้างจากโฟลเดอร์โปรเจกต์ (โฟลเดอร์ที่มี Data/ และ Source/)
"""
import io
import itertools
import json
import os
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

SOURCE_DIR = "Source"
MATCH_DIR = "Data/matches"
HERO_DIR = "Data/hero_dataset_picture"
TEAM_DIR = "Data/teams_dataset_picture"
HERO_DB = "Data/hero_database.json"

ROLES = ["Dark Slayer Lane", "Jungle", "Mid Lane", "Abyssal Dragon Lane", "Roaming"]
SLOT_KEYS = ["blue_bans", "red_bans", "blue_picks", "red_picks"]
DRAFT_MODES = ["global_ban_pick", "normal_ban_pick"]
NO_BAN = "-"
GB_RESET_GAME = 7  # เกมตัดสินของ Bo7

MATCH_THRESHOLD = 0.75      # ต่ำกว่านี้ขึ้นเตือนให้ตรวจ
TEAM_THRESHOLD = 0.70
MAX_PER_HERO = 20
MAX_PER_TEAM = 10

# ชื่อทีมในชื่อไฟล์ (ตัวพิมพ์เล็ก) -> รหัสกลาง
TEAM_ALIAS = {
    "icmu": "cmu", "sol": "slx", "sb": "sbac", "gjs": "GJCP", "ibz": "IBE",
    "jairaw": "ใจร้าว", "frozenkiss": "FZK", "fzk": "FZK",
    "jayop": "Jayop", "4yes": "4yes", "wanoiz": "Wanoiz",
    "satoshi": "ST", "rd": "RSD", "hw": "YW",
}

FILE_PATTERN = re.compile(r"^(.+?)\((\d+)\)(?:-|_vs_)(.+?)\((\d+)\)_game(\d+)\.png$", re.IGNORECASE)


# ----------------------------------------------------------------------------
# ไฟล์ (cv2.imread / imwrite บน Windows ใช้กับ path ภาษาไทยไม่ได้)
# ----------------------------------------------------------------------------
def imread(path):
    try:
        buf = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    return cv2.imdecode(buf, cv2.IMREAD_COLOR) if buf.size else None


def imwrite(path, img):
    ok, buf = cv2.imencode(".png", img)
    if ok:
        buf.tofile(path)
    return ok


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


def natural_key(s):
    return [int(c) if c.isdigit() else c.lower() for c in re.split(r"(\d+)", s)]


def next_image_path(folder):
    """เลขถัดจากเลขมากที่สุด จึงไม่เขียนทับภาพเดิม"""
    nums = [int(n.split(".")[0]) for n in os.listdir(folder) if n.split(".")[0].isdigit()]
    return f"{folder}/{max(nums, default=0) + 1}.png"


# ----------------------------------------------------------------------------
# Layout: พิกัดช่อง (x1, y1, x2, y2) บนภาพ 1920x1080
# ทุกรายการเรียงตาม order 1, 2, 3, ... (ไม่ใช่ตามตำแหน่งซ้ายไปขวา)
# ----------------------------------------------------------------------------
def _row(xs, w, y1, y2):
    return [(x, y1, x + w, y2) for x in xs]


def _circles(centers, r):
    return [(max(0, x - r), y - r, x + r, y + r) for x, y in centers]


def _reverse(boxes):
    return boxes[::-1]


LAYOUTS = {
    # Pro League, TEPL สายบน/สายล่าง, Streamer Playoffs
    "bar": dict(
        blue_bans=_row([100, 180, 260, 340], 70, 720, 790),
        red_bans=_reverse(_row([1510, 1590, 1670, 1750], 70, 720, 790)),
        blue_picks=_row([0, 140, 280, 420, 560], 140, 810, 1040),
        red_picks=_reverse([(1210, 810, 1350, 1040), (1350, 810, 1500, 1040), (1500, 810, 1640, 1040),
                            (1640, 810, 1780, 1040), (1780, 810, 1920, 1040)]),
        logos=((730, 830, 850, 940), (1070, 830, 1190, 940)),
    ),
    "apl": dict(
        blue_bans=_row([266, 346, 426, 506], 70, 700, 770),
        red_bans=_reverse(_row([1344, 1424, 1504, 1584], 70, 700, 770)),
        blue_picks=_row([43, 223, 403, 583, 763], 165, 808, 1005),
        red_picks=_reverse(_row([992, 1172, 1352, 1532, 1712], 165, 808, 1005)),
        logos=((40, 658, 150, 768), (1770, 658, 1880, 768)),
    ),
    "valor": dict(
        blue_bans=_row([600, 658, 716, 774], 52, 732, 785),
        red_bans=_reverse(_row([1093, 1151, 1209, 1267], 52, 732, 785)),
        blue_picks=_row([13, 152, 291, 430, 569], 138, 828, 1060),
        red_picks=_reverse(_row([1210, 1349, 1488, 1627, 1766], 138, 828, 1060)),
        logos=((730, 920, 845, 1035), (1075, 920, 1190, 1035)),
    ),
    # Est Cola: red_picks เรียงซ้ายไปขวา (ตามข้อมูลที่บันทึกไว้)
    "estcola": dict(
        blue_bans=_row([313, 393, 473, 553], 72, 746, 817),
        red_bans=_reverse(_row([1295, 1375, 1455, 1535], 72, 746, 817)),
        blue_picks=_row([0, 141, 282, 423, 564], 138, 832, 1075),
        red_picks=_row([1218, 1359, 1500, 1641, 1782], 138, 832, 1075),
        logos=((90, 750, 210, 810), (1730, 750, 1850, 810)),
    ),
    # TEPL 2026 รอบแบ่งกลุ่มและ Playoffs (ช่อง ban อยู่เยื้องเข้ามาจาก "bar")
    "tepl": dict(
        blue_bans=_row([146, 221, 296, 371], 66, 727, 793),
        red_bans=_reverse(_row([1484, 1559, 1634, 1709], 66, 727, 793)),
        blue_picks=_row([0, 140, 280, 420, 560], 140, 810, 1040),
        red_picks=_reverse([(1210, 810, 1350, 1040), (1350, 810, 1500, 1040), (1500, 810, 1640, 1040),
                            (1640, 810, 1780, 1040), (1780, 810, 1920, 1040)]),
        logos=((725, 850, 853, 978), (1067, 850, 1195, 978)),
    ),
    # RoV Pro League 2026 Winter (ช่อง ban อยู่เยื้องเข้ามา, ภาพฮีโร่ไม่มีชื่อผู้เล่นทับ)
    "winter": dict(
        blue_bans=_row([105, 183, 261, 338], 72, 716, 790),
        red_bans=_reverse(_row([1510, 1587, 1663, 1741], 72, 716, 790)),
        blue_picks=_row([0, 142, 283, 425, 566], 141, 809, 1042),
        red_picks=_reverse(_row([1212, 1354, 1495, 1637, 1778], 142, 809, 1042)),
        logos=((735, 850, 850, 945), (1075, 850, 1190, 945)),
    ),
    # AIC 2026 Swiss Stage (ช่อง ban ใต้กล้อง ฮีโร่มีชื่อผู้เล่นแนวตั้งและไอคอนตำแหน่งทับ)
    "aic_swiss": dict(
        blue_bans=_row([10, 90, 170, 250], 70, 730, 800),
        red_bans=_reverse(_row([1600, 1680, 1760, 1840], 70, 730, 800)),
        blue_picks=_row([12, 176, 340, 504, 668], 157, 822, 1065),
        red_picks=_reverse(_row([1096, 1260, 1424, 1588, 1752], 157, 822, 1065)),
        logos=((845, 895, 945, 995), (975, 895, 1080, 995)),
    ),
    # RoV Pro League Qualifier (2027)
    "qualifier": dict(
        blue_bans=_row([146, 221, 296, 371], 65, 760, 825),
        red_bans=_reverse(_row([1483, 1558, 1633, 1708], 65, 760, 825)),
        blue_picks=_row([15, 154, 293, 432, 571], 136, 836, 1072),
        red_picks=_reverse(_row([1211, 1350, 1489, 1628, 1767], 136, 836, 1072)),
        logos=((735, 862, 865, 977), (1050, 862, 1182, 977)),
    ),
    # TEPL รอบก่อน 8 ทีม
    "tepl_list": dict(
        blue_bans=[(72, 205, 128, 261), (154, 205, 210, 261), (72, 673, 128, 729), (154, 673, 210, 729)],
        red_bans=[(1709, 205, 1765, 261), (1791, 205, 1847, 261), (1709, 673, 1765, 729), (1791, 673, 1847, 729)],
        blue_picks=[(143, y, 228, y + 85) for y in (288, 407, 528, 778, 898)],
        red_picks=[(1691, y, 1776, y + 85) for y in (288, 407, 528, 778, 898)],
        logos=((662, 37, 761, 137), (1155, 37, 1255, 137)),
    ),
    # Streamer รอบเก็บคะแนน (หน้าจอในเกม ตำแหน่งต่างกันตามผู้สตรีม จึงหาจากคำว่า "นับถอยหลัง")
    "ingame": dict(
        blue_bans=_circles([(14, 108), (80, 108), (147, 108), (214, 108)], 26),
        # หน้าจอในเกม: ban ทั้งสองฝั่งเรียงซ้ายไปขวา
        red_bans=_circles([(1707, 108), (1774, 108), (1841, 108), (1904, 108)], 26),
        blue_picks=_circles([(110, y) for y in (263, 392, 521, 650, 779)], 45),
        red_picks=_circles([(1807, y) for y in (265, 394, 523, 652, 781)], 45),
        logos=None,
    ),
}

# ภาพอ้างอิงสำหรับหา layout "ingame"
INGAME_REF = "Source/Streamer/ทัวร์สตรีมเมอร์/รอบเก็บคะแนน/04-28/Jayop vs ChickenV/Jayop(1)-ChickenV(0)_game1.png"
INGAME_ANCHOR = (893, 90, 1022, 120)
_anchor_cache = {}


def choose_layout(path):
    p = path.replace("\\", "/")
    if "/APL " in p:
        return "apl"
    if "/ROV Pro League/winter 2026/" in p or "/AIC 2026/Wildcard/" in p:
        return "winter"
    if "/AIC 2026/Swiss Stage/" in p:
        return "aic_swiss"
    if "/Valor City" in p:
        return "valor"
    if "/Est Cola" in p:
        return "estcola"
    if "/รอบก่อน 8 ทีม/" in p and "/TEPL" in p:
        return "tepl_list"
    if "/TEPL/Group Stage/" in p or "/TEPL/Playoffs/" in p:
        return "tepl"
    if "/TEPL/Qualifiers/" in p:
        return "qualifier"
    if "/Streamer/" in p and "/Playoffs/" not in p:
        return "ingame"
    return "bar"


def locate_ingame(img):
    """คืน (scale, dx, dy, score) ที่แปลงพิกัดของภาพอ้างอิงไปเป็นภาพนี้"""
    if "tmpl" not in _anchor_cache:
        ref = imread(INGAME_REF)
        if ref is None:
            raise FileNotFoundError(INGAME_REF)
        x1, y1, x2, y2 = INGAME_ANCHOR
        _anchor_cache["tmpl"] = cv2.cvtColor(ref[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    tmpl = _anchor_cache["tmpl"]
    area = cv2.cvtColor(img[:320, 560:1360], cv2.COLOR_BGR2GRAY)
    best = (-1.0, 1.0, (0, 0))
    for s in np.arange(0.70, 1.151, 0.01):
        t = cv2.resize(tmpl, None, fx=s, fy=s)
        _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))
        if score > best[0]:
            best = (score, float(s), loc)
    score, s, (lx, ly) = best
    return s, lx + 560 - INGAME_ANCHOR[0] * s, ly - INGAME_ANCHOR[1] * s, score


def slot_boxes(img, layout):
    boxes = {k: list(LAYOUTS[layout][k]) for k in SLOT_KEYS}
    info = ""
    if layout == "ingame":
        s, dx, dy, score = locate_ingame(img)
        h, w = img.shape[:2]

        def move(b):
            x1, y1, x2, y2 = b
            return (int(np.clip(x1 * s + dx, 0, w - 2)), int(np.clip(y1 * s + dy, 0, h - 2)),
                    int(np.clip(x2 * s + dx, 2, w)), int(np.clip(y2 * s + dy, 2, h)))

        boxes = {k: [move(b) for b in v] for k, v in boxes.items()}
        info = f"หาตำแหน่งหน้าจอได้ {score:.2f} (scale {s:.2f})" + ("  ⚠️ ตรวจพิกัด" if score < 0.6 else "")
    return boxes, info


def crop(img, box):
    x1, y1, x2, y2 = box
    return img[y1:y2, x1:x2]


# ----------------------------------------------------------------------------
# เทียบภาพ
# ----------------------------------------------------------------------------
def folder_name(hero):
    return hero.replace("'", "_")


class Library:
    """ภาพต้นแบบฮีโร่ / โลโก้ และชื่อฮีโร่ที่รู้จัก"""

    def __init__(self):
        self.db = read_json(HERO_DB) if os.path.exists(HERO_DB) else {}
        self.by_folder = {folder_name(h): h for h in self.db}
        self.heroes = {}
        self._resized = {}
        for folder in sorted(os.listdir(HERO_DIR)):
            name = self.by_folder.get(folder, folder)
            for f in os.listdir(f"{HERO_DIR}/{folder}"):
                img = imread(f"{HERO_DIR}/{folder}/{f}")
                if img is not None:
                    self.add_hero_image(name, img)
        self.teams = defaultdict(list)
        for folder in os.listdir(TEAM_DIR):
            for f in os.listdir(f"{TEAM_DIR}/{folder}"):
                img = imread(f"{TEAM_DIR}/{folder}/{f}")
                if img is not None:
                    self.teams[folder].append(cv2.resize(img, (80, 80)))

    def add_hero_image(self, name, img):
        gray = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (120, 120))
        self.heroes.setdefault(name, []).append(gray)

    def names(self):
        return sorted((set(self.db) | set(self.heroes)) - {NO_BAN}, key=str.lower)

    def detect_hero(self, img, round_slot=False):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        best_name, best = "", -1.0
        if round_slot:
            # ช่องวงกลม: ใช้ส่วนกลาง แล้วหาในภาพต้นแบบหลายขนาด
            core = cv2.resize(gray, (80, 80))[10:70, 10:70]
        else:
            core = cv2.resize(gray, (120, 120))
        for name, templates in self.heroes.items():
            for t in templates:
                if round_slot:
                    sizes = self._resized.get(id(t))
                    if sizes is None:
                        sizes = self._resized[id(t)] = [cv2.resize(t, (n, n)) for n in (68, 80, 94, 110, 128)]
                    score = max(float(cv2.matchTemplate(x, core, cv2.TM_CCOEFF_NORMED).max()) for x in sizes)
                else:
                    # ตัดขอบต้นแบบออกเล็กน้อย เพื่อให้เลื่อนตำแหน่งได้
                    score = float(cv2.matchTemplate(core, t[6:114, 6:114], cv2.TM_CCOEFF_NORMED).max())
                if score > best:
                    best_name, best = name, score
        return best_name, best

    def team_score(self, img, box, team):
        x1, y1, x2, y2 = box
        px, py = (x2 - x1) // 8, (y2 - y1) // 8
        area = cv2.resize(img[max(0, y1 - py):y2 + py, max(0, x1 - px):x2 + px], (100, 100))
        return max((float(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED).max())
                    for t in self.teams.get(team, [])), default=-1.0)

    def detect_sides(self, img, layout, team1, team2):
        """คืน (blue, red, มั่นใจหรือไม่) โดยเลือกจากสองทีมในคู่เท่านั้น"""
        zones = LAYOUTS[layout]["logos"]
        if not zones:
            return team1, team2, False
        left, right = zones
        a, b = self.team_score(img, left, team1), self.team_score(img, right, team2)
        c, d = self.team_score(img, left, team2), self.team_score(img, right, team1)
        keep, swap = a + b, c + d
        blue, red, scores = (team1, team2, (a, b)) if keep >= swap else (team2, team1, (c, d))
        sure = max(scores) >= TEAM_THRESHOLD and abs(keep - swap) >= 0.4
        return blue, red, sure


# ----------------------------------------------------------------------------
# ข้อมูลจากชื่อไฟล์และโฟลเดอร์
# ----------------------------------------------------------------------------
def normalise_team(name, known):
    name = name.strip()
    if name.lower() in TEAM_ALIAS:
        return TEAM_ALIAS[name.lower()]
    return next((k for k in known if k.lower() == name.lower()), name)


def parse_filename(path, known_teams=()):
    m = FILE_PATTERN.match(os.path.basename(path))
    if not m:
        return None
    a, s1, b, s2, game = m.groups()
    t1, t2 = normalise_team(a, known_teams), normalise_team(b, known_teams)
    return dict(team1=t1, team2=t2, score={t1: int(s1), t2: int(s2)}, game=int(game))


def parse_metadata(path):
    parts = path.replace("\\", "/").split("/")
    parts = parts[parts.index(SOURCE_DIR) + 1:-1]
    category, tournament, rest = parts[0], parts[1], parts[2:]
    stage = rest[0] if rest else ""
    tail = [p for p in rest[1:] if " vs " not in p.lower()]
    week = day = ""
    if category == "Pro League":
        week = tail[0] if tail else ("Wildcard" if stage == "Wildcard" else "")
        day = tail[1] if len(tail) > 1 else ""
        if stage == "Wildcard":
            stage = parts[2]
    else:
        day = " / ".join(tail)
    return dict(category=category, tournament=tournament, stage=stage, week=week, day=day)


def default_draft_mode(path):
    p = path.replace("\\", "/")
    if "(NM)" in p or ("/TEPL" in p and "/รอบก่อน 8 ทีม/" in p):
        return "normal_ban_pick"
    return "global_ban_pick"


def series_files(path, info, known):
    """ภาพของคู่เดียวกันในโฟลเดอร์เดียวกัน"""
    folder = os.path.dirname(path)
    teams = {info["team1"], info["team2"]}
    out = []
    for f in sorted(os.listdir(folder), key=natural_key):
        other = parse_filename(f, known)
        if other and {other["team1"], other["team2"]} == teams:
            out.append((f"{folder}/{f}", other))
    return out


def find_winner(path, info, known):
    """ทีมที่สกอร์เพิ่มขึ้น 1 จากเกมก่อนหน้า คืน (winner, คำเตือน)"""
    warnings = []
    series = series_files(path, info, known)
    total = sum(info["score"].values())
    if total != info["game"]:
        warnings.append(f"เลขเกมในชื่อไฟล์คือ {info['game']} แต่สกอร์รวมได้ {total} — ตรวจชื่อไฟล์")
    if sum(o["game"] == info["game"] for _, o in series) > 1:
        warnings.append(f"มีภาพ game{info['game']} ของคู่นี้มากกว่า 1 ภาพ")
    if total == 1:
        prev = {t: 0 for t in info["score"]}
    else:
        prev = next((o["score"] for _, o in series if sum(o["score"].values()) == total - 1), None)
    if prev:
        diff = {t: info["score"][t] - prev[t] for t in info["score"]}
        if sorted(diff.values()) == [0, 1]:
            return max(diff, key=diff.get), warnings
    warnings.append("หาผู้ชนะจากชื่อไฟล์ไม่ได้ กรุณาเลือกเอง")
    return "", warnings


def saved_matches():
    return {f: read_json(f"{MATCH_DIR}/{f}") for f in sorted(os.listdir(MATCH_DIR)) if f.endswith(".json")}


def pending_images(folder=SOURCE_DIR):
    """ภาพที่ยังไม่มี JSON ตัดสินจาก source_image ไม่ใช่ชื่อไฟล์ JSON"""
    done = {m["source_image"] for m in saved_matches().values()}
    out = []
    for root, _, files in os.walk(folder):
        for f in files:
            path = f"{root}/{f}".replace("\\", "/")
            if FILE_PATTERN.match(f) and path not in done:
                out.append(path)
    return sorted(out, key=natural_key)


def match_filename(data):
    """ชื่อ JSON ที่ไม่ชนกับแมตช์อื่น"""
    base = f"{data['team1']}_{data['team2']}_game{data['game']}"
    taken = {f.lower() for f in os.listdir(MATCH_DIR)}
    if f"{base}.json".lower() not in taken:
        return f"{base}.json"
    folders = data["source_image"].split("/")[2:-1]
    tags = [p for p in folders if " vs " not in p.lower()]
    for n in range(1, len(tags) + 1):
        name = f"{base}__{'_'.join(t.replace(' ', '') for t in tags[-n:])}.json"
        if name.lower() not in taken:
            return name
    i = 2
    while f"{base}__{i}.json".lower() in taken:
        i += 1
    return f"{base}__{i}.json"


def role_history(matches):
    history = defaultdict(Counter)
    for m in matches.values():
        for key in ("blue_picks", "red_picks"):
            for x in m[key]:
                history[x["hero"]][x["role"]] += 1
    return history


def guess_roles(heroes, history, db):
    """จัด role ทั้งทีมพร้อมกันให้เข้ากับประวัติมากที่สุด โดยไม่ซ้ำ"""
    def weight(hero, role):
        total = sum(history[hero].values())
        share = history[hero][role] / total if total else 0
        return share + (0.01 if role in db.get(hero, []) else 0)

    return list(max(itertools.permutations(ROLES), key=lambda p: sum(map(weight, heroes, p))))


# ----------------------------------------------------------------------------
# สแกนหนึ่งภาพ / ตรวจ / บันทึก
# ----------------------------------------------------------------------------
def scan_image(path, lib):
    img = imread(path)
    if img is None or img.shape[:2] != (1080, 1920):
        raise ValueError(f"เปิดภาพไม่ได้ หรือขนาดไม่ใช่ 1920x1080: {path}")
    matches = saved_matches()
    known = {m[k] for m in matches.values() for k in ("team1", "team2")}
    info = parse_filename(path, known)
    layout = choose_layout(path)
    boxes, note = slot_boxes(img, layout)
    winner, warnings = find_winner(path, info, known)
    blue, red, sure = lib.detect_sides(img, layout, info["team1"], info["team2"])
    if not sure:
        warnings.append("ทายฝั่งทีมไม่ได้อย่างมั่นใจ ตรวจ Blue/Red จากภาพ")
    if note:
        warnings.append(note)

    jobs = [(key, order, box, crop(img, box)) for key in SLOT_KEYS for order, box in enumerate(boxes[key], 1)]
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        found = list(pool.map(lambda j: lib.detect_hero(j[3], round_slot=(layout == "ingame")), jobs))
    slots = {key: [] for key in SLOT_KEYS}
    for (key, order, box, piece), (hero, score) in zip(jobs, found):
        slots[key].append(dict(order=order, hero=hero, score=score, crop=piece, box=box))
    history = role_history(matches)
    for key in ("blue_picks", "red_picks"):
        for slot, role in zip(slots[key], guess_roles([s["hero"] for s in slots[key]], history, lib.db)):
            slot["role"] = role
    return dict(path=path, img=img, layout=layout, info=info, winner=winner, blue=blue, red=red,
                draft_mode=default_draft_mode(path), slots=slots, warnings=warnings)


def build_match(scan, answers):
    """answers: blue, red, winner, duration, draft_mode, heroes{key: [..]}, roles{key: [..]}"""
    info = scan["info"]
    data = parse_metadata(scan["path"])
    data.update(team1=info["team1"], team2=info["team2"], game=info["game"],
                winner=answers["winner"], duration=answers["duration"].strip(),
                blue_side=answers["blue"], red_side=answers["red"],
                draft_mode=answers["draft_mode"], source_image=scan["path"])
    for key in SLOT_KEYS:
        data[key] = []
        for i, slot in enumerate(scan["slots"][key]):
            entry = {"order": slot["order"], "hero": answers["heroes"][key][i].strip()}
            if key.endswith("picks"):
                entry["role"] = answers["roles"][key][i]
            data[key].append(entry)
    return data


def validate(data, lib):
    """คืน (errors, ต้องยืนยัน)"""
    errors, confirm = [], []
    teams = {data["team1"], data["team2"]}
    if {data["blue_side"], data["red_side"]} != teams:
        errors.append("Blue และ Red ต้องเป็นคนละทีม")
    if data["winner"] not in teams:
        errors.append("ยังไม่ได้เลือกผู้ชนะ")
    if data["duration"] and not re.fullmatch(r"\d{1,2}\.[0-5]\d", data["duration"]):
        errors.append("เวลาแข่งต้องอยู่ในรูป 15.30")
    heroes = []
    for key in SLOT_KEYS:
        for x in data[key]:
            h = x["hero"]
            if not h or (h == NO_BAN and key.endswith("picks")):
                errors.append(f"{key} order {x['order']} ยังไม่มีชื่อฮีโร่")
            elif h != NO_BAN:
                heroes.append(h)
    errors += [f"ฮีโร่ซ้ำในแมตช์: {h}" for h, n in Counter(heroes).items() if n > 1]
    for key in ("blue_picks", "red_picks"):
        if len({x["role"] for x in data[key]}) != 5:
            errors.append(f"{key}: role ต้องครบ 5 และไม่ซ้ำ")

    known = set(lib.names())
    for h in heroes:
        if h not in known:
            confirm.append(f"ฮีโร่ใหม่ที่ไม่เคยมี: {h!r} (ตรวจตัวสะกด)")
    # global ban pick แบบ Bo7: เกม 7 รีเซ็ตฮีโร่ทุกตัว 6 เกมก่อนหน้าไม่มีผล
    if data["draft_mode"] == "global_ban_pick" and data["game"] != GB_RESET_GAME:
        folder = os.path.dirname(data["source_image"])
        for m in saved_matches().values():
            if os.path.dirname(m["source_image"]) != folder or {m["team1"], m["team2"]} != teams \
                    or m["game"] >= data["game"]:
                continue
            for side in ("blue", "red"):
                now = "blue" if data["blue_side"] == m[f"{side}_side"] else "red"
                rep = {x["hero"] for x in m[f"{side}_picks"]} & {x["hero"] for x in data[f"{now}_picks"]}
                if rep:
                    confirm.append(f"global ban pick แต่ {m[f'{side}_side']} pick ซ้ำกับเกม {m['game']}: "
                                   f"{', '.join(sorted(rep))}")
    return errors, confirm


def save_match(scan, data, lib):
    path = f"{MATCH_DIR}/{match_filename(data)}"
    # เก็บภาพต้นแบบเมื่อฮีโร่ยังมีน้อย หรือระบบทายผิด/ไม่มั่นใจ
    for key in SLOT_KEYS:
        for slot, entry in zip(scan["slots"][key], data[key]):
            hero = entry["hero"]
            folder = f"{HERO_DIR}/{folder_name(hero)}"
            os.makedirs(folder, exist_ok=True)
            count = len(os.listdir(folder))
            weak = slot["hero"] != hero or slot["score"] < MATCH_THRESHOLD
            if count < 3 or (weak and count < MAX_PER_HERO):
                imwrite(next_image_path(folder), slot["crop"])
                lib.add_hero_image(hero, slot["crop"])
    zones = LAYOUTS[scan["layout"]]["logos"]
    if zones:
        for box, team in zip(zones, (data["blue_side"], data["red_side"])):
            folder = f"{TEAM_DIR}/{team}"
            os.makedirs(folder, exist_ok=True)
            if len(os.listdir(folder)) < MAX_PER_TEAM:
                piece = crop(scan["img"], box)
                imwrite(next_image_path(folder), piece)
                lib.teams[team].append(cv2.resize(piece, (80, 80)))
    for key in ("blue_picks", "red_picks"):
        for x in data[key]:
            roles = lib.db.setdefault(x["hero"], [])
            if x["role"] not in roles:
                roles.append(x["role"])
    write_json(HERO_DB, lib.db)
    write_json(path, data)
    return path


# ----------------------------------------------------------------------------
# หน้าจอใน notebook
# ----------------------------------------------------------------------------
class Scanner:
    def __init__(self, folder=SOURCE_DIR):
        import ipywidgets as widgets
        self.w = widgets
        if not os.path.isdir(folder):
            raise FileNotFoundError(f"ไม่พบโฟลเดอร์ {folder}")
        print("กำลังโหลดภาพต้นแบบ...")
        self.lib = Library()
        self.queue = pending_images(folder)
        self.index = 0
        self.root = widgets.VBox()
        print(f"ภาพที่ยังไม่มี JSON: {len(self.queue)}")

    def start(self):
        from IPython.display import display
        display(self.root)
        self.show()

    def _png(self, img, width):
        h, w = img.shape[:2]
        small = cv2.resize(img, (width, max(1, int(h * width / w))))
        return self.w.Image(value=cv2.imencode(".png", small)[1].tobytes(), format="png")

    def show(self, message=""):
        w = self.w
        if self.index >= len(self.queue):
            self.root.children = [w.HTML(f"{message}<h3>✅ ครบทุกภาพในรายการแล้ว</h3>")]
            return
        path = self.queue[self.index]
        self.root.children = [w.HTML(f"{message}<b>🔍 กำลังสแกน...</b> {path}")]
        try:
            scan = scan_image(path, self.lib)
        except Exception as e:  # แสดงบนหน้าจอและให้ข้ามได้
            skip = w.Button(description="⏭️ ข้าม")
            skip.on_click(lambda _: self._next())
            self.root.children = [w.HTML(f"<b style='color:red'>❌ {e}</b>"), skip]
            return

        info = scan["info"]
        teams = [info["team1"], info["team2"]]
        meta = parse_metadata(path)
        head = w.HTML(
            f"{message}<h3>[{self.index + 1}/{len(self.queue)}] {info['team1']} vs {info['team2']} — "
            f"Game {info['game']}</h3>{' / '.join(v for v in meta.values() if v)}<br><code>{path}</code>"
            + "".join(f"<br>⚠️ {x}" for x in scan["warnings"]))
        vis = scan["img"].copy()
        for key in SLOT_KEYS:
            for slot in scan["slots"][key]:
                x1, y1, x2, y2 = slot["box"]
                color = (0, 220, 220) if "bans" in key else ((255, 120, 0) if key.startswith("blue") else (0, 80, 255))
                cv2.rectangle(vis, (x1, y1), (x2, y2), color, 3)
                cv2.putText(vis, str(slot["order"]), (x1 + 4, y1 + 26), 0, 0.9, color, 2)

        blue = w.Dropdown(options=teams, value=scan["blue"], description="🔵 Blue")
        red = w.Dropdown(options=teams, value=scan["red"], description="🔴 Red")
        winner = w.Dropdown(options=[""] + teams, value=scan["winner"], description="Winner")
        duration = w.Text(placeholder="เช่น 18.32", description="เวลาจบ")
        mode = w.Dropdown(options=DRAFT_MODES, value=scan["draft_mode"], description="Draft")

        names = self.lib.names()
        heroes, roles, blocks = {}, {}, []
        for key in SLOT_KEYS:
            heroes[key], roles[key] = [], []
            rows = [w.HTML(f"<h4>{key}</h4>")]
            for slot in scan["slots"][key]:
                flag = "✅" if slot["score"] >= MATCH_THRESHOLD else "⚠️"
                hero = w.Combobox(value=slot["hero"], options=names + [NO_BAN], ensure_option=False,
                                  placeholder="ชื่อฮีโร่", layout=w.Layout(width="180px"))
                heroes[key].append(hero)
                row = [self._png(slot["crop"], 60),
                       w.HTML(f"{flag} {slot['order']} <small>({slot['score']:.2f})</small>",
                              layout=w.Layout(width="90px")), hero]
                if key.endswith("picks"):
                    role = w.Dropdown(options=ROLES, value=slot["role"], layout=w.Layout(width="190px"))
                    roles[key].append(role)
                    row.append(role)
                rows.append(w.HBox(row, layout=w.Layout(align_items="center")))
            blocks.append(w.VBox(rows))

        confirm = w.Checkbox(description="ตรวจคำเตือนแล้ว ยืนยันบันทึก", indent=False)
        status = w.HTML()
        save = w.Button(description="💾 Save Match", button_style="success")
        skip = w.Button(description="⏭️ ข้าม")
        back = w.Button(description="⬅️ ย้อนกลับ", disabled=self.index == 0)

        def on_save(_):
            save.disabled = True
            try:
                data = build_match(scan, dict(
                    blue=blue.value, red=red.value, winner=winner.value, duration=duration.value,
                    draft_mode=mode.value,
                    heroes={k: [x.value for x in v] for k, v in heroes.items()},
                    roles={k: [x.value for x in v] for k, v in roles.items()}))
                if data["source_image"] not in pending_images(os.path.dirname(path)):
                    status.value = "ℹ️ ภาพนี้บันทึกไปแล้ว กดข้ามเพื่อทำภาพถัดไป"
                    return
                errors, warn = validate(data, self.lib)
                if errors or (warn and not confirm.value):
                    status.value = "".join(f"<br>❌ {e}" for e in errors) + "".join(f"<br>⚠️ {x}" for x in warn)
                    save.disabled = False
                    return
                saved = save_match(scan, data, self.lib)
            except Exception as e:
                status.value = f"<b style='color:red'>❌ บันทึกไม่สำเร็จ: {e}</b>"
                save.disabled = False
                return
            self._next(f"✅ บันทึกแล้ว: <code>{saved}</code>")

        save.on_click(on_save)
        skip.on_click(lambda _: self._next())
        back.on_click(lambda _: self._back())
        self.root.children = [
            head, self._png(vis, 960),
            w.HBox([blue, red]), w.HBox([winner, duration, mode]),
            w.HBox([blocks[0], blocks[1]]), w.HBox([blocks[2], blocks[3]]),
            confirm, w.HBox([back, skip, save]), status,
        ]

    def _next(self, message=""):
        self.index += 1
        self.show(message)

    def _back(self):
        self.index -= 1
        self.show()

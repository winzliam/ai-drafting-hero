"""สร้างร่าง JSON และหน้า review.html จากภาพดราฟที่ยังไม่บันทึก โดยเลือก template ได้

ไม่เขียนอะไรลง Data/matches และไม่เพิ่มภาพเข้าคลังฮีโร่/ทีม

วิธีใช้:
    python make_review.py                      (ถามทีละข้อ)
    python make_review.py "<โฟลเดอร์ใน Source>" --layout apl --name apl_day1
"""
import argparse
import base64
import html
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import cv2

import rov_scan as r

REVIEW_DIR = "Data/draft_review"
LAYOUT_HELP = {
    "auto": "ให้ระบบเลือกจากชื่อโฟลเดอร์",
    "bar": "แถบดราฟด้านล่าง (Pro League และอื่นๆ)",
    "apl": "APL",
    "winter": "Pro League 2026 Winter",
    "valor": "Valor City",
    "estcola": "Est Cola",
    "tepl_list": "TEPL รอบก่อน 8 ทีม (แบบรายการ)",
    "ingame": "หน้าจอในเกม (Streamer รอบเก็บคะแนน)",
}
_auto_layout = r.choose_layout


def ask_layout():
    names = ["auto"] + list(r.LAYOUTS)
    print("\nเลือก template ของหน้าดราฟ:")
    for i, name in enumerate(names):
        print(f"  {i}. {name:10} {LAYOUT_HELP.get(name, '')}")
    while True:
        answer = input("พิมพ์เลขหรือชื่อ [0]: ").strip() or "0"
        if answer in names:
            return answer
        if answer.isdigit() and int(answer) < len(names):
            return names[int(answer)]
        print("ไม่มีตัวเลือกนี้")


def source_path(folder):
    """แปลงเป็น path แบบ Source/... ให้ตรงกับ source_image ใน JSON"""
    full = os.path.abspath(folder.strip().strip('"'))
    rel = os.path.relpath(full, ROOT).replace("\\", "/")
    if not os.path.isdir(full) or not (rel == r.SOURCE_DIR or rel.startswith(r.SOURCE_DIR + "/")):
        sys.exit(f"ต้องเป็นโฟลเดอร์ที่อยู่ใน {r.SOURCE_DIR}: {folder}")
    return rel


def new_folder(name):
    """ไม่เขียนทับร่างเดิมที่อาจแก้ไว้แล้ว"""
    base = path = f"{REVIEW_DIR}/{name}"
    i = 2
    while os.path.isdir(path) and os.listdir(path):
        path = f"{base}_{i}"
        i += 1
    os.makedirs(path, exist_ok=True)
    return path


def draft_from_scan(scan):
    answers = dict(blue=scan["blue"], red=scan["red"], winner=scan["winner"] or "", duration="",
                   draft_mode=scan["draft_mode"],
                   heroes={k: [s["hero"] for s in scan["slots"][k]] for k in r.SLOT_KEYS},
                   roles={k: [s.get("role", "") for s in scan["slots"][k]] for k in r.SLOT_KEYS})
    return r.build_match(scan, answers)


def uri(img, quality=85):
    data = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])[1]
    return "data:image/jpeg;base64," + base64.b64encode(data).decode()


def boxed(scan):
    img = scan["img"].copy()
    for key in r.SLOT_KEYS:
        for s in scan["slots"][key]:
            x1, y1, x2, y2 = s["box"]
            cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 255), 3)
            cv2.putText(img, str(s["order"]), (x1 + 4, y1 + 30), 0, 1, (0, 0, 0), 6)
            cv2.putText(img, str(s["order"]), (x1 + 4, y1 + 30), 0, 1, (0, 255, 255), 2)
    return cv2.resize(img, (960, 540))


def match_section(n, scan, draft, errors, confirm):
    e = html.escape
    out = [f'<h3 id="m{n}">#{n:02d} {e(draft["team1"])} vs {e(draft["team2"])} เกม {draft["game"]}</h3>',
           f'<p>blue <b>{e(draft["blue_side"] or "?")}</b> / red <b>{e(draft["red_side"] or "?")}</b>'
           f' | ชนะ <b>{e(draft["winner"] or "?")}</b> | week {e(draft["week"] or "-")} | day {e(draft["day"] or "-")}'
           f' | {e(draft["draft_mode"])} | template <b>{e(scan["layout"])}</b><br>{e(draft["source_image"])}</p>']
    notes = scan["warnings"] + errors + confirm
    if notes:
        out.append('<ul class="warn">' + "".join(f"<li>{e(x)}</li>" for x in notes) + "</ul>")
    out.append(f'<img class="full" src="{uri(boxed(scan), 80)}">')
    for key in r.SLOT_KEYS:
        out.append(f"<table><tr><th>{key}</th>")
        for s, x in zip(scan["slots"][key], draft[key]):
            cls = "low" if s["score"] < r.MATCH_THRESHOLD else ""
            role = f'<br>{e(x["role"])}' if "role" in x else ""
            out.append(f'<td class="{cls}">{x["order"]}<img src="{uri(cv2.resize(s["crop"], (96, 96)))}">'
                       f'<b>{e(x["hero"])}</b><br>{s["score"]:.2f}{role}</td>')
        out.append("</tr></table>")
    return "\n".join(out)


def write_review(path, title, rows, sections, others, failed):
    e = html.escape
    out = ['<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
           f"<title>{e(title)}</title><style>body{{font-family:sans-serif;margin:16px;max-width:1280px}}"
           "img.full{width:100%;max-width:960px}h3{margin-top:36px;border-top:3px solid #555;padding-top:10px}"
           "table{border-collapse:collapse;margin:6px 0}td,th{border:1px solid #bbb;padding:3px 6px;font-size:13px;"
           "text-align:center;vertical-align:top}th{min-width:80px}td{width:110px}"
           "td img{width:64px;height:64px;display:block;margin:auto}.low{background:#ffe08a}.warn{color:#a40000}</style>",
           f"<h1>ร่าง {e(title)}: {len(sections)} แมตช์ (ยังไม่บันทึก)</h1>",
           f'<p><span class="low">&nbsp;เหลือง&nbsp;</span> คะแนนต่ำกว่า {r.MATCH_THRESHOLD} ต้องตรวจ</p>',
           "<table><tr><th>#</th><th>คู่</th><th>เกม</th><th>blue</th><th>red</th><th>ชนะ</th><th>ช่องที่ต้องตรวจ</th></tr>"]
    out += rows
    out.append("</table>")
    if failed:
        out.append('<h2 class="warn">อ่านไม่สำเร็จ</h2><ul>'
                   + "".join(f"<li>{e(p)}: {e(m)}</li>" for p, m in failed) + "</ul>")
    out += sections
    if others:
        out.append("<h2>ภาพอื่นในโฟลเดอร์ (ชื่อไม่ตรงรูปแบบ เช่น ภาพสรุปผล)</h2>")
        for p in others:
            img = r.imread(p)
            if img is None:
                continue
            if img.shape[1] > 960:
                img = cv2.resize(img, (960, img.shape[0] * 960 // img.shape[1]))
            out.append(f'<p>{e(p)}</p><img style="max-width:100%" src="{uri(img)}">')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="สร้างร่างและหน้า review ของภาพดราฟ")
    parser.add_argument("folder", nargs="?", help="โฟลเดอร์ภาพใน Source")
    parser.add_argument("--layout", choices=["auto"] + list(r.LAYOUTS), help="template ของหน้าดราฟ")
    parser.add_argument("--name", help=f"ชื่อโฟลเดอร์ผลลัพธ์ใน {REVIEW_DIR}")
    args = parser.parse_args()

    if args.folder:
        folder = os.path.abspath(args.folder)
    os.chdir(ROOT)
    if not args.folder:
        folder = input(f"โฟลเดอร์ภาพ (อยู่ใน {r.SOURCE_DIR}): ")
    folder = source_path(folder)
    layout = args.layout or ask_layout()
    r.choose_layout = _auto_layout if layout == "auto" else (lambda path: layout)

    images = r.pending_images(folder)
    others = sorted(
        (f"{root}/{f}".replace("\\", "/") for root, _, files in os.walk(folder) for f in files
         if f.lower().endswith((".png", ".jpg", ".jpeg")) and not r.FILE_PATTERN.match(f)),
        key=r.natural_key)
    if others:
        print(f"ภาพที่ชื่อไม่ตรงรูปแบบ {len(others)} ภาพ (ไม่สแกน แต่แสดงท้ายหน้า review)")
    if not images and not others:
        sys.exit("ไม่มีภาพที่รอสแกนในโฟลเดอร์นี้")

    out_dir = new_folder(args.name or os.path.basename(folder))
    lib = r.Library()
    rows, sections, failed = [], [], []
    for n, path in enumerate(images):
        print(f"[{n + 1}/{len(images)}] {path}", flush=True)
        try:
            scan = r.scan_image(path, lib)
            draft = draft_from_scan(scan)
            errors, confirm = r.validate(draft, lib)
            section = match_section(n, scan, draft, errors, confirm)
        except Exception as error:  # ภาพเดียวเสียไม่ควรทำให้ทั้งชุดหยุด
            failed.append((path, str(error)))
            print("   อ่านไม่สำเร็จ:", error)
            continue
        r.write_json(f"{out_dir}/{n:02d}.json", draft)
        low = sum(s["score"] < r.MATCH_THRESHOLD for k in r.SLOT_KEYS for s in scan["slots"][k])
        cells = [draft["team1"] + " vs " + draft["team2"], draft["game"], draft["blue_side"],
                 draft["red_side"], draft["winner"] or "?", low]
        rows.append(f'<tr><td><a href="#m{n}">#{n:02d}</a></td>'
                    + "".join(f"<td>{html.escape(str(c))}</td>" for c in cells) + "</tr>")
        sections.append(section)

    write_review(f"{out_dir}/review.html", os.path.basename(out_dir), rows, sections, others, failed)
    print(f"\nเสร็จ {len(sections)} แมตช์ ไม่สำเร็จ {len(failed)}")
    print(f"เปิดดู: {out_dir}/review.html")


if __name__ == "__main__":
    main()

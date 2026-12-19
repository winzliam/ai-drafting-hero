"""Build deploy/ : only the files the web app needs at run time (for Render / GitHub).

    python make_deploy.py

Run it again after any change to the app, the model or the data: deploy/ is rebuilt from the
real project (Data/ and app/ stay the source of truth). deploy/.git is kept, so the folder can
be its own git repository.
"""
import re
import shutil
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'deploy'
APP, DATA = ROOT / 'app', ROOT / 'Data'


def copy(src, rel=None):
    dst = OUT / (rel or src.relative_to(ROOT))
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst


def main():
    # clear the old build, keep the git repository
    OUT.mkdir(exist_ok=True)
    for p in OUT.iterdir():
        if p.name == '.git':
            continue
        shutil.rmtree(p) if p.is_dir() else p.unlink()

    # code
    for f in ('main.py', 'recommender.py', 'analyze.py', 'reasons.py'):
        copy(APP / 'backend' / f)
    for f in ('features.py', 'draft_eval.py'):
        copy(APP / 'ml' / f)
    for f in ('knowledge.py', 'search.py', 'ask.py', 'hero_names_th.json', 'doc_vectors.npz'):   # ask page (RAG)
        copy(APP / 'rag' / f)
    for f in (APP / 'frontend').iterdir():
        if f.is_file():
            copy(f)

    # model in use + draft evaluator + database
    ver = (APP / 'models' / 'current.txt').read_text(encoding='utf-8').strip()
    copy(APP / 'models' / 'current.txt')
    copy(APP / 'models' / 'draft_eval.json')
    for f in (APP / 'models' / ver).iterdir():
        copy(f)
    copy(APP / 'database' / 'drafting.db')

    # data the server reads
    copy(DATA / 'hero_lane_tabs.json')
    for f in (DATA / 'hero_icons').glob('*.png'):
        copy(f)
    con = sqlite3.connect(APP / 'database' / 'drafting.db')
    heroes = [r[0] for r in con.execute('SELECT name FROM heroes')]
    teams = {r[0] for r in con.execute('SELECT blue_team FROM matches UNION SELECT red_team FROM matches')}
    con.close()
    fallback = []
    for h in heroes:   # heroes without a square icon use their first dataset picture (same rule as main.py)
        if (DATA / 'hero_icons' / (re.sub(r'[^A-Za-z0-9()]', '_', h) + '.png')).exists():
            continue
        for name in (h, h.replace("'", '_')):
            p = DATA / 'hero_dataset_picture' / name / '1.png'
            if p.exists():
                copy(p); fallback.append(h); break
    for t in sorted(teams):   # team logos: only 1.png is used
        p = DATA / 'teams_dataset_picture' / t / '1.png'
        if p.exists():
            copy(p)

    # hosting files
    (OUT / 'requirements.txt').write_text(
        '# run-time only (scikit-learn is needed for training, not for the web app)\n'
        'numpy==2.5.1\nlightgbm==4.7.0\nfastapi==0.166.0\npydantic==2.14.4\nuvicorn==0.52.2\n', encoding='utf-8')
    (OUT / '.python-version').write_text('3.13\n', encoding='utf-8')
    (OUT / '.gitattributes').write_text('* text=auto eol=lf\n*.png binary\n*.db binary\n*.npz binary\n', encoding='utf-8')   # same line endings on Windows and Linux
    (OUT / '.gitignore').write_text('__pycache__/\n*.pyc\n*.log\n.env\n', encoding='utf-8')
    (OUT / 'render.yaml').write_text(
        'services:\n'
        '  - type: web\n'
        '    name: draftvictory\n'
        '    runtime: python\n'
        '    plan: free\n'
        '    buildCommand: pip install -r requirements.txt\n'
        '    startCommand: python app/backend/main.py\n'
        '    envVars:\n'
        '      - key: HOST\n'
        '        value: 0.0.0.0\n'
        '      - key: DRAFTHERO_PUBLIC\n'
        '        value: "1"\n'
        '      - key: GEMINI_API_KEY\n'   # set by hand in the Render dashboard, never in git
        '        sync: false\n', encoding='utf-8')
    (OUT / 'README.md').write_text(
        '# DraftVictory\n\nเครื่องมือช่วยดราฟต์ RoV\n\n'
        'รันในเครื่อง: `pip install -r requirements.txt` แล้ว `python app/backend/main.py` → http://127.0.0.1:8000\n\n'
        'โฟลเดอร์นี้สร้างอัตโนมัติด้วย make_deploy.py อย่าแก้ไฟล์ในนี้ตรง ๆ\n', encoding='utf-8')

    files = [p for p in OUT.rglob('*') if p.is_file() and '.git' not in p.relative_to(OUT).parts]
    size = sum(p.stat().st_size for p in files)
    print(f'model {ver} | {len(files)} files | {size / 1e6:.1f} MB | hero picture fallback: {fallback or "none"}')


if __name__ == '__main__':
    main()

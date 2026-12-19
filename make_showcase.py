"""Build showcase/ : the PUBLIC GitHub repository (code only, for the resume).

    python make_showcase.py

No match data, no database, no trained models and no game images go in here: those stay private
(they are in deploy/, the private repository Render uses). showcase/.git is kept between runs.
Edit the public README in docs/README_public.md, not in showcase/.
"""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'showcase'
APP = ROOT / 'app'

FILES = [
    'rov_scan.py', 'make_review.py', 'make_deploy.py', 'make_showcase.py',
    'app/database/schema.sql', 'app/database/build_db.py',
    'app/ml/features.py', 'app/ml/train.py', 'app/ml/draft_eval.py', 'app/ml/train_draft_eval.py',
    'app/backend/main.py', 'app/backend/recommender.py', 'app/backend/analyze.py', 'app/backend/reasons.py',
    'app/backend/test_api.py',
    'app/rag/knowledge.py', 'app/rag/search.py', 'app/rag/ask.py', 'app/rag/eval.py',
    'app/rag/test_search.py', 'app/rag/test_ask.py', 'app/rag/hero_names_th.json',
    'app/frontend/index.html', 'app/frontend/app.js', 'app/frontend/style.css',
]
SCREENSHOTS = ROOT / 'docs' / 'screenshots'

LICENSE = """MIT License

Copyright (c) 2026 Nopparuj Kartudom

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

GITIGNORE = """# private: match data, database, trained models, game images
Data/
Source/
app/database/*.db
app/models/
app/rag/*.npz
app/rag/eval_results*.json
.env
__pycache__/
*.pyc
*.log
"""

REQUIREMENTS = """# web app
numpy==2.5.1
lightgbm==4.7.0
fastapi==0.166.0
pydantic==2.14.4
uvicorn==0.52.2
# training
scikit-learn==1.9.1
scipy==1.18.0
# screenshot scanner
opencv-python==5.0.0
"""


def main():
    OUT.mkdir(exist_ok=True)
    for p in OUT.iterdir():   # clear the old build, keep the git repository
        if p.name == '.git':
            continue
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    for rel in FILES:
        dst = OUT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)
    shots = OUT / 'docs' / 'screenshots'
    shots.mkdir(parents=True)
    for f in SCREENSHOTS.glob('*.png'):
        shutil.copy2(f, shots / f.name)
    shutil.copy2(ROOT / 'docs' / 'README_public.md', OUT / 'README.md')
    (OUT / 'LICENSE').write_text(LICENSE, encoding='utf-8')
    (OUT / '.gitattributes').write_text('* text=auto eol=lf\n*.png binary\n*.db binary\n', encoding='utf-8')   # same line endings on Windows and Linux
    (OUT / '.gitignore').write_text(GITIGNORE, encoding='utf-8')
    (OUT / 'requirements.txt').write_text(REQUIREMENTS, encoding='utf-8')

    # safety net: nothing private may slip in
    bad = [p for p in OUT.rglob('*') if p.is_file() and '.git' not in p.relative_to(OUT).parts
           and (p.suffix in ('.db', '.json', '.csv', '.ipynb', '.npz') or p.name.endswith('_model.txt')
                or p.name == '.env')
           and p.name != 'hero_names_th.json']   # Thai spellings of hero names, written by hand
    if bad:
        raise SystemExit(f'private-looking files in showcase/: {bad}')
    files = [p for p in OUT.rglob('*') if p.is_file() and '.git' not in p.relative_to(OUT).parts]
    print(f'{len(files)} files | {sum(p.stat().st_size for p in files) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()

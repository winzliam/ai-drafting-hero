# DraftVictory: AI draft assistant for RoV

DraftVictory helps players plan the hero draft (bans and picks) in **RoV / Arena of Valor**, a 5v5 mobile MOBA.
It learns from professional matches and ranks every hero for the next ban or pick, then explains its choices in plain Thai.
It also has an AI chatbot (RAG with Gemini) that answers questions about patches, heroes and match statistics, using only the project's own data and showing its sources.

**Live demo:** [draftvictory.onrender.com](https://draftvictory.onrender.com) · the interface is in Thai · free hosting: the first visit after a quiet period can take about a minute to wake the server

The live demo runs this same code, together with the private match data and trained models (see [Running it](#running-it)).

![Home](docs/screenshots/home.png?v=2)

## Features

**Live draft (ดราฟต์แข่ง)**
- Draft against an AI that plays like a pro team (or a chosen pro team's style), or against a friend on the same screen
- Bo1 to Bo7 series with Global Ban Pick rules: heroes a team has used are locked for the rest of the series
- Tournament-style turn timer, undo / redo, optional AI hints showing the top 5 heroes for every slot
- Short draft evaluation at the end of each game, plus a series summary

**Draft analysis (วิเคราะห์ดราฟต์)**
- Enter the draft of a real, finished game. The analysis uses the meta of the patch that was live on the match date
- Strengths, risks and concrete fixes for both teams ("slot 8: try X instead of Y (Jungle) because ...")
- Rank of every actual pick and ban in the model's list at that moment
- Series overview across all games

**Ask AI (ถาม-ตอบ AI)**
- Ask in Thai (or English hero names) about patches, heroes, partners, counters, or pick, ban and win rates, and get a short answer with numbered sources
- Retrieval-augmented generation (RAG): the answer may only use documents built from the match database and patch notes. If they do not cover the question, it says so instead of guessing
- Understands Thai spellings and typos of hero names; when a name is unclear it offers buttons to choose the hero

**Also:** history of finished series (stored in the browser), dark mode, phone layout.

| Live draft with AI hints | Draft analysis |
|---|---|
| ![Live draft](docs/screenshots/live-draft.png) | ![Analysis](docs/screenshots/analysis.png) |

| Series summary | Phone |
|---|---|
| ![Series summary](docs/screenshots/series-summary.png) | ![Phone](docs/screenshots/mobile.png) |

| Ask AI |
|---|
| ![Ask AI](docs/screenshots/ask.png) |

## How it works

```
draft screenshots ──► rov_scan.py (OpenCV) ──► reviewed match JSON ──► build_db.py ──► SQLite
                                                                                      │
              browser (HTML/CSS/JS) ◄──► FastAPI ◄── recommender + analysis ◄── LightGBM models
```

1. **Data collection.** `rov_scan.py` reads draft screenshots from tournament broadcasts. It finds each ban and pick slot for the broadcast layout, matches the hero portraits with OpenCV template matching, guesses lanes from past games and flags low-confidence slots. `make_review.py` builds an HTML page to check a batch by hand before it is saved.
2. **Database.** `app/database/build_db.py` turns the reviewed files (matches, heroes, patch notes, hand-made hero tags) into one SQLite database.
3. **Features.** `app/ml/features.py` builds 151 features for each (draft state, candidate hero) pair. They cover hero pick, ban and win rates over time and in the current patch, lane fit, recent buffs and nerfs, hero-pair synergy, head-to-head matchups, the team's style, heroes already used in the series, and tag-based counters (e.g. a hero that deflects projectiles against projectile-heavy picks). In training, every statistic uses only matches played before that game, so there is no look-ahead leakage.
4. **Ranking models.** Two LightGBM **LambdaRank** models (pick and ban) rank all available heroes for the next slot. At run time the ranking can lean towards the current patch meta, and a few hand-written draft rules adjust it (for example, a hero that needs a tank roamer next to it).
5. **Draft evaluation.** A small regularised logistic model compares the two finished drafts and estimates which side drafted better.
6. **Analysis.** `app/backend/analyze.py` replays the draft slot by slot and lists strengths, risks and lane-aware alternative heroes for each side.
7. **Ask AI (RAG).** `app/rag/` answers questions from the same database:
   - `knowledge.py` turns the database into about 700 short Thai documents (hero profiles, patch changes, pick/ban/win statistics, partners, matchups, rankings). Lane-specific matchup documents are built on demand.
   - `search.py` finds the documents on the server: rules read the hero names (Thai spellings, typos), lanes and intent, then BM25 over character trigrams ranks the documents. Only when the rules cannot read a question does it fall back to embeddings (`gemini-embedding-2`, vectors computed once and stored with the app).
   - `ask.py` sends only the question and the top documents to an LLM (`gemini-3.5-flash-lite`, Gemini API) with a strict prompt: answer only from the documents and cite them. The code then checks the answer: every number must appear in a cited document and belong to the right hero, every hero named must be in the sources, and the sources must exist. A failed check gets one retry with a correction note; otherwise the answer is shown as unverified.
   - Limits keep it inside the free tier: 15 questions per visitor and 300 for the whole site per day. Questions are not stored.

## Results

Trained on **1,177 games** from 2026 (Thai pro league and international pro events, plus semi-pro and streamer tournaments) across 17 patches.
The test set is a separate **international tournament (58 games)** held out from training.

**Pick model:** how often the hero actually picked was in the model's top N

| | Top 1 | Top 5 | Top 10 |
|---|---|---|---|
| **DraftVictory** | **17.8%** | **53.3%** | **72.4%** |
| Most-picked heroes for the lanes still open | 11.6% | 34.1% | 55.0% |
| Most-picked heroes recently | 10.2% | 20.7% | 30.9% |
| Random | 1.2% | 5.5% | 10.3% |

**Ban model:** how often the hero actually banned was in the model's top N

| | Top 1 | Top 5 | Top 10 |
|---|---|---|---|
| **DraftVictory** | **30.0%** | **67.0%** | **81.2%** |
| Most-banned heroes recently | 22.0% | 51.3% | 68.3% |
| Random | 0.6% | 3.9% | 9.1% |

The "lanes still open" baseline ranks heroes by recent pick rate, weighted by how often they play the lanes the team has not filled yet, and skips heroes the team already used in the series. Ties are broken at random. Like the model, it is given the lanes of earlier picks as they were finally played.

About 120 heroes are available, so a top-5 hit rate of over 50% means the actual choice is usually among the first few suggestions.

**Draft evaluation:** on later games it had not seen (walk-forward), the side it rated higher won **55.9%** of 456 games. The draft is only one of many factors in a match, and the app says so next to every evaluation.

**Ask AI:** 40 test questions with answer keys (`app/rag/eval.py`), written separately from the 16 questions used for tuning and not seen during tuning. On the first run on the test set, Gemini 3.5 Flash-Lite answered **35 of 40** correctly when checked by hand (Gemini 3.1 Flash-Lite: 34 of 40). The questions include traps: heroes or patches that are not in the data, off-topic questions and prompts asking for a made-up number, where the right answer is "no data".

## Tech stack

- **Backend:** Python, FastAPI, Uvicorn, SQLite
- **Machine learning:** LightGBM (LambdaRank), NumPy, scikit-learn and SciPy for training
- **RAG:** Gemini API (gemini-3.5-flash-lite for answers, gemini-embedding-2 for embeddings), BM25 written from scratch, no vector database
- **Data collection:** OpenCV
- **Frontend:** plain HTML, CSS and JavaScript (no framework, no build step), responsive layout and dark mode
- **Hosting:** Render (free web service)

## Project structure

```
rov_scan.py, make_review.py   screenshot scanner and review page
make_deploy.py                builds the folder that is deployed (run-time files only)
app/
├─ database/   schema.sql, build_db.py
├─ ml/         features.py, train.py, draft_eval.py, train_draft_eval.py
├─ backend/    main.py (API + static files), recommender.py, analyze.py, reasons.py, test_api.py
├─ rag/        knowledge.py, search.py, ask.py, eval.py, test_search.py, test_ask.py
└─ frontend/   index.html, app.js, style.css
```

## Running it

The match data, the trained models and the hero images are **not included** in this repository. The data was collected and reviewed by hand, and the images belong to the game's publisher. The code is here to read; to run it you need your own data in the same format:

```
pip install -r requirements.txt
python app/database/build_db.py            # Data/ -> app/database/drafting.db
python app/ml/train.py --feature-set v2x   # trains the pick and ban models
python app/ml/train_draft_eval.py          # trains the draft evaluator
python app/rag/ask.py --embed              # Ask AI: document vectors (needs GEMINI_API_KEY)
python app/backend/main.py                 # http://127.0.0.1:8000
```

Ask AI needs a Gemini API key in the environment variable `GEMINI_API_KEY` (or in a `.env` file, which is not committed). Without it the rest of the app works and the ask page says it is not available.

Or try the live demo.

## Disclaimer

DraftVictory is an independent fan project. It is not affiliated with or endorsed by the developers or publishers of RoV / Arena of Valor. Hero names, images and other game assets belong to their owners.

## License

Code: [MIT](LICENSE) © 2026 Nopparuj Kartudom

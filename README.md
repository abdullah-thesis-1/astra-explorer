---
title: ASTRA Explorer
emoji: 🌳
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
short_description: Tree-based reasoning over complex tables (ASTRA thesis demo)
---

# ASTRA Explorer

Interactive website for the ASTRA reproduction thesis: replay 4,582 answered questions step by step, explore results, compare ASTRA with direct prompting, and ask new questions live.

## Folder layout (on your PC: `D:\astra-explorer`)

```
astra-explorer/
  tools/export_db.py        packs D:\ASTRA-repro results into data/astra.db (run once, free)
  backend/app/              FastAPI server (API at /api, docs at /docs)
    main.py                 routes
    db.py                   read-only queries on data/astra.db
    query_types.py          rule-based query-type classifier (20 types, English + Chinese)
  frontend/                 React website (next stage)
  data/astra.db             created by the export step
  scripts/                  double-click helpers (.bat)
```

## Stage 1–2: run on your PC

```
conda activate D:\envs\astra
cd /d D:\astra-explorer
scripts\0_install.bat          (once: installs fastapi + uvicorn)
scripts\1_export_data.bat      (builds data\astra.db from D:\ASTRA-repro)
scripts\2_start_backend.bat    (starts the API)
```

Open http://localhost:8000/docs and try `GET /api/health`, `/api/runs`, `/api/questions`, `/api/questions/{uid}`.

## Stage 3: the website

Install Node.js LTS (nodejs.org) once, then:

```
scripts\3_install_frontend.bat     (once: downloads React, D3, Vite)
scripts\2_start_backend.bat        (window 1: the API)
scripts\4_start_website.bat        (window 2: the website at http://localhost:5173)
```

Pages built so far: Home, Ask (replay with 8 animated steps, table ↔ tree, hierarchy / radial / chart views), Explorer,
Query types, Results, Datasets. The rest are designed and come next.

## API (stage 2)

| Endpoint | What it returns |
|---|---|
| `GET /api/health` | counts of questions, runs, trees; export time |
| `GET /api/runs?main_only=true` | every experiment run with accuracies |
| `GET /api/datasets` | questions and tables per dataset |
| `GET /api/query-types?run=` | the 20 query types, counts and accuracy per type |
| `GET /api/classify?q=` | query type of any question |
| `GET /api/questions?dataset=&run=&query_type=&outcome=&q=&page=` | filtered list for the Explorer |
| `GET /api/questions/random?dataset=` | a random question id |
| `GET /api/questions/{uid}?run=` | everything for one replay: question, table, tree, answers, code, all runs |
| `GET /api/docs/{name}` | stats_report.md, size_analysis.md, table2_gpt-5.md |

API keys are never stored in this project. Live mode (later stage) reads them from environment variables / Hugging Face Space secrets.

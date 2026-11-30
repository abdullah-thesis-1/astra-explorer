# Stage 6: put ASTRA Explorer online (free)

How it fits together:

    your laptop --git push--> GitHub --GitHub Actions: build + test + deploy--> Hugging Face Space (Docker) --> public website

* **Docker** (`Dockerfile`): one container holds the website, the API, the database and the ASTRA code.
* **GitHub Actions** (`.github/workflows/deploy.yml`): on every push it builds the website, starts the
  API and checks it answers, builds the Docker image, then uploads everything to the Space.
* **Hugging Face Space**: free hosting (2 CPU, 16 GB RAM). It sleeps after 48 h without visitors and
  wakes up on the next visit (about 1 minute).

Secrets: your API key goes ONLY into the Space's "Secrets". The HF token goes ONLY into GitHub's
"Secrets". Neither is ever in a file, in git, or in chat. `.env` is excluded by `.gitignore`.

Live mode on the public site is capped at 30 questions and $0.50 per day (change in the Space's
Variables: `LIVE_DAILY_LIMIT`, `LIVE_DAILY_BUDGET_USD`). Without a key, the site still works
fully in replay mode, and the Live page says live mode is off.

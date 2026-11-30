# Stage 6: put ASTRA Explorer online (free, on Render)

    laptop --git push--> GitHub --Actions: build + test + Docker build--> Render (Auto-Deploy after CI passes) --> public website

* Docker (`Dockerfile`): one container = website + API + database + ASTRA code.
* GitHub Actions (`.github/workflows/deploy.yml`): builds and tests on every push.
* Render: free web service (512 MB, no card). Sleeps after 15 min idle, wakes in about 1 min.

Secrets: the API key goes ONLY into Render -> Environment. Never into files, git or chat.
Live mode on the public site: 30 questions / $0.50 per day (env vars LIVE_DAILY_LIMIT, LIVE_DAILY_BUDGET_USD).

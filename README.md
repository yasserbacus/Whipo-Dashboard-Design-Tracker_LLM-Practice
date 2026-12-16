# WHIPO Design Audit

A read-only tool that pulls a Figma design file, compares each web page with its app counterpart (Seeker Web ↔ App Seeker, Provider Web ↔ App Provider), and shows missing screens, copy and component differences, rule violations, client comments and designer changes on a dashboard. It runs on your own computer, or as a Docker container on AWS EC2 behind a password login, deployed by GitHub Actions on every push to `main`; it only sends GET requests to Figma and never writes to the file. Dashboard tabs, configuration, rules and deployment are covered in [docs/guide.md](docs/guide.md).

## Stack

- **Languages:** Python, JavaScript, HTML, CSS
- **Models:** self-hosted Ollama (qwen2.5:3b-instruct), optional and local only (switched off on the server)
- **Websites accessed:** Figma REST API (api.figma.com, read-only: file, nodes, comments, versions)
- **Tools:** Figma REST API, Ollama HTTP API, JSON API for the dashboard; for deployment GitHub Actions, Docker, Amazon ECR, Amazon EC2 (Amazon Linux 2023) and an SSH tunnel for access
- **AI frameworks:** raw LLM calls to Ollama `/api/chat` with JSON-schema structured output
- **Virtual environment:** none locally (standard library only); Docker on AWS (`python:3.12-slim` from AWS's public mirror)

## Top Dependencies

Standard library only; there is nothing to `pip install`. The deploy uses GitHub Actions from the marketplace.

- urllib.request (Figma and Ollama HTTP calls)
- json (Figma payloads, reports, LLM answers)
- gzip (compressed snapshots and archived reports)
- tomllib (config and design rules)
- http.server (dashboard server, API and password login)
- threading (background audit runs while serving)
- difflib (word-level web vs app copy diffs)
- re (rules, patterns and text normalisation)
- unittest (end-to-end and server tests on a synthetic Figma file)
- aws-actions/configure-aws-credentials, aws-actions/amazon-ecr-login, appleboy/ssh-action (deploy: AWS login, image upload to ECR, install on EC2 over SSH)

## Project Hierarchy

```
Whipo-Dashboard-Design-Tracker_with_Ollama_Qwen/
├── .dockerignore
├── .github/
│   └── workflows/
│       └── deploy.yml
├── .gitignore
├── .vscode/
│   └── settings.json
├── README.md
├── Dockerfile
├── config.example.toml
├── run_audit.bat
├── start_dashboard.bat
├── dashboard/
│   ├── app.js
│   ├── index.html
│   └── styles.css
├── docs/
│   └── guide.md
├── rules/
│   └── design_rules.example.toml
├── tests/
│   ├── fixtures.py
│   ├── test_audit.py
│   └── test_server.py
└── whipo_audit/
    ├── __init__.py
    ├── __main__.py
    ├── changes.py
    ├── comments.py
    ├── config.py
    ├── extract.py
    ├── figma_client.py
    ├── llm.py
    ├── pairing.py
    ├── pipeline.py
    ├── prompts.py
    ├── report.py
    ├── server.py
    ├── store.py
    ├── util.py
    └── checks/
        ├── __init__.py
        ├── consistency.py
        ├── pairs.py
        ├── quality.py
        └── rules.py
```

## Modules

| Module | Description | Calls |
|---|---|---|
| `whipo_audit/__main__.py` | Command line: `run`, `serve` (`--host` to listen beyond this computer), `watch`, `baseline` and `check` (config, token, file access, Ollama) | `config.py`, `pipeline.py`, `server.py`, `figma_client.py` |
| `whipo_audit/config.py` | Loads `config.toml`, the design rules file and `.env` into a `Config` dict with dotted lookups | None |
| `whipo_audit/figma_client.py` | Read-only Figma REST client (GET only) with rate-limit waits and `RateLimited` / `FigmaError` errors | None |
| `whipo_audit/pipeline.py` | One audit run: version check, fetch or reuse the snapshot (whole pages or section batches), change tracking, checks, LLM step and report; also `baseline` | `figma_client.py`, `extract.py`, `store.py`, `changes.py`, `checks/`, `comments.py`, `llm.py`, `report.py`, `util.py` |
| `whipo_audit/extract.py` | Turns raw Figma node JSON into compact pages, sections and frames (texts, instances, colours, sizes) and builds the structure index | `util.py` |
| `whipo_audit/pairing.py` | Groups web and app sections by topic (many-to-many, with overrides) and pairs frames inside each group | `util.py` |
| `whipo_audit/checks/__init__.py` | Shared check context (`Ctx`), category labels and `make_finding` | `util.py` |
| `whipo_audit/checks/pairs.py` | Web ↔ app comparison: coverage, copy, content, placement, components, style, flow order and which side is newer | `checks/__init__.py`, `pairing.py`, `util.py` |
| `whipo_audit/checks/consistency.py` | The same element built differently across sections of one platform, and old vs updated component versions | `checks/__init__.py`, `util.py` |
| `whipo_audit/checks/rules.py` | Applies the design rules file: terms, spelling variants, adoption patterns and sentence case | `checks/__init__.py`, `util.py` |
| `whipo_audit/checks/quality.py` | Polish checks: hard-coded tokens, unstyled text, contrast, touch targets, layer names and frame sizes | `checks/__init__.py`, `util.py` |
| `whipo_audit/comments.py` | Builds comment threads, their location and who is waiting on whom; `Roster` maps authors to roles and developers | `util.py` |
| `whipo_audit/changes.py` | Diffs two snapshots per frame, attributes changes to version authors and keeps frame history | `comments.py`, `util.py` |
| `whipo_audit/llm.py` | Optional Ollama client: rephrases open comment threads and judges whether web/app wording means the same; cached, time-boxed, unloads the model | None |
| `whipo_audit/report.py` | Assembles the dashboard report: findings, pairs, comments, changes, triage and summary | `checks/__init__.py`, `util.py` |
| `whipo_audit/store.py` | Local storage in `data/`: gzip snapshots, report archive, run state and triage notes | `util.py` |
| `whipo_audit/prompts.py` | Builds a ready-to-paste fix prompt for any finding or open comment thread from the report data | `util.py` |
| `whipo_audit/server.py` | Dashboard server with the JSON API (`/api/report`, `/api/status`, `/api/runs`, `/api/prompt`, `/api/run`, `/api/triage`), `/healthz`, auto-runs, and a password login with lockout once `DASHBOARD_PASSWORD` is set (required to listen beyond 127.0.0.1) | `config.py`, `pipeline.py`, `prompts.py`, `store.py` |
| `whipo_audit/util.py` | Shared helpers: text normalisation, name similarity, copy diff kinds, colours, dates and ids | None |
| `dashboard/` | Plain HTML/CSS/JS dashboard with list and preview panes, side-by-side diffs and triage buttons | `server.py` (HTTP API) |
| `tests/` | Synthetic Figma payloads (`FakeClient`), end-to-end tests on the example config and rules, and server tests for login, health check and host checks | `config.py`, `pipeline.py`, `pairing.py`, `prompts.py`, `server.py`, `store.py`, `util.py` |
| `run_audit.bat`, `start_dashboard.bat` | Windows shortcuts for one run, or the dashboard with an audit every 30 minutes | `__main__.py` |
| `Dockerfile` | Python 3.12 slim image (from AWS's public mirror, as Docker Hub throttles CI runners) with only `whipo_audit/` and `dashboard/`, a non-root user and a `/healthz` health check; starts `serve --host 0.0.0.0 --auto 30` | `__main__.py` |
| `.github/workflows/deploy.yml` | On push to `main`: runs the tests, checks the server secrets decode (logging lengths only), builds the image and pushes it to ECR under the commit tag, opens SSH for the runner only, then on EC2 adds swap if missing, writes `.env`, `config.toml` and the rules from secrets, restarts the container on `127.0.0.1:8765` keeping `data/`, and waits for `/healthz` | `Dockerfile`, `tests/` |

## Setup

- **Prerequisites:** Python 3.11+ (for `tomllib`), a Figma personal access token with read access to File content, Comments and Version history; optional: Ollama with `qwen2.5:3b-instruct`. To deploy: an AWS account with an ECR repository named `whipo-audit`, an x86 EC2 instance with Docker and the AWS CLI, and an IAM user allowed to push to that repository
- **Environment variables:** put these in a `.env` file in the project folder (it is git-ignored)
  - `FIGMA_TOKEN`: your Figma personal access token
  - `DASHBOARD_PASSWORD`: optional locally; required on a server. Turns on the dashboard login and allows `--host` beyond 127.0.0.1
- **GitHub Actions secrets (deploy):** `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `AWS_ACCOUNT_ID`, `EC2_HOST`, `EC2_USERNAME`, `EC2_SSH_KEY`, `EC2_SECURITY_GROUP_ID`, plus `WHIPO_ENV_B64`, `WHIPO_CONFIG_B64` and `WHIPO_RULES_B64`: the server's `.env`, `config.toml` (with `[llm] enabled = false`) and rules, base64-encoded
- **Local files:** `config.toml` (your Figma file key, page ids and team) and `rules/design_rules.toml` (your design rules) are git-ignored; create them from the example files
- **Install:**

```bash
git clone https://github.com/yasserbacus/Whipo-Dashboard-Design-Tracker_with_Ollama_Qwen.git
cd Whipo-Dashboard-Design-Tracker_with_Ollama_Qwen
cp config.example.toml config.toml
cp rules/design_rules.example.toml rules/design_rules.toml
echo "FIGMA_TOKEN=<your token>" > .env
# optional local LLM
ollama pull qwen2.5:3b-instruct
python -m whipo_audit check
# deploy, once: the server's private files as GitHub secrets
b64() { python -c "import base64,sys; print(base64.b64encode(open(sys.argv[1],'rb').read()).decode())" "$1"; }
b64 <server .env>           | gh secret set WHIPO_ENV_B64    -R <owner>/<repo>
b64 <server config.toml>    | gh secret set WHIPO_CONFIG_B64 -R <owner>/<repo>
b64 rules/design_rules.toml | gh secret set WHIPO_RULES_B64  -R <owner>/<repo>
```

## Project Flow

**To run the project:**

```bash
python -m whipo_audit run                      # one audit
python -m whipo_audit serve --open --auto 30   # dashboard at http://127.0.0.1:8765, audit every 30 min
python -m unittest discover -s tests           # tests
git push origin main                           # deploy: GitHub Actions tests, builds and installs it on EC2
ssh -i <key.pem> -L 8765:127.0.0.1:8765 <user>@<server-ip>   # private line to the server; keep it open
# then open http://127.0.0.1:8765 and log in with any username and DASHBOARD_PASSWORD
```

**Sample usage:**

```
$ python -m whipo_audit run
Checking Figma for changes…
  fetching file structure (depth 3)
  fetching page <page name> (<page id>)
    <n> sections, <n> screens (<s>s)
  …one block per audited page…
  fetching comments and version history
Comparing web and app…
Done: <n> open findings (<n> new), <n> section pairs, <n> unresolved client threads, <n> design changes waiting for developers.
```

**The project will run the following steps:**

1. `__main__.main` parses the command and loads settings with `config.load` (`config.toml`, the rules file and `.env`).
2. `pipeline.run` creates a `FigmaClient` and checks the file version (`_version_info`). If it matches the last run, the saved snapshot is reused from `Store`.
3. Otherwise `pipeline.fetch_snapshot` gets the file structure, then each audited page in one request or in section batches (`_plan_batches`, `_fetch_by_sections`), and `extract.extract_page` turns the nodes into compact frames.
4. Comments and version history are fetched; the snapshot is saved, and `changes.diff` and `changes.update_history` record which frames changed and who changed them.
5. The checks run on a shared `checks.Ctx`: `pairs.run` (which uses `pairing` to match web and app sections and frames), `consistency.run`, `rules.run` and `quality.run`. `comments.build_threads` sorts comment threads by who is waiting.
6. `Roster.developers_for` tags developers on designer changes, and `report.build` assembles the report, which `Store.save_report` writes to `data/reports/latest.json`.
7. If Ollama is available, `LocalLLM.rephrase_threads` and `LocalLLM.judge_copy` add plain-English comment summaries and wording verdicts, the report is saved again and the model is unloaded.
8. `server.serve` shows the report on the dashboard, behind the password login when `DASHBOARD_PASSWORD` is set; `prompts.build` creates a fix prompt when an item is opened, and triage buttons save to `Store`.
9. On every push to `main`, `.github/workflows/deploy.yml` runs the tests, checks the three server secrets, builds the `Dockerfile` image, pushes it to ECR and installs it on EC2. There the container runs `__main__.main` → `server.serve --host 0.0.0.0 --auto 30`, which repeats steps 2–8 every 30 minutes, and the workflow waits for `/healthz` to answer.

Should a problem arise along this pipeline, the flow above can help you visualize where it went wrong.

## License

---

Created by Joshua Yasser Bacus

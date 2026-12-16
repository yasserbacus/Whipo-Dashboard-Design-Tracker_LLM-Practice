# WHIPO design audit – operating guide

The details behind the [README](../README.md): what each dashboard tab shows, how to configure pages, team and rules, and what a run costs in API calls, RAM and disk.

## Dashboard tabs

| Tab | Contents |
|---|---|
| Overview | Counts of open items, a trend across runs, pair coverage, what needs attention, and open client comments |
| Web ↔ app pairs | Every section pair with its match status (match / partial / mismatch / missing) and frame coverage |
| Inconsistencies | Every finding, with filters: missing sections or frames, copy differences, missing content, placement, components and variants, style, flow order, cross-section consistency, deprecated components, rule violations, tokens, accessibility and hygiene. Web ↔ app findings are grouped per section pair and type, so each distinct difference appears once, with the number of screens it affects and a link to the Figma node. Opening a finding shows each difference side by side: one sentence ("on web it says …, but on app it says …"), then the web and app versions next to each other with the changed words marked, and a "newer" tag on the side that changed last. "Show as table" gives the raw rows. |
| Client comments | Comment threads grouped as waiting on the team, team says done, waiting on the client, or resolved. Threads open longer than `stale_after_days` are marked stale. With the local LLM on, each open thread gets an "In plain English" line and who should act next. Resolved threads older than 30 days are counted but not shown. |
| Dev handoff | Designer changes since the last run, tagged to the developer for that page and grouped per section. Each screen has acknowledge and implemented buttons, and each section has "Acknowledge all". Named Figma versions are listed once at the top. Frames moved into an `[Old]` section are shown but not tagged. "Copy handoff note" puts a summary on the clipboard for the team chat. |
| Runs | Run history, which pages were fetched, and the log of the last run |

The pairs, inconsistencies, comments and dev handoff tabs work like a file explorer with a preview pane: the list stays on the left and the item you click opens on the right. Use ↑ / ↓ to move through the list. The address bar keeps the selection (`…&sel=<id>`), so a link opens the same item.

Marking an item as acknowledged, implemented or ignored is saved locally in `data/` and kept across runs. It is never written to Figma.

## Fix prompts for Claude

Every finding and every unresolved client thread has a **Copy fix prompt for Claude** button, with a preview at the bottom of the pane. Paste it into a Claude session that has the Figma tools to start the fix without collecting the details again. A prompt contains:

- what to fix, with the finding id and severity;
- the exact sections and screens with Figma links, and the web vs app text or values;
- which side is newer and therefore the reference ("latest design wins"), and the rule that applies;
- for comments, the thread word for word and the local LLM's plain-English reading, marked as possibly wrong;
- the steps: check that the problem is real first, show the plan and wait for an OK before editing, duplicate frames, put shared component changes on Scratch, and report the frames changed.

The prompt is built from the audit data, not written by the local LLM. The LLM contributes only two things, both marked as machine-written: the plain-English version of comment threads, and the same/different-meaning check on wording pairs. Prompts are built when you open an item (`GET /api/prompt?id=…`) and are not stored.

## Commands

```bash
python -m whipo_audit run              # one audit (skips the heavy fetch if the file hasn't changed)
python -m whipo_audit run --force      # refetch even if the file hasn't changed
python -m whipo_audit run --offline    # no network: re-analyse the last saved snapshot (after editing rules)
python -m whipo_audit serve --open --auto 30   # dashboard plus an audit every 30 minutes
python -m whipo_audit serve --host 0.0.0.0     # listen beyond this computer (needs DASHBOARD_PASSWORD in .env)
python -m whipo_audit watch --every 30         # audits in this terminal, no dashboard
python -m whipo_audit baseline --days 14       # record how the file looked 14 days ago
python -m whipo_audit check                    # verify config, token, file access and Ollama
```

On Windows, `start_dashboard.bat` runs `serve --open --auto 30` and `run_audit.bat` runs one audit. An open dashboard reloads by itself when a run finishes. The server listens only on `127.0.0.1` and rejects requests from other sites.

## Rate limits

- Each run first makes a cheap version check and fetches nothing else if the file hasn't changed.
- When the file has changed, small pages come in one request and large pages in a few parts (about a dozen requests for a large file).
- If Figma answers "too many requests", the run waits when the wait is short. If the wait is long, it shows the last saved data with a warning instead.

An `--auto` interval of 15–30 minutes is enough.

## Configuration: `config.toml`

| Section | What to change |
|---|---|
| `[figma]` | The file key, and how pages are fetched (`fetch_strategy`, `max_nodes_per_request`) |
| `[[pages]]` | Audited pages (key, Figma page id, side, platform) |
| `[reference_pages]` | Scratch (used to say "a draft exists on Scratch"), the page of deprecated components, and Components |
| `[[team]]` | Who is who. Roles are `client`, `designer` or `developer`. A developer's `tag` and `areas` decide who is tagged for changes on each page. |
| `[comments]` | How unknown comment authors are treated, which reply words count as "done", and when a thread is stale |
| `[pairing]` | Match thresholds, synonyms in frame names, forced section pairs (`[[pairing.overrides]]`), and sections that exist on one platform only |
| `[compare]` | Platform chrome to ignore (nav bars, tab bars), mock-data patterns, component families treated as equal (modal ≈ bottom sheet), variant properties expected to differ, and toggles for each quality check |
| `[llm]` | Optional Ollama (see below) |
| `[server]` | Port, and the auto-run interval for `serve` |
| `[storage]` | Where data is kept and how many snapshots and reports to keep |

### Tagging developers

Every frame that changed between runs and was edited by a `designer` is listed under Dev handoff. It is tagged with each developer whose `areas` include that page:

```toml
[[team]]
name = "Web developer"
tag = "@dev-web"
role = "developer"
areas = ["provider-web", "seeker-web"]
```

Page keys are `provider-web`, `provider-app`, `seeker-web` and `seeker-app`. Comment authors who are not in the roster are listed on the Client comments tab so you can add them.

## Design rules: `rules/design_rules.toml`

Rules are checked on every run. There are four kinds:

```toml
[[terms]]        # a preferred term and the wording to avoid
id = "seeker-my-purchases"
title = "Seeker side says \"My purchases\""
scope = ["seeker-web", "seeker-app"]
prefer = "My purchases"
avoid = ["My bookings"]
severity = "high"             # high | medium | low | info

[[variants]]     # spellings that must be unified; the less common form is flagged
id = "log-in"
title = "Log in wording"
forms = ["Log in", "Login", "Sign in"]

[[pattern]]      # a design choice that frames in a scope must (or must not) follow
id = "booking-details-action-bar"
title = "Mobile booking details show the action bar"
pages = ["provider-app", "seeker-app"]
section = "(?i)booking"       # optional regex filters
frame = "(?i)booking.?details"
require_component = "(?i)action.?bar"   # or require_text, forbid_text, forbid_component
mode = "adoption"             # "always" = every matching frame must follow it
                              # "adoption" = flag only frames that don't follow a choice
                              #              other frames already use

[sentence_case]  # button copy must be sentence case; proper_nouns lists exceptions
```

Set `enabled = false` to switch a rule off. After editing rules, run `python -m whipo_audit run --offline` to see the effect without fetching from Figma again.

Frames whose name starts with `[Old]` are skipped by every check. They are listed once per page under File hygiene.

Some inconsistencies are found without any rule. The consistency check compares how the same short label (a chip, badge, button or tab) is built across sections of one platform. It flags places that use a different variant of the same component, and places that show a status as coloured plain text instead of the chip. When a newer version of a component exists (a name with "Update", "New" or "Latest", for example "Button Update"), it lists the sections that still use the old one.

## Local LLM (Ollama)

Everything works without it. It runs entirely on your computer and never sends anything online. It does two things:

- **Comment rephrasing:** each unresolved thread gets one clear English sentence (including threads written in Tagalog or Taglish) and who should do what next.
- **Wording checks:** for each "wording" difference between web and app, it decides whether a user would understand the same thing. If every pair in a finding means the same, the finding drops to low.

To set it up: install Ollama, run `ollama pull qwen2.5:3b-instruct` (1.9 GB on disk, about 1.5 GB RAM while it runs) and set `enabled = true` under `[llm]`. If `ollama` is not on PATH, set `ollama_exe` to its full path so the audit can start `ollama serve` itself. To keep models on another drive, set the `OLLAMA_MODELS` environment variable. With 16 GB RAM or more, `qwen2.5:7b-instruct` gives better rewrites.

To keep it light:

- The report is saved first and the LLM runs afterwards. The dashboard never waits for it.
- Every answer is cached in `data/cache/llm.json`, so each string pair or thread is only sent once. A thread is asked again only when someone replies.
- It stops after `max_minutes_per_run` (default 6). Anything left is done on the next run.
- The model is unloaded from RAM as soon as the run ends.

## Memory and disk

Measured on an 8 GB RAM, 4-thread laptop with a large design file:

| Run | Time | Peak RAM |
|---|---|---|
| Nothing changed in Figma (version check only) | a few seconds | ~230 MB |
| `--offline` (re-analyse the saved snapshot) | ~5 s | ~230 MB |
| Figma changed: full fetch | 2–3 min, mostly waiting on Figma | up to ~1.4 GB with `fetch_strategy = "page"`; less in parts |
| Local LLM step, when there is something new to ask | up to `max_minutes_per_run` (about 11 s per thread or batch) | about +1.5 GB while the model is loaded, freed at the end |

Disk: each snapshot is about 2 MB, each archived report about 0.25 MB gzip, and `latest.json` about 2.5 MB, so `data/` stays around 30 MB. Change `keep_snapshots` / `keep_reports` under `[storage]`, or `max_nodes_per_request` under `[figma]` (lower = less RAM, more requests). `data/` is safe to delete to start over.

## Deploying to AWS

`.github/workflows/deploy.yml` runs on every push to `main`: it runs the tests, builds the Docker image, pushes it to Amazon ECR, restarts the container on an EC2 server and checks `/healthz`. Pushing to `main` is a deployment.

### Once, in AWS

- An ECR repository named `whipo-audit`, in the region of your `AWS_REGION` secret.
- An x86 EC2 instance with Docker and the AWS CLI installed. A 1 GB instance (t3.micro) works because the deploy adds 2 GB of swap when there is none; 2 GB RAM (t3.small) is more comfortable. The image is built for x86, so Graviton (t4g) instances won't run it. A full fetch can use about 1.4 GB.
- The instance has an IAM role with read access to ECR (`AmazonEC2ContainerRegistryReadOnly`). No AWS keys are stored on the server.
- The GitHub secrets `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` belong to an IAM user that can only push to this ECR repository and change this security group.
- Security group: port 22 from your own IP only (the workflow opens it for its runner and closes it again), 80 and 443 only once Caddy is set up, and never 8765 or 11434.
- An AWS budget alert, and a downtime alert on `https://<your domain>/healthz`.

### Private files (GitHub secrets)

`.env`, `config.toml` and the design rules are not in the repo. The workflow writes them to `~/whipo-audit/` on the server on every deploy, from three encrypted repository secrets holding each file base64-encoded. `data/` (snapshots, reports, triage notes) stays on the server between deploys.

| Secret | Contents |
|---|---|
| `WHIPO_ENV_B64` | the server `.env`: `FIGMA_TOKEN=<token>` and `DASHBOARD_PASSWORD=<password>`, one per line, no quotes |
| `WHIPO_CONFIG_B64` | your `config.toml` with `[llm] enabled = false` (the server has no Ollama) |
| `WHIPO_RULES_B64` | your `rules/design_rules.toml` |

To change one, encode the file and set the secret again, then re-run the deploy:

```bash
python -c "import base64,sys; print(base64.b64encode(open(sys.argv[1],'rb').read()).decode())" rules/design_rules.toml \
  | gh secret set WHIPO_RULES_B64 -R <owner>/<repo>
```

If a secret is missing or `.env` lacks a setting, the deploy stops and names it.

### Open the dashboard

The container only listens on the server's 127.0.0.1:8765. Until HTTPS is set up, open it through an SSH tunnel:

```bash
ssh -L 8765:127.0.0.1:8765 <user>@<server>
```

Then go to http://127.0.0.1:8765 and log in with any username and `DASHBOARD_PASSWORD`. Ten wrong passwords from one address lock that address out for 15 minutes.

To share it, point a domain at the server, open ports 80 and 443, install Caddy on the server and put this in `/etc/caddy/Caddyfile`:

```
<your domain> {
    reverse_proxy 127.0.0.1:8765
}
```

Run `sudo systemctl reload caddy` (Caddy gets the HTTPS certificate by itself), add the domain to `allowed_hosts` under `[server]` in the server's `config.toml`, and run `docker restart whipo-audit`. Don't share a plain `http://` link: the password would travel unencrypted.

### Rollback and backups

- Each deploy is tagged with its commit. To roll back, run the workflow's `docker run` command on the server with an older commit's tag (`aws ecr list-images --repository-name whipo-audit` lists them).
- `data/` holds triage notes and change history that can't be rebuilt from Figma. Back it up with weekly EBS snapshots (Data Lifecycle Manager) or `aws s3 sync ~/whipo-audit/data s3://<private bucket>/whipo-audit/`, and try a restore once.
- Actions logs on a public repo are public. Don't add steps that print the app's logs, `.env` or `config.toml`.

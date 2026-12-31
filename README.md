# Job Posting Watcher

A small Python command-line tool that watches job sources for me and tells me only about **new** jobs that match my keywords.

Every run it fetches each source, filters postings by title and location, checks SQLite for jobs it has already seen, saves new matches, and writes a Markdown digest in `reports/`. If I run it again, the same job is never reported twice.

```
config.toml  →  fetch source  →  extract jobs  →  filter keywords/location
                                                          ↓
  reports/digest-YYYY-MM-DD.md  ←  save new jobs  ←  check SQLite (seen or new?)
```

## Features

- **Multiple source types**
  - `json` — public job-board APIs (Greenhouse boards, Remote OK) read with dot paths
  - `html` — server-rendered career pages read with CSS selectors (BeautifulSoup)
  - JavaScript-rendered pages with Playwright: `mode = "browser"`, or `mode = "auto"` to try plain HTTP first and fall back to a browser when the page has no job cards in the raw HTML
- **Whole-word keyword rules** — `ai` matches "AI Engineer" but not "Email Marketing"; include/exclude lists live in `config.toml`
- **Location filter** — allowed places are configurable; a location made only of work-mode words ("Hybrid", "Remote") is treated as "not listed" and kept; empty locations are kept
- **SQLite state** — `jobs` table (one row per clean URL) and `runs` table (what each run did, including errors)
- **One key per job** — URL cleanup drops `utm_*`, `gh_src` and similar tracking parameters, lowercases the host, sorts the query, and removes trailing slashes; duplicates on one page count once
- **Never reports a job twice** — seen jobs only get `last_seen` updated; they are not new again
- **Fails soft** — one broken source is recorded and the other sources still run
- **Markdown digest** — new matches only, grouped by source, with the matched keyword, location and link; later runs on the same day append to the same file
- **Dry-run** — fetch and filter without writing the database or any file
- **CLI commands** — `run`, `list`, `history`, with clear exit codes for scheduled use

## Quick start

```bash
cd job-posting-watcher

python -m venv .venv
# Windows:
.venv\Scripts\activate
# Mac or Linux:
source .venv/bin/activate

pip install -r requirements.txt
pip install -r requirements-dev.txt   # only needed for tests

# Look first without saving anything:
python -m jobwatch run --dry-run

# Real run:
python -m jobwatch run
```

The real run writes `reports/digest-YYYY-MM-DD.md` and `data/jobs.db`.

No API keys or `.env` are needed. Only public job-board APIs and public pages are read.

## Example run (real, 2026-12-31)

```
Anthropic: 735 found, 0 matched, 0 new
Cloudflare: 534 found, 6 matched, 6 new
Elastic: 295 found, 0 matched, 0 new
Stripe: 718 found, 2 matched, 2 new
Remote OK: 100 found, 0 matched, 0 new

New 8 job(s):
- Data Analyst — Cloudflare — Hybrid
  https://boards.greenhouse.io/cloudflare/jobs/8109620?gh_jid=8109620
- Technical Support Engineer, Developer Platform — Cloudflare — Hybrid
  ...
- Customer Support Specialist, Clerky — Stripe — Canada
  https://stripe.com/jobs/search?gh_jid=8275558
- Data Analyst — Stripe — Canada
  https://stripe.com/jobs/search?gh_jid=5416444

Digest saved: reports/digest-2026-12-31.md
```

A second run right after the same data gives:

```
Cloudflare: 534 found, 6 matched, 0 new
Stripe: 718 found, 2 matched, 0 new
...
No new matching jobs.
```

(The job list is live data and changes every day. Job links in this README are from the 2026-12-31 run.)

## Commands

```bash
python -m jobwatch run                 # check all sources
python -m jobwatch run --dry-run       # fetch + filter, save nothing
python -m jobwatch run --source "Stripe"
python -m jobwatch run --http-only     # never start a browser
python -m jobwatch list                # saved jobs
python -m jobwatch list --keyword junior --company Stripe --limit 20
python -m jobwatch history             # past runs, including errors
```

`--config path/to/config.toml` works before the command (default: `./config.toml`).

### Exit codes (for scheduled runs)

| Code | Meaning |
| --- | --- |
| `0` | all selected sources worked (new jobs or not) |
| `1` | at least one source failed, the others still ran |
| `2` | config or usage error (bad file, unknown source) |
| `3` | every selected source failed |

## Configuration

Everything is in `config.toml`.

### Filters

```toml
[filters]
include = ["help desk", "it support", "junior", "data analyst", "ai engineer"]
exclude = ["senior", "lead", "manager", "intern"]
locations = ["canada", "ontario", "toronto", "remote - canada", "worldwide", "north america"]
```

- A title must contain at least one `include` word and no `exclude` word. Matching is whole-word and case-insensitive.
- If a job lists a location, it must contain one of `locations`. If `locations` is empty, location is not checked.
- A location made only of work-mode words ("Hybrid", "Remote", "Distributed", "Remote-friendly") is treated as "not listed" and kept. "Remote, United Kingdom" is still rejected.
- Plain `remote` is **not** in the default list on purpose, so remote-only roles for other countries do not slip in. Add it if you want them.

### JSON source (public job-board API)

```toml
[[sources]]
name = "Stripe"
kind = "json"
url = "https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=false"
jobs_path = "jobs"              # empty = the response is a list
title_path = "title"
url_path = "absolute_url"
location_path = "location.name"
posted_path = "updated_at"
company_path = "company"        # optional; defaults to the source name
```

`jobs_path`, `title_path`, `url_path`, `location_path`, `posted_path` and `company_path` are dot paths into each entry. Missing optional fields become empty strings. Entries without a title or URL are skipped (Remote OK's API puts a legal notice as the first list item, for example).

To add a company on Greenhouse, open `https://boards-api.greenhouse.io/v1/boards/<company>/jobs` in a browser. If you see JSON with a `jobs` list, copy the block above and change the board name.

### HTML source (career page)

```toml
[[sources]]
name = "Example Company"
kind = "html"
url = "https://example.com/careers"
mode = "http"                   # "http", "browser" or "auto"
item_selector = "li.job-card"   # one card per job
title_selector = "h3 a"
link_selector = "h3 a"          # optional; defaults to title_selector
location_selector = ".location" # optional
company_selector = ".company"   # optional; defaults to the source name
posted_selector = ".posted"     # optional
wait_selector = "li.job-card"   # browser mode only: wait for this before reading
```

Links are resolved against the source URL, so relative paths like `/careers/jobs/123` work. A working example is in `tests/fixtures/sample_careers.html` and `tests/conftest.py`.

### JavaScript career pages

- `mode = "browser"` — always open the page in headless Chromium (Playwright).
- `mode = "auto"` — fetch plain HTTP first. If no job cards are found, retry with the browser. If Playwright is missing, the source returns 0 jobs and a note is logged.
- `--http-only` on the command line stops any browser use.

Browser mode needs extra setup:

```bash
pip install playwright
playwright install chromium
```

## Scheduling

### Windows Task Scheduler

Save this as `run-jobwatch.bat` inside the project folder (edit the paths):

```bat
@echo off
cd /d C:\path\to\job-posting-watcher
call .venv\Scripts\activate
python -m jobwatch run >> data\run.log 2>&1
```

Then run once a day:

```powershell
schtasks /Create /TN "Job Posting Watcher" /TR "C:\path\to\job-posting-watcher\run-jobwatch.bat" /SC DAILY /ST 08:00
```

### cron (Mac or Linux)

```cron
0 8 * * * cd /path/to/job-posting-watcher && .venv/bin/python -m jobwatch run >> data/run.log 2>&1
```

## Tests

```bash
python -m pytest
```

The tests are fully offline. They start a local web server for the sample pages in `tests/fixtures/`:

- `greenhouse_sample.json`, `remoteok_sample.json` — fake job-board API responses
- `sample_careers.html` — a fake career page, including a duplicate job with a tracking link
- `js_careers.html` — a fake page whose job list is built by JavaScript (browser tests)

All sample companies are fictional. There are 49 tests. They cover parsing (JSON + HTML), URL cleanup, filters and word boundaries, the SQLite store, one broken source not stopping the run, dry-run writing nothing, duplicate handling, a second run reporting zero new jobs, digest append on the same day, CLI exit codes, and config validation.

## What I ran and what I did not

- **Ran for real:** the default `config.toml` (Anthropic, Cloudflare, Elastic, Stripe and Remote OK) on 2026-12-31. First run found 8 new matching jobs, second run found 0 new. `run --dry-run`, `list`, `history` and `pytest` also passed.
- **Ran only on sample data:** the HTML source path (tests, local fixture server).
- **Not run:** the Playwright browser path (`mode = "browser"` and the `auto` fallback). The code is written and two tests cover it on the local JS sample page, but those tests are skipped when Chromium cannot start. In the build environment Chromium could not launch because system libraries were missing and there was no admin right to install them. On Windows, install Playwright as shown above and run `python -m pytest`; the two skipped tests should then run.
- **Not run:** Windows Task Scheduler and cron examples. They are standard commands, but I did not schedule them on a machine.

## Honest limits

- Keyword rules are simple and predictable, not AI. A role worded in a way not in your list is missed; a role with a matching word but a wrong fit can still pass. Edit `include` and `exclude` as you learn what you want.
- The location filter is also a keyword rule. It checks the words in the location field only; it cannot know visa rules or time zones.
- Job-board APIs and career page layouts change. The Greenhouse and Remote OK APIs worked on 2026-12-31. A company that moves to another job board needs a new `[[sources]]` block, and an HTML page needs its selectors updated.
- I do not scrape login pages or sites that block bots. The default sources are public job-board APIs. The Remote OK API asks users to link back to Remote OK and credit it as a source; the digest links to each posting, and this README credits Remote OK.
- Saved jobs and digests are local files. There is no email or push alert. `reports/` and `data/` are gitignored, so a fresh clone starts with an empty database.
- No AI model is used in this project. It is an automation tool: fetch, filter, store, report.

## Project files

```
job-watcher/
├── config.toml              settings, keyword rules and sources
├── jobwatch/
│   ├── cli.py               run / list / history, exit codes
│   ├── config.py            load and validate config.toml
│   ├── pipeline.py          run loop: fetch, filter, de-dupe, save, digest
│   ├── sources.py           JSON, HTML and Playwright fetchers + parsers
│   ├── filters.py           whole-word keyword and location rules
│   ├── store.py             SQLite tables and queries
│   ├── digest.py            Markdown digest build and write
│   ├── urls.py              URL cleanup
│   └── models.py            Job, SourceResult, RunSummary
├── tests/                   offline pytest suite + sample fixtures
├── reports/                 digests go here (gitignored .md files)
└── requirements.txt
```

## How to talk about this on a resume

- Built a Python command-line job watcher that checks public job-board APIs and career pages, filters postings by whole-word keyword and location rules, keeps state in SQLite, and writes a Markdown digest of new matches only.
- Added URL cleanup and de-duplication so the same posting is never reported twice, plus per-source error isolation, retry/backoff, dry-run mode, and exit codes for scheduled runs.
- Added an HTML source adapter (BeautifulSoup) and a Playwright path for JavaScript-rendered pages, with an offline pytest suite that uses local sample pages and a fake job-board API.

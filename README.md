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
  - `rss` — RSS 2.0 or Atom job feeds, such as the official Job Bank Canada RSS job feed
  - `email` — your own Indeed and LinkedIn job-alert emails, read over IMAP (read-only). No website scraping.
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

No API keys or `.env` are needed for the default config. Only public job-board APIs and public pages are read. The optional email sources need a mailbox in `.env` (see below).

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

## Job Bank Canada (RSS feed)

Job Bank Canada is the Government of Canada job board. It has an official **RSS Job Feed** (a feed made for feed readers) and its `robots.txt` allows reading with a 5-second crawl delay. This tool reads that feed with the `rss` source kind.

### Setup

1. Open https://www.jobbank.gc.ca/jobsearch/jobsearch and search for your roles (for example "IT support" with location Mississauga, ON).
2. On the results page, click **RSS Job Feed** at the bottom.
3. Copy that link. It looks like:

   ```
   https://www.jobbank.gc.ca/jobsearch/feed/jobSearchRSSfeed?fage=2&fcid=296432&fcid=296677&fcid=296730&term=information+technology+support&sort=D&rows=100
   ```

   Copy the exact link from your search. The feed link contains occupation codes (`fcid=...`). Without them the feed ignores your search and returns all jobs.
4. Open `config.toml`, find the commented Job Bank block, paste the link, and delete the leading `# ` from each line.
5. Test it:

   ```bash
   python -m jobwatch run --source "Job Bank Canada" --dry-run
   python -m jobwatch run --source "Job Bank Canada"
   ```

### How the RSS source works

- `kind = "rss"` takes only a `name` and a `url` (the feed link). It reads RSS 2.0 and Atom.
- Title comes from the item title; the link is cleaned like every other source (tracking parameters such as `source=` are dropped).
- Job Bank puts the employer and location inside the item description as text ("Location: Mississauga (ON) Employer: Acme Salary: ..."). The parser takes `Location:` and `Employer:` from there; if they are missing, location is empty and the company falls back to the source name.
- Date comes from `pubDate`.
- The same job is never reported twice, like all other sources.
- Job Bank asks for a **5-second crawl delay**. This tool makes one request per source per run, so one Job Bank source is fine. If you add more than one Job Bank source, set `request_delay_seconds = 5` in `[settings]`.

## Indeed and LinkedIn (job alert emails)

The tool does **not** scrape Indeed or LinkedIn. Both sites ban bots in their rules and block them, and your account can get limited or banned. That is also why there is no `indeed.com` or `linkedin.com` source block in the default config.

Instead, **use their job alert emails**. You turn alerts on; both sites send you new jobs by email; the watcher reads those emails from your own mailbox and runs the links through the same filters and digest.

### Setup

1. **Indeed:** search for your roles (for example "IT support" near Mississauga, or remote), then turn on email alerts for the search.
2. **LinkedIn:** search for your roles, then turn on daily or weekly job alerts by email.
3. **Mailbox (Gmail shown):** turn on 2-Step Verification. Then create an App password: Google Account → Security → App passwords. Copy the 16-letter password.
4. Copy `.env.example` to `.env` and fill in:

   ```
   JOBWATCH_IMAP_HOST=imap.gmail.com
   JOBWATCH_IMAP_PORT=993
   JOBWATCH_IMAP_USER=you@gmail.com
   JOBWATCH_IMAP_PASSWORD=your-app-password
   ```

   `.env` is gitignored. Never commit it or paste the password in chat.
5. Open `config.toml`, find the two commented `[[sources]]` blocks at the bottom, and delete the leading `# ` from each line.
6. Test each source, then run everything:

   ```bash
   python -m jobwatch run --source "Indeed alerts"
   python -m jobwatch run --source "LinkedIn alerts"
   python -m jobwatch run
   ```

### How the email source works

- The mailbox is opened **read-only**, so your emails stay unread and nothing is moved or deleted.
- It scans the newest `max_messages` emails in `folder` (default `INBOX`).
- Only mail whose sender contains `from_contains` is read (defaults: `indeed.com` for `parser = "indeed"`, `linkedin.com` for `parser = "linkedin"`). `subject_contains` is an optional extra filter.
- **Indeed links:** any link with a job key (`jk=...`) becomes `https://indeed.com/viewjob?jk=<key>`. The job key is the same on every country domain, so one job has one URL.
- **LinkedIn links:** any link like `/jobs/view/<id>` or `/jobs/view/<slug>-<id>` (including the `/comm/` form in emails) becomes `https://linkedin.com/jobs/view/<id>`.
- The title comes from the link text, or the link's `title` attribute when the text is just "View job". Button links ("See more jobs", "Unsubscribe") are ignored.
- Alert emails do not carry a reliable location, so email jobs have an empty location. The location filter keeps empty locations, and the digest shows "location not listed". Open the link to check where the job is.
- Repeated alerts about the same job are ignored by the normal URL de-duplication.

### Email source settings

```toml
[[sources]]
name = "Indeed alerts"
kind = "email"
parser = "indeed"           # "indeed" or "linkedin"
from_contains = "indeed.com" # optional; defaults by parser
subject_contains = ""        # optional extra subject filter
folder = "INBOX"
max_messages = 40            # newest emails scanned per run
unread_only = false          # true = scan only unread emails
```

Mailbox settings (`JOBWATCH_IMAP_*`) are in `.env` and loaded from the folder where you run the tool.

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
- `jobbank_rss_sample.xml` — a fake Job Bank RSS feed
- `email_indeed_alert.html`, `email_linkedin_alert.html` — fake alert emails
- `sample_careers.html` — a fake career page, including a duplicate job with a tracking link
- `js_careers.html` — a fake page whose job list is built by JavaScript (browser tests)

All sample companies are fictional. There are 74 tests. They cover parsing (JSON + HTML + RSS/Atom + alert emails), URL cleanup, filters and word boundaries, the SQLite store, one broken source not stopping the run, dry-run writing nothing, duplicate handling, a second run reporting zero new jobs, digest append on the same day, CLI exit codes, config validation, the email source (with a fake IMAP server), and `.env` loading.

## What I ran and what I did not

- **Ran for real:** the default `config.toml` (Anthropic, Cloudflare, Elastic, Stripe and Remote OK) on 2026-12-31. First run found 8 new matching jobs, second run found 0 new. `run --dry-run`, `list`, `history` and `pytest` also passed.
- **Ran only on sample data:** the HTML source path (tests, local fixture server).
- **Ran only on a sample feed:** the RSS source (`kind = "rss"`, built for Job Bank Canada). jobbank.gc.ca timed out from my build machine, so I could not fetch the live feed. The parser follows the real feed format (title, link, description with Location and Employer, pubDate) and is tested on a sample feed file. Try `python -m jobwatch run --source "Job Bank Canada" --dry-run` from your home network.
- **Ran only with a fake mailbox:** the email source (Indeed and LinkedIn alert parsing, IMAP flow, `.env` loading). Tests use local sample alert emails in `tests/fixtures/` and a fake IMAP server. I did not connect it to a real Gmail inbox because I have no mailbox credentials. If a real alert email has a different layout, the parser may need a small change; send me one sample email (with links only, no personal data) and I will fix it.
- **Not run:** the Playwright browser path (`mode = "browser"` and the `auto` fallback). The code is written and two tests cover it on the local JS sample page, but those tests are skipped when Chromium cannot start. In the build environment Chromium could not launch because system libraries were missing and there was no admin right to install them. On Windows, install Playwright as shown above and run `python -m pytest`; the two skipped tests should then run.
- **Not run:** Windows Task Scheduler and cron examples. They are standard commands, but I did not schedule them on a machine.

## Honest limits

- Keyword rules are simple and predictable, not AI. A role worded in a way not in your list is missed; a role with a matching word but a wrong fit can still pass. Edit `include` and `exclude` as you learn what you want.
- The location filter is also a keyword rule. It checks the words in the location field only; it cannot know visa rules or time zones.
- Job-board APIs and career page layouts change. The Greenhouse and Remote OK APIs worked on 2026-12-31. A company that moves to another job board needs a new `[[sources]]` block, and an HTML page needs its selectors updated.
- I do not scrape login pages or sites that block bots. The default sources are public job-board APIs. The Remote OK API asks users to link back to Remote OK and credit it as a source; the digest links to each posting, and this README credits Remote OK.
- Saved jobs and digests are local files. There is no email or push alert. `reports/` and `data/` are gitignored, so a fresh clone starts with an empty database.
- The email source depends on how Indeed and LinkedIn format their alert emails. Those layouts change from time to time. The parsers find job links by their URL pattern (job key / job id), which is more stable than CSS classes, but they still need checking if a site changes.
- Indeed and LinkedIn alerts also depend on you having alerts turned on. The tool cannot turn them on for you.
- Job Bank's RSS feed link has to be copied from your own search, because the search is inside the link (`fcid` and `term` values). Job Bank can change the feed link or the feed format.
- No AI model is used in this project. It is an automation tool: fetch, filter, store, report.

## Project files

```
job-watcher/
├── config.toml              settings, keyword rules and sources
├── .env.example             mailbox settings template (copy to .env)
├── jobwatch/
│   ├── cli.py               run / list / history, exit codes
│   ├── config.py            load and validate config.toml
│   ├── pipeline.py          run loop: fetch, filter, de-dupe, save, digest
│   ├── sources.py           JSON, HTML, RSS/Atom and Playwright fetchers + parsers
│   ├── mailbox.py           Indeed / LinkedIn job alert emails over IMAP
│   ├── env.py               tiny .env loader
│   ├── errors.py            FetchError, BrowserUnavailable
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

- Built a Python command-line job watcher that checks public job-board APIs, RSS feeds and career pages, filters postings by whole-word keyword and location rules, keeps state in SQLite, and writes a Markdown digest of new matches only.
- Added URL cleanup and de-duplication so the same posting is never reported twice, plus per-source error isolation, retry/backoff, dry-run mode, and exit codes for scheduled runs.
- Added an HTML source adapter (BeautifulSoup) and a Playwright path for JavaScript-rendered pages, with an offline pytest suite that uses local sample pages and a fake job-board API.
- Added an email source that reads Indeed and LinkedIn job-alert emails over IMAP in read-only mode, pulls out job links by URL pattern, and feeds them into the same filter, de-duplication and digest pipeline; tested with a fake IMAP server and sample alert emails.
- Added an RSS/Atom source for the official Job Bank Canada job feed; it parses employer and location out of the feed description and feeds the same pipeline.

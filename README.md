# Claude Job Agent

An automated job search, scoring, and application agent powered by Claude AI.

Searches 14+ remote job boards, scores matches against your resume and preferences, generates tailored cover letters, and submits applications — all automatically.

---

## Features

- **Multi-board search** — RemoteOK, Himalayas, Arbeitnow, Remotive, Jobicy, Adzuna, Wuzzuf, Tanqeeb, and more
- **AI scoring** — Claude scores each job 0–100 against your skills, preferred keywords, and salary range
- **Cover letter generation** — Claude writes a tailored cover letter for each match above your score threshold
- **ATS automation** — submits to Greenhouse (API), Lever (API), and generic HTML forms via Playwright
- **Duplicate prevention** — SQLite tracks every job seen; never applies twice
- **Anti-bot mitigations** — Playwright stealth, human-like delays, proxy rotation support
- **Notifications** — email/Slack alerts on new matches and submitted applications
- **Scheduler** — runs the full pipeline on a cron schedule (e.g., daily at 9am)

---

## Architecture

```
Your Config & Resume
        │
        ▼
  Search Agents ──────► Job Board APIs / Scrapers
        │                 (RemoteOK, Adzuna, Himalayas, ...)
        ▼
  Filter & Scorer ◄───── Claude AI (relevance + fit scoring)
        │
        ▼
  Cover Letter Gen ◄──── Claude AI (tailored per job)
        │
        ▼
  Apply Agents ─────────► ATS Platforms
  (Greenhouse, Lever,      (API + Playwright browser automation)
   Workday, Generic)
        │
        ▼
  SQLite Tracker + Notifier (Email / Slack)
```

---

## Quick Start

### 1. Clone & install

```bash
git clone https://github.com/your-username/claude-job-agent.git
cd claude-job-agent

python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

pip install -r requirements.txt
playwright install chrome
```

### 2. Configure secrets

```bash
cp .env.example .env
# Edit .env — add your API keys (see comments in the file)
```

### 3. Set up your resume

```bash
cp data/resume_master.yaml.example data/resume_master.yaml
# Edit data/resume_master.yaml — fill in your personal details
```

### 4. Tune your preferences

Edit `config/preferences.yaml` — set target roles, preferred keywords, salary range, and which job boards to enable.

### 5. Run

```bash
# Search for new jobs only
python src/main.py search

# Score and filter found jobs with Claude AI
python src/main.py score

# Review top matches interactively
python src/main.py review

# Apply to top-scored jobs
python src/main.py apply

# Full pipeline: search → score → apply
python src/main.py run

# View application stats
python src/main.py stats

# Schedule daily runs at 9am
python src/main.py schedule --cron "0 9 * * *"
```

---

## Configuration

### `config/preferences.yaml`

| Field | Description |
|---|---|
| `target_roles` | Job titles to search for |
| `required_keywords` | Jobs must contain all of these |
| `preferred_keywords` | Boost score for jobs containing these |
| `blacklisted_keywords` | Skip jobs containing any of these |
| `salary.min_usd_annual` | Minimum acceptable salary |
| `score_threshold` | Only apply if AI score ≥ this (0–100) |
| `max_applications_per_run` | Safety cap per run |
| `job_boards` | Enable/disable each source |

### `config/job_boards.yaml`

Per-board settings: API endpoints, rate limits, request delays, and field mappings.

### `data/resume_master.yaml`

Your master resume in YAML format (gitignored — contains PII). Used by:
- The AI scorer to evaluate job fit
- The cover letter generator to personalize letters
- The resume builder to render a PDF

See `data/resume_master.yaml.example` for the expected structure.

### `.env`

All secrets (API keys, SMTP credentials, proxy). See `.env.example` for all required fields.

---

## Job Board Support

| Source | Type | Auth | Notes |
|---|---|---|---|
| RemoteOK | Free API | None | Remote-only, best starting point |
| Himalayas | Free API | None | High quality listings |
| Arbeitnow | Free API | None | Visa-friendly tag support |
| Remotive | Free API | None | Tech-focused remote jobs |
| Jobicy | Free API | None | Curated remote listings |
| Adzuna | Official API | Free key | Global coverage |
| JSearch | RapidAPI | Paid key | Aggregates LinkedIn / Indeed |
| Wuzzuf | Unofficial API | None | Egypt / MENA |
| Tanqeeb | Public API | None | AI-powered MENA aggregator |
| Bayt.com | Playwright scraper | None | Largest Arab-world board |
| Naukrigulf | Playwright scraper | None | GCC-focused |
| Akhtaboot | Playwright scraper | None | Jordan / Levant |
| GulfTalent | Playwright scraper | None | Premium Gulf roles |
| Wellfound | Playwright scraper | Account | Startups |

---

## ATS Support

| ATS | Method |
|---|---|
| Greenhouse | Official Apply API + form fallback |
| Lever | Official Apply API + form fallback |
| Workday | Playwright browser automation |
| Generic | CSS-selector-based Playwright form fill |

Field mappings are in `config/ats_field_maps.yaml`.

---

## Database Schema

```sql
CREATE TABLE jobs (
    id            TEXT PRIMARY KEY,   -- board_name:job_id
    title         TEXT,
    company       TEXT,
    url           TEXT,
    source        TEXT,
    location      TEXT,
    salary_min    INTEGER,
    salary_max    INTEGER,
    description   TEXT,
    tags          TEXT,               -- JSON array
    remote_type   TEXT,               -- fully_remote | hybrid | unknown
    score         REAL,               -- AI score 0–100
    discovered_at TIMESTAMP,
    status        TEXT DEFAULT 'found'  -- found|scored|skipped|applied|failed
);

CREATE TABLE applications (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        TEXT REFERENCES jobs(id),
    applied_at    TIMESTAMP,
    ats_type      TEXT,               -- greenhouse|lever|workday|generic
    cover_letter  TEXT,               -- path to generated file
    resume_path   TEXT,
    status        TEXT DEFAULT 'submitted',  -- submitted|confirmed|rejected|interview|offer
    notes         TEXT
);
```

---

## MCP Integration (Claude Code)

If you use [Claude Code](https://claude.ai/code), you can drive the agent conversationally via MCP servers. Add to `.claude/settings.json`:

```json
{
  "mcpServers": {
    "playwright": {
      "command": "npx",
      "args": ["@playwright/mcp@latest"]
    },
    "sqlite": {
      "command": "npx",
      "args": ["@modelcontextprotocol/server-sqlite", "data/applications.db"]
    },
    "fetch": {
      "command": "npx",
      "args": ["@modelcontextprotocol/server-fetch"]
    }
  }
}
```

This lets you ask questions like _"how many applications did I send this week?"_ directly in the Claude Code chat.

---

## Tech Stack

| Purpose | Library |
|---|---|
| Browser automation | `playwright` + `playwright-stealth` |
| HTTP requests | `httpx` (async) |
| AI scoring & generation | `anthropic` SDK |
| Resume → PDF | `weasyprint` + Jinja2 |
| Database | `sqlalchemy` + SQLite |
| Scheduling | `APScheduler` |
| Config | `pyyaml` |
| Email | `resend` |
| Retry / rate limiting | `tenacity` |
| CAPTCHA (optional) | `2captcha-python` |

---

## Security

- `.env` is gitignored — never commit API keys
- `data/resume_master.yaml` is gitignored — never commit personal data
- `data/sessions/` (browser cookies) is gitignored — treat as sensitive
- `output/` (generated cover letters, resumes) is gitignored

---

## License

MIT

# Claude Job Agent — Project Guide

Automated job search and application agent.
Target: **Remote-only positions worldwide**.

---

## Project Goal

Automatically:
1. Search multiple job boards for remote positions matching your profile
2. Score and filter results by relevance/fit
3. Generate tailored cover letters using Claude AI
4. Submit applications to compatible ATS platforms
5. Track all activity in a local database
6. Send notifications on new matches and successful applications

---

## Obstacles & Mitigations

### 1. Anti-Bot Detection
**Platforms affected:** LinkedIn, Indeed, Workday, Greenhouse, Lever, Ashby

| Obstacle | Mitigation |
|---|---|
| Fingerprint detection | Playwright with `playwright-stealth` plugin; randomized user agents |
| Behavioral analysis | Human-like random delays (2–8s between actions), mouse movement simulation |
| IP rate limiting | Proxy rotation (residential proxies via BrightData or Oxylabs); exponential backoff |
| Session cookies | Persist browser context across runs; store cookies in `data/sessions/` |
| Headless detection | Use `channel: 'chrome'` (real Chrome binary) not default Chromium |

### 2. CAPTCHA Challenges
- **hCaptcha / reCAPTCHA**: Use 2captcha or CapSolver API (paid, ~$1–3/1000 solves)
- **Cloudflare Turnstile**: Playwright stealth + residential proxy usually bypasses it
- **Fallback**: Flag job for manual review; notify via email/Slack

### 3. Dynamic JS-Rendered Pages
- Use **Playwright** (not requests/httpx) for all scraping — it executes JavaScript
- Wait for specific selectors (not just `networkidle`) to confirm content loaded
- Handle lazy-loaded content with scroll simulation

### 4. Multi-Step Application Forms
- Map form fields per ATS type (Greenhouse, Lever, Workday, SmartRecruiters)
- Store field mappings in `config/ats_field_maps.yaml`
- Detect unknown fields → log them → pause for manual review
- Use LLM to answer freeform questions ("Why do you want to work here?")

### 5. File Uploads (Resume, Cover Letter)
- Pre-generate PDFs before each run via `src/resume/builder.py`
- Store in `output/resumes/` and `output/cover_letters/`
- Use Playwright `set_input_files()` for file input fields

### 6. Terms of Service Risk
- **Risky (avoid scraping)**: LinkedIn, Indeed main site
- **Safe to use (official APIs)**: JSearch (RapidAPI), Adzuna, RemoteOK, Arbeitnow, Himalayas
- **Safe ATS submission**: Greenhouse Apply API, Lever Apply API, direct `POST` form submit
- Strategy: Prefer official APIs → use browser automation only as fallback for ATS apply flows

### 7. Sponsorship / Location Constraints
Configure for your own work authorization situation. For fully **remote worldwide** positions:
- Always filter with `remote=true` or equivalent
- Blacklist jobs with "US only", "EU only", "must be authorized to work in..."
- Detect and skip relocation-required roles
- Flag ambiguous remote policies for manual review

### 8. Duplicate Applications
- Track every job by `(company, job_id, title)` in SQLite
- Check DB before applying — never apply twice
- Store application status: `found → scored → applied → responded → closed`

---

## Architecture

```
User Config & Resume
        │
        ▼
  Search Agents ──────► Job Board APIs / Scrapers
        │                 (RemoteOK, Adzuna, JSearch, Arbeitnow, Himalayas)
        ▼
  Filter & Scorer ◄───── Claude AI (relevance + fit scoring)
        │
        ▼
  Cover Letter Gen ◄──── Claude AI (tailored per job)
        │
        ▼
  Apply Agents ─────────► ATS Platforms
  (Greenhouse, Lever,      (Playwright browser automation)
   Workday, Generic)
        │
        ▼
  SQLite Tracker + Notifier (Email / Slack)
```

---

## Tech Stack

### Core Language
**Python 3.11+** — cleaner async support, richer AI/scraping ecosystem

### Key Libraries

| Purpose | Library |
|---|---|
| Browser automation | `playwright` + `playwright-stealth` |
| HTTP requests | `httpx` (async) |
| AI / Cover letters | `anthropic` SDK (Claude 3.5 Sonnet) |
| Resume → PDF | `weasyprint` + Jinja2 HTML templates |
| Database | `sqlite3` (built-in) + `sqlalchemy` |
| Scheduling | `APScheduler` |
| Config parsing | `pyyaml` |
| Email notifications | `smtplib` / `sendgrid` |
| Rate limiting | `tenacity` (retry with backoff) |
| Env management | `python-dotenv` |
| CAPTCHA solving | `2captcha-python` (optional) |

### MCP Servers (for Claude Code orchestration)

| MCP Server | Purpose | Install |
|---|---|---|
| `@playwright/mcp` | Browser automation from Claude Code | `npx @playwright/mcp@latest` |
| `@modelcontextprotocol/server-filesystem` | Read/write files, resume data | Built into Claude Code |
| `@modelcontextprotocol/server-sqlite` | Query applications DB from Claude | `npx @modelcontextprotocol/server-sqlite` |
| `@modelcontextprotocol/server-fetch` | HTTP fetch with JS | `npx @modelcontextprotocol/server-fetch` |
| `mcp-server-requests` | Direct API calls to job boards | via pip |

MCP config → `mcp/mcp_config.json`

### Job Board Sources (Prioritized)

| Source | Type | Remote Filter | Auth Required | Notes |
|---|---|---|---|---|
| **RemoteOK** | Free API | Yes (remote-only) | No | Best starting point |
| **Arbeitnow** | Free API | Yes | No | Visa-friendly tag available |
| **Himalayas** | Free API | Yes | No | High quality remote jobs |
| **Adzuna** | Official API | Yes (`fulltime_remote`) | API key (free) | Global coverage |
| **JSearch** | RapidAPI | Yes | API key (paid) | Aggregates LinkedIn/Indeed/Glassdoor |
| **Greenhouse** | Official API | Filter by tag | No | Apply via API |
| **Lever** | Official API | Filter by tag | No | Apply via API |
| **LinkedIn** | Unofficial/MCP | Yes | Cookie session | High risk — use sparingly |
| **Wellfound** (AngelList) | Scrape | Yes | Account required | Good for startups |
| **Bayt.com** | Scrape (Playwright) | Yes | No (browse) | Largest Arab-world board; UAE/KSA/Lebanon/Egypt |
| **Naukrigulf** | Scrape (Playwright) | Yes | No | Gulf-focused (AE, SA, KW, QA, BH, OM) |
| **Wuzzuf** | Unofficial API | Yes | No | Egypt's top board; regional remote roles |
| **Akhtaboot** | Scrape (Playwright) | Yes | No | Jordan/Levant-focused (JO, LB, PS, IQ) |
| **Tanqeeb** | Public API | Yes | No | AI-powered MENA aggregator |
| **GulfTalent** | Scrape (Playwright) | Yes | No | Premium Gulf roles; heavier bot protection |

---

## File Structure

```
claude-job-agent/
│
├── CLAUDE.md                        ← This file: agent instructions & architecture
├── .env                             ← Secrets (gitignored)
├── .env.example                     ← Template for .env
├── requirements.txt                 ← Python dependencies
├── .gitignore
│
├── config/
│   ├── preferences.yaml             ← Job titles, skills, salary range, blacklists
│   ├── job_boards.yaml              ← Per-board config: rate limits, endpoints, field maps
│   └── ats_field_maps.yaml          ← Form field mappings per ATS (Greenhouse, Lever, Workday)
│
├── data/
│   ├── resume_master.yaml           ← Master resume source of truth (gitignored — copy from resume_master.yaml.example)
│   ├── applications.db              ← SQLite database (auto-created)
│   └── sessions/                    ← Playwright browser session cookies
│
├── src/
│   ├── main.py                      ← CLI entrypoint: search / apply / report commands
│   ├── orchestrator.py              ← Coordinates full pipeline run
│   │
│   ├── agents/
│   │   ├── search_agent.py          ← Queries all configured job sources
│   │   ├── filter_agent.py          ← Scores jobs against preferences + resume
│   │   ├── apply_agent.py           ← Dispatches to correct applicator
│   │   └── cover_letter_agent.py   ← Claude AI cover letter generation
│   │
│   ├── scrapers/
│   │   ├── base_scraper.py          ← Base class: rate limiting, retry, logging
│   │   ├── remoteok.py              ← RemoteOK JSON API
│   │   ├── arbeitnow.py             ← Arbeitnow API
│   │   ├── himalayas.py             ← Himalayas API
│   │   ├── adzuna.py                ← Adzuna API (requires key)
│   │   ├── jsearch.py               ← JSearch via RapidAPI (requires key)
│   │   ├── wellfound.py             ← Wellfound browser scraper (Playwright)
│   │   ├── bayt.py                  ← Bayt.com Playwright scraper (MENA)
│   │   ├── naukrigulf.py            ← Naukrigulf Playwright scraper (GCC)
│   │   ├── wuzzuf.py                ← Wuzzuf unofficial API (Egypt/MENA)
│   │   ├── akhtaboot.py             ← Akhtaboot Playwright scraper (Levant)
│   │   ├── tanqeeb.py               ← Tanqeeb public API (MENA aggregator)
│   │   └── gulftalent.py            ← GulfTalent Playwright scraper (GCC)
│   │
│   ├── applicators/
│   │   ├── base_applicator.py       ← Base: uploads files, fills fields, submits
│   │   ├── greenhouse.py            ← Greenhouse Apply API + form fallback
│   │   ├── lever.py                 ← Lever Apply API + form fallback
│   │   ├── workday.py               ← Workday browser automation (complex)
│   │   └── generic_form.py          ← Generic HTML form submission via Playwright
│   │
│   ├── resume/
│   │   ├── builder.py               ← Renders resume_master.yaml → HTML → PDF
│   │   └── templates/
│   │       ├── resume.html.j2       ← Jinja2 resume template
│   │       └── cover_letter.html.j2 ← Jinja2 cover letter template
│   │
│   ├── db/
│   │   ├── models.py                ← SQLAlchemy models: Job, Application, Company
│   │   └── tracker.py               ← CRUD: log_job(), update_status(), get_stats()
│   │
│   └── utils/
│       ├── rate_limiter.py          ← Token bucket + tenacity retry decorator
│       ├── proxy_manager.py         ← Proxy pool rotation
│       ├── captcha_solver.py        ← 2captcha integration (optional)
│       └── notifier.py              ← Email + Slack/Discord alerts
│
├── mcp/
│   └── mcp_config.json              ← MCP server configuration for Claude Code
│
├── output/
│   ├── resumes/                     ← Generated resume PDFs
│   ├── cover_letters/               ← Generated cover letter PDFs
│   └── logs/                        ← Structured application logs (JSON)
│
└── tests/
    ├── test_scrapers.py
    ├── test_applicators.py
    └── test_cover_letter.py
```

---

## Database Schema (SQLite)

```sql
-- Jobs discovered from job boards
CREATE TABLE jobs (
    id            TEXT PRIMARY KEY,   -- board_name:job_id
    title         TEXT,
    company       TEXT,
    url           TEXT,
    source        TEXT,               -- remoteok, adzuna, etc.
    location      TEXT,
    salary_min    INTEGER,
    salary_max    INTEGER,
    description   TEXT,
    tags          TEXT,               -- JSON array
    remote_type   TEXT,               -- fully_remote, hybrid, unknown
    score         REAL,               -- AI relevance score 0–100
    discovered_at TIMESTAMP,
    status        TEXT DEFAULT 'found' -- found|scored|skipped|applied|failed
);

-- Application submissions
CREATE TABLE applications (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        TEXT REFERENCES jobs(id),
    applied_at    TIMESTAMP,
    ats_type      TEXT,               -- greenhouse, lever, workday, generic
    cover_letter  TEXT,               -- path to generated PDF
    resume_path   TEXT,
    status        TEXT DEFAULT 'submitted', -- submitted|confirmed|rejected|interview|offer
    notes         TEXT
);
```

---

## Configuration Files

### `config/preferences.yaml`
```yaml
target_roles:
  - "Software Engineer"
  - "Full Stack Developer"
  - "AI Engineer"
  - "Frontend Developer"
  - "Backend Developer"
  - "Data Engineer"

required_keywords:
  - remote

preferred_keywords:
  - React
  - Node.js
  - Python
  - AI
  - TypeScript

blacklisted_keywords:
  - "US only"
  - "US citizens"
  - "must be authorized to work"
  - "clearance required"
  - "on-site"
  - "hybrid only"

salary:
  min_usd_annual: 60000

max_applications_per_run: 10
score_threshold: 65          # Only apply to jobs scoring above this

notifications:
  email: "your_email@example.com"
  slack_webhook: ""           # Optional
```

---

## Run Commands

```bash
# Install dependencies
pip install -r requirements.txt
playwright install chrome

# Search for new jobs (no applying)
python src/main.py search

# Score and filter already-found jobs
python src/main.py score

# Review top matches before applying
python src/main.py review

# Apply to top-scored, not-yet-applied jobs
python src/main.py apply

# Full pipeline: search → score → apply
python src/main.py run

# Show application stats
python src/main.py stats

# Schedule daily runs at 9am
python src/main.py schedule --cron "0 9 * * *"
```

---

## Implementation Phases

### Phase 1 — Foundation (Start Here)
- [ ] Set up project structure and install dependencies
- [ ] Implement `data/` DB models and tracker
- [ ] Build RemoteOK scraper (free, no auth, safe to test with)
- [ ] Build Arbeitnow + Himalayas scrapers (free APIs)
- [ ] CLI with `search` and `stats` commands

### Phase 2 — Intelligence
- [ ] Implement `filter_agent.py` — score jobs via Claude API against preferences + resume
- [ ] Implement `cover_letter_agent.py` — generate tailored letters per job
- [ ] Build `resume/builder.py` — render PDF from `resume_master.yaml`

### Phase 3 — Application
- [ ] Implement Greenhouse applicator (official API)
- [ ] Implement Lever applicator (official API)
- [ ] Generic form applicator via Playwright (fallback)
- [ ] Add CAPTCHA solver integration

### Phase 4 — Scale & Monitor
- [ ] Add JSearch (RapidAPI) for LinkedIn/Indeed coverage
- [ ] Add Wellfound scraper
- [ ] Proxy rotation + session management
- [ ] Notification system (email/Slack)
- [ ] APScheduler for daily automated runs
- [ ] Dashboard / reporting

---

## MCP Setup for Claude Code

Add to your Claude Code settings (`.claude/settings.json`):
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

This lets you:
- Use the **Playwright MCP** to browse job boards and fill forms from within Claude Code conversations
- Query the **SQLite MCP** to ask "how many jobs did I apply to this week?"
- Use **Fetch MCP** to call job board APIs directly from Claude prompts

---

## Security Notes
- Never commit `.env` — all API keys go there
- Use `python-dotenv` to load secrets at runtime
- Browser session cookies stored in `data/sessions/` — treat as sensitive
- `data/resume_master.yaml` contains PII — it is gitignored; use `data/resume_master.yaml.example` as your template

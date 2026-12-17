# Multi-Agent Job Search Assistant

A local AI-powered career assistant built with CrewAI, Ollama, Python, Supabase and Telegram. It discovers job opportunities, checks source evidence, ranks vacancies against a CV and prepares tailored application drafts for human review.

## Architecture

```mermaid
flowchart LR
    A[DDGS search] --> B[Source verification]
    B -->|Uncertain| C[Manual review leads]
    B -->|Source-backed| D[CrewAI CV analyst]
    E[Local CV] --> D
    D -->|Above threshold| F[CrewAI application writer]
    E --> F
    F --> G[Quality checks and PDFs]
    G --> H[Local approval queue]
    H --> I[Private Telegram review]
    I -->|Explicit approval| J[Gmail send]
    I -->|Manual application| K[Employer portal]
    B --> L[(Supabase job history)]
    H --> L
```

### Key capabilities

- Source-backed vacancy verification using JSON-LD, official HTML and supported posting APIs. Ambiguous listings go to manual review; explicit closures and expired deadlines are rejected.
- Separate CrewAI agents for evidence-based CV scoring and tailored cover-letter writing, with structured Pydantic output.
- Local Ollama inference, French and English letters, deterministic PDF formatting and quality validation.
- Supabase job tracking, duplicate detection and a persistent SQLite approval queue.
- Owner-only Telegram commands for reviewing drafts, approving specific emails and tracking manual applications.
- Optional Gmail OAuth send-only integration and macOS scheduling; browser assistance never clicks Submit.

**Human-in-the-loop:** The search process never sends job applications. A specific email preview, recipient and attachments require owner approval before sending. Review every draft and verify the vacancy and recipient.

## Quick start

Supported development environment: Python 3.11/3.12 on macOS or Linux, with Ollama installed. The launchd scheduler is macOS-only.

```bash
git clone https://github.com/GhinwaFAKIH/multi-agent-job-search-assistant.git
cd multi-agent-job-search-assistant
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
mkdir -p data
ollama pull llama3.2
```

1. Place your own selectable-text PDF CV in `data/cv.pdf` (or configure `CV_PATH`).
2. Create a dedicated Supabase project and use the optional `schema.sql` to bootstrap its jobs table. Configure the URL and service-role key in your **local** .env file. Never commit this key or use it in a client-side app.
3. Configure your candidate name and optional French/English CV paths in .env.
4. Customize search queries in `search_tool.py` and location criteria in `matching.py`; the included example targets AI and research jobs in France and Europe.

```bash
python main.py --check
python main.py
# or inspect one listing:
python main.py --url 'https://example.org/jobs/123'
```

## Optional review and delivery integrations

- Telegram: create a bot with BotFather, set its token and your private numeric chat ID in .env, then run `python telegram_bot.py`. Use /help, /pending and /review ID. Use /email ID ADDRESS only after verifying the address and review the complete preview before approval.
- Gmail: configure a desktop OAuth client with Gmail API enabled; store the credentials locally as `gmail_credentials.json`. Run `python gmail_sender.py authorize`. The OAuth token is stored in ignored local state.
- Optional browser helper: install `requirements-browser.txt` and run `playwright install chromium`. See `browser_apply.py` for usage; submission remains manual.
- macOS: after manual testing, run `python scheduler.py install` to schedule daily searches and the private Telegram bot. Run `python scheduler.py uninstall` to stop scheduling.

## Testing

```bash
python -m unittest test_workflow test_source_upgrade -v
```

These are offline regression tests with synthetic fixtures and mocked search and application delivery. Real listings may be inaccessible or change; no matching result guarantees the job is still open. This is a personal portfolio prototype, not a hosted production service.

## Privacy

The public repository contains source code, configuration templates and synthetic tests only. CVs, credentials, local database state and application history are excluded. Ollama inference runs locally; job tracking data is stored in configured Supabase, and optional Telegram and Gmail integrations transmit reviewed application documents to those services. Use only with your own account and opt in to each integration.

## Technology

Python · CrewAI · Ollama · DDGS · Pydantic · Supabase/PostgreSQL · SQLite · Telegram Bot API · Gmail OAuth · ReportLab · Playwright

# Cold Email Outreach Agent

Reads `leads.csv`, classifies each lead into a role, generates a personalised
cold email via the Anthropic API, and sends it via Gmail SMTP with the correct
resume attached.

---

## Project layout

```
cold_mail_agent/
├── agent.py          — main script
├── leads.csv         — your lead list
├── requirements.txt
├── .env.example      — copy to .env and fill in
├── sent_log.json     — auto-created; tracks sent addresses
├── agent.log         — auto-created; full activity log
└── resumes/
    ├── data_science_intern_resume.pdf
    └── aiml_intern_resume.pdf
```

---

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Drop your resume PDFs into `resumes/`

```
resumes/data_science_intern_resume.pdf
resumes/aiml_intern_resume.pdf
```

The agent reads these at startup using **pypdf** — your skills and projects
are extracted automatically and passed to Claude. You do not need to hardcode
anything in `agent.py`.

### 3. Create a Gmail App Password

1. Go to **myaccount.google.com → Security → 2-Step Verification** and ensure
   it is enabled.
2. Visit **myaccount.google.com → Security → App passwords**.
3. Choose *Mail* + *Windows Computer* (or any device name) and click
   **Generate**.
4. Copy the 16-character password shown — you will not see it again.

### 4. Fill in `.env`

```bash
cp .env.example .env
```

Edit `.env`:

```
SENDER_NAME=Your Full Name
SENDER_EMAIL=you@gmail.com
GMAIL_APP_PASS=xxxx xxxx xxxx xxxx
ANTHROPIC_API_KEY=sk-ant-...
```

---

## Running

### Dry run (safe — no emails sent)

```bash
python agent.py --dry-run
```

Prints every generated email to the console so you can review quality before
sending.

### Send up to N emails (good for testing)

```bash
python agent.py --limit 5
```

### Send to all eligible leads

```bash
python agent.py
```

### Combine flags

```bash
python agent.py --dry-run --limit 10
```

---

## How leads are classified

| Condition | Role assigned |
|---|---|
| Title contains AI / ML / machine learning / NLP / computer vision / deep learning | AI/ML Intern |
| Title contains data / analytics / analyst / research | Data Science Intern |
| Industry is Data Infrastructure and Analytics / Business Consulting / IT Services | Data Science Intern |
| Industry is Software Development / Health & Wellness / E-Learning | AI/ML Intern |
| HR / Recruiter / TA title at any tech company | Data Science Intern |
| Benefits / admin / payroll title | **Skipped** |
| Email missing or Verification status = "invalid" | **Skipped** |

---

## Re-runs and deduplication

Sent addresses are stored in `sent_log.json`. Re-running the agent will skip
any address already in that file — you will never double-send.

---

## Logs

All activity is written to both stdout and `agent.log`:

```
2025-05-13 12:00:01  INFO     Loaded 7 leads. 0 already sent.
2025-05-13 12:00:02  INFO     Generating  [Data Science Intern]  Jane <jane@acme.com> @ Acme Analytics
2025-05-13 12:00:05  INFO     SENT  <jane@acme.com>  subject='Acme Analytics Data Science Chat?'
2025-05-13 12:00:07  INFO     SKIP [invalid]  John <j.doe@insightsinc.com>
```

"""
Cold Email Outreach Agent
Reads leads.csv, classifies each lead, generates a personalised email via
Gemini, and sends it via Gmail SMTP with the matching resume attached.

Usage:
    python agent.py [--dry-run] [--limit N]
"""

import argparse
import csv
import json
import logging
import os
import smtplib
import sys
import time
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from groq import Groq
from dotenv import load_dotenv
from pypdf import PdfReader

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).parent
LEADS_CSV = BASE_DIR / "leads.csv"
SENT_LOG = BASE_DIR / "sent_log.json"
LOG_FILE = BASE_DIR / "agent.log"
RESUME_PATHS = {
    "ds": BASE_DIR / "resumes" / "Vruthula_Shruthi_DataScience_Intern.pdf",
    "aiml": BASE_DIR / "resumes" / "Vruthula_Shruthi_AI_ML_Intern.pdf",
}

# ---------------------------------------------------------------------------
# Logging — console + file
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Role classification
# ---------------------------------------------------------------------------
AIML_TITLE_KEYWORDS = {
    "ai", "ml", "machine learning", "nlp", "natural language",
    "computer vision", "deep learning", "llm", "generative",
}
DS_TITLE_KEYWORDS = {
    "data", "analytics", "analyst", "research", "scientist",
}
DS_INDUSTRIES = {
    "data infrastructure and analytics",
    "business consulting and services",
    "it services and it consulting",
}
AIML_INDUSTRIES = {
    "software development",
    "health, wellness and fitness",
    "e-learning",
}
RECRUITER_TITLE_KEYWORDS = {"hr", "recruiter", "recruiting", "talent", "people ops", "human resource"}
SKIP_TITLE_KEYWORDS = {"benefits", "payroll", "admin", "administrative", "office manager", "facilities"}


def classify_lead(title: str, industry: str) -> str | None:
    """Return 'ds', 'aiml', or None (skip)."""
    t = title.lower()
    ind = industry.lower()

    # Hard skip
    if any(k in t for k in SKIP_TITLE_KEYWORDS):
        return None

    # AI/ML by title
    if any(k in t for k in AIML_TITLE_KEYWORDS):
        return "aiml"

    # DS by title
    if any(k in t for k in DS_TITLE_KEYWORDS):
        return "ds"

    # Recruiter / TA at a tech company → DS (broad outreach)
    if any(k in t for k in RECRUITER_TITLE_KEYWORDS):
        return "ds"

    # Fallback to industry
    if ind in DS_INDUSTRIES:
        return "ds"
    if ind in AIML_INDUSTRIES:
        return "aiml"

    return None


# ---------------------------------------------------------------------------
# Resume text extraction
# ---------------------------------------------------------------------------

def extract_pdf_text(path: Path) -> str:
    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages).strip()


def load_resume_texts() -> dict[str, str]:
    texts: dict[str, str] = {}
    for role, path in RESUME_PATHS.items():
        if not path.exists():
            log.warning("Resume not found: %s — emails for role '%s' will be skipped", path, role)
            texts[role] = ""
        else:
            texts[role] = extract_pdf_text(path)
            log.info("Loaded resume for '%s' (%d chars) from %s", role, len(texts[role]), path.name)
    return texts


# ---------------------------------------------------------------------------
# Email generation via Groq API
# ---------------------------------------------------------------------------
ROLE_LABEL = {"ds": "Data Science Intern", "aiml": "AI/ML Intern"}

SYSTEM_PROMPT_TEMPLATE = """\
You are a sharp, concise cold-email writer helping a university student land \
an internship. You write plain-text emails only — no markdown, no bullet lists, \
no HTML.

Here is the candidate's resume. Use ONLY the skills, projects, and experience \
mentioned in it — do not invent or add anything:

<resume>
{resume_text}
</resume>

Email format to follow exactly:

Subject: [Personalised — concise, under 10 words, mentions company name]

Hi [First name / "Hiring Team" if name unavailable],

[1–2 sentences: a specific, genuine observation about what [Company] does or \
builds — inferred from their industry and company name. Do not use generic praise.]

[2–3 sentences: connect 1–2 of the candidate's most relevant skills or projects \
directly to what this company likely needs. Be specific, not generic.]

[1 sentence: a clear, low-pressure ask — a 15-minute call or a reply to discuss \
further.]

Best,
{sender_name}
(Resume attached)

Rules:
- Under 200 words total (body only, excluding subject line).
- Plain text only.
- No buzzwords: do not use "leverage", "synergy", "passion", "excited to", \
"I came across", or hollow openers like "I hope this email finds you well".
- Return ONLY valid JSON with exactly two keys: "subject" and "body".
  Example: {{"subject": "...", "body": "..."}}
- Do not wrap the JSON in markdown code fences.
"""

USER_PROMPT_TEMPLATE = """\
Write a cold email for the following lead.

Candidate is applying for: {role_label}
Lead details:
  First name : {first_name}
  Full name  : {full_name}
  Job title  : {title}
  Company    : {company}
  Industry   : {industry}
  Department : {department}
  Company size: {company_size}
"""


def generate_email(
    client: Groq,
    lead: dict,
    role: str,
    resume_text: str,
    sender_name: str,
) -> dict:
    system = SYSTEM_PROMPT_TEMPLATE.format(
        resume_text=resume_text,
        sender_name=sender_name,
    )
    user = USER_PROMPT_TEMPLATE.format(
        role_label=ROLE_LABEL[role],
        first_name=lead.get("First name", "").strip() or "Hiring Team",
        full_name=lead.get("Full name", "").strip(),
        title=lead.get("Job title", "").strip(),
        company=lead.get("Company", "").strip(),
        industry=lead.get("Industry", "").strip(),
        department=lead.get("Department", "").strip(),
        company_size=lead.get("Company size", "").strip(),
    )

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        max_tokens=600,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    raw = response.choices[0].message.content.strip()

    # Strip accidental code fences
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()

    return json.loads(raw)


# ---------------------------------------------------------------------------
# Gmail SMTP sending
# ---------------------------------------------------------------------------

def send_email(
    sender_email: str,
    app_password: str,
    recipient: str,
    subject: str,
    body: str,
    resume_path: Path,
) -> None:
    msg = MIMEMultipart()
    msg["From"] = sender_email
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    with open(resume_path, "rb") as f:
        part = MIMEApplication(f.read(), Name=resume_path.name)
    part["Content-Disposition"] = f'attachment; filename="{resume_path.name}"'
    msg.attach(part)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(sender_email, app_password)
        smtp.sendmail(sender_email, recipient, msg.as_string())


# ---------------------------------------------------------------------------
# Sent-log helpers
# ---------------------------------------------------------------------------

def load_sent_log() -> set:
    if SENT_LOG.exists():
        with open(SENT_LOG, encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("sent", []))
    return set()


def save_sent_log(sent: set) -> None:
    with open(SENT_LOG, "w", encoding="utf-8") as f:
        json.dump({"sent": sorted(sent)}, f, indent=2)


# ---------------------------------------------------------------------------
# CSV loading
# ---------------------------------------------------------------------------

def load_leads(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cold email outreach agent")
    parser.add_argument("--dry-run", action="store_true", help="Generate emails but do not send")
    parser.add_argument("--limit", type=int, default=None, metavar="N", help="Stop after N emails")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    load_dotenv()

    sender_name = os.environ["SENDER_NAME"]
    sender_email = os.environ["SENDER_EMAIL"]
    gmail_pass = os.environ["GMAIL_APP_PASS"]
    api_key = os.environ["GROQ_API_KEY"]

    if args.dry_run:
        log.info("DRY RUN — emails will be generated but not sent.")

    # Load resumes once at startup
    resume_texts = load_resume_texts()

    # Abort early if both resumes are missing
    if not any(resume_texts.values()):
        log.error("No resume PDFs found in resumes/. Aborting.")
        sys.exit(1)

    client = Groq(api_key=api_key)
    leads = load_leads(LEADS_CSV)
    sent = load_sent_log()

    log.info("Loaded %d leads. %d already sent.", len(leads), len(sent))

    count = 0
    for lead in leads:
        if args.limit is not None and count >= args.limit:
            log.info("Reached --limit %d, stopping.", args.limit)
            break

        email_addr = (lead.get("Email address") or "").strip()
        verification = (lead.get("Verification status") or "").strip().lower()
        title = (lead.get("Job title") or "").strip()
        company = (lead.get("Company") or "").strip()
        industry = (lead.get("Industry") or "").strip()
        first_name = (lead.get("First name") or "").strip()

        # --- Skip checks ---
        if not email_addr:
            log.info("SKIP [no email]  %s @ %s", title, company)
            continue
        if verification == "invalid":
            log.info("SKIP [invalid]   %s <%s>", first_name, email_addr)
            continue
        if email_addr in sent:
            log.info("SKIP [sent]      <%s>", email_addr)
            continue

        role = classify_lead(title, industry)
        if role is None:
            log.info("SKIP [no role]   %s @ %s", title, company)
            continue

        resume_text = resume_texts.get(role, "")
        if not resume_text:
            log.warning("SKIP [no resume] role=%s  <%s>", role, email_addr)
            continue

        log.info("Generating  [%s]  %s <%s> @ %s", ROLE_LABEL[role], first_name, email_addr, company)
        try:
            result = generate_email(client, lead, role, resume_text, sender_name)
        except (json.JSONDecodeError, KeyError, Exception) as exc:
            log.error("Generation failed for <%s>: %s", email_addr, exc)
            continue

        subject = result["subject"]
        body = result["body"]

        if args.dry_run:
            print("\n" + "=" * 72)
            print(f"TO      : {email_addr}")
            print(f"ROLE    : {ROLE_LABEL[role]}")
            print(f"SUBJECT : {subject}")
            print("-" * 72)
            print(body)
            print("=" * 72)
            count += 1
            continue

        resume_path = RESUME_PATHS[role]
        try:
            send_email(sender_email, gmail_pass, email_addr, subject, body, resume_path)
            log.info("SENT             <%s>  subject=%r", email_addr, subject)
            sent.add(email_addr)
            save_sent_log(sent)
            count += 1
            time.sleep(2)
        except smtplib.SMTPException as exc:
            log.error("Send failed for <%s>: %s", email_addr, exc)

    log.info("Done. %d email(s) %s.", count, "generated" if args.dry_run else "sent")


if __name__ == "__main__":
    main()

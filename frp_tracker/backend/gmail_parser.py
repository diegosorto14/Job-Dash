import json
import os
import base64
import datetime
import re
import time
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

BASE            = Path(__file__).parent
FRONTEND        = BASE.parent / "frontend" / "src" / "data"
COMPANIES_FILE  = FRONTEND / "companies.json"
STATUS_FILE     = FRONTEND / "app_status.json"
CUSTOM_APPS_FILE = FRONTEND / "custom_apps.json"

CLIENT_ID     = os.environ.get("GMAIL_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("GMAIL_CLIENT_SECRET", "")
REFRESH_TOKEN = os.environ.get("GMAIL_REFRESH_TOKEN", "")

STATUS_PRIORITY = ["Offer", "Second Round", "First Round", "Rejected", "Applied"]

KEYWORDS = {
    "Rejected": [
        "we have decided to move forward with other candidates",
        "we will not be moving forward with your application",
        "not selected for",
        "we regret to inform",
        "unfortunately, we",
        "unfortunately we",
        "after careful consideration, we",
        "we won't be moving forward",
        "we are unable to move forward",
        "we have chosen to move forward with other",
        "position has been filled",
        "we have filled this position",
        "not be pursuing your application",
        "decided to pursue other candidates",
        "not moving forward with your candidacy",
        "we're unable to offer you",
        "we are moving forward with other applicants",
        "we've decided to move forward with other",
        "we decided to move forward with other",
        "your application was not selected",
        "not a fit for this role",
        "not a match for",
        "will not be moving forward",
        "have decided not to move forward",
        "we have chosen not to",
        "no longer considering your application",
        "we won't be proceeding",
        "we are not able to move forward",
        "we're not moving forward",
        "this position has been filled",
        "we have filled the position",
        "the position has been filled",
        "we are pursuing other candidates",
        "we will be pursuing other candidates",
        "we have selected other candidates",
        "not selected to move forward",
        "your background does not meet",
        "your qualifications do not match",
        "we will not be able to offer you",
        "we are not in a position to offer",
        "we cannot offer you a position",
        "we have decided not to proceed",
    ],
    "Offer": [
        "pleased to offer you",
        "offer of employment",
        "offer letter",
        "we are excited to offer",
        "congratulations! we would like to offer",
        "welcome to the team",
        "excited to welcome you",
        "we'd like to extend an offer",
        "we are delighted to offer",
        "we are happy to offer",
        "formal offer",
        "contingent offer",
        "we would like to officially offer",
        "pleased to extend an offer",
        "congratulations on your offer",
    ],
    "Second Round": [
        "final round",
        "second round interview",
        "superday",
        "in-person interview",
        "on-site interview",
        "onsite interview",
        "final interview",
        "we'd like to invite you to our final",
        "advance to the next stage",
        "invited to our assessment center",
        "second interview",
        "next round of interviews",
        "move you to the next round",
        "advancing to the next round",
        "invited to our final round",
        "case interview",
        "virtual final round",
    ],
    "First Round": [
        "we'd like to schedule an interview",
        "we would like to invite you to interview",
        "schedule a call",
        "phone screen",
        "phone interview",
        "video interview",
        "hirevue",
        "we are impressed with your background",
        "moving forward with your application",
        "next steps in our process",
        "we'd like to learn more about you",
        "invited to complete an online assessment",
        "complete our online assessment",
        "take our online assessment",
        "we'd like to move forward",
        "advance to the interview",
        "we would like to speak with you",
        "we'd love to connect",
        "we'd like to set up a call",
        "we would like to schedule a call",
        "you've been selected to interview",
        "you have been selected to interview",
        "congratulations, you've been selected",
        "pleased to invite you to interview",
        "we are moving you forward",
        "we are excited to move forward",
        "complete a video interview",
        "record a video interview",
        "spark hire",
        "one-way video",
        "one way video interview",
        "pymetrics",
        "codility",
        "hackerrank",
        "online assessment",
    ],
    "Applied": [
        "thank you for applying",
        "application received",
        "we received your application",
        "your application has been submitted",
        "successfully submitted your application",
        "application confirmation",
        "we have received your application",
        "your application for",
        "thank you for submitting your application",
        "thank you for your application",
        "your application is under review",
        "we have received your resume",
        "thank you for expressing interest",
        "your candidacy is being reviewed",
        "congratulations on your application",
        "congratulations on applying",
        "we are pleased to confirm your application",
        "you have successfully applied",
        "your application is complete",
        "we look forward to reviewing your application",
        "we look forward to reviewing your candidacy",
        "your submission has been received",
        "we have received your submission",
        "your profile has been submitted",
        "you've applied to",
        "you have applied to",
        "application submitted successfully",
        "thanks for applying",
        "thanks for your application",
        "we got your application",
        "your application is being reviewed",
        "we will review your application",
        "your resume has been received",
        "we have received your profile",
    ],
}

STRONG_CONFIRMATION_PHRASES = [
    "thank you for applying",
    "application received",
    "we received your application",
    "your application has been submitted",
    "successfully submitted your application",
    "application confirmation",
    "we have received your application",
    "thank you for submitting your application",
]

RELAY_DOMAINS = {
    "emailrelay.io", "sendgrid.net", "mailchimp.com", "mandrillapp.com",
    "mailgun.org", "amazonses.com", "sparkpostmail.com", "postmarkapp.com",
    "mcsv.net", "list-manage.com", "constantcontact.com", "exacttarget.com",
    "salesforce.com", "marketo.com", "hubspot.com", "intercom.io",
    "reply.io", "outreach.io", "salesloft.com",
}

FREEMAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
    "icloud.com", "aol.com", "protonmail.com",
}

ATS_PLATFORMS = {
    "workday", "greenhouse", "lever", "taleo", "icims", "jobvite",
    "bamboohr", "successfactors", "oracle hcm", "oracle", "servicenow",
    "service now", "smartrecruiters", "jazz hr", "jazzhr", "breezy hr",
    "recruitee", "ashby", "rippling", "adp", "paylocity", "paychex",
    "myworkdayjobs", "ultipro", "ukg", "kronos", "cornerstone",
}

REJECT_SUBJECTS = [
    "complete your", "finish your application", "don't forget to apply",
    "you left something behind", "your application is incomplete",
    "reminder: your application", "action required:", "action needed:",
    "emailrelay", "unsubscribe", "verify your email", "confirm your email",
    "please verify", "account verification",
    "applicant hub", "applicant portal", "candidate portal", "career portal",
    "welcome to your account", "your account has been created",
]

NON_JOB_SENDERS = [
    "credit", "bank", "card", "alert", "statement", "payment", "invoice",
    "receipt", "order", "shipping", "delivery", "promo", "newsletter",
    "noreply@apple.com", "no-reply@apple.com", "appleid", "icloud",
    "subscri", "unsubscri", "marketing", "notification",
]

SECTOR_HINTS = {
    "Banking & Financial Services": ["bank","capital","financial","asset management","investment","securities","wealth","insurance","credit","lending"],
    "Tech & Media": ["tech","software","digital","media","cloud","data","ai","intelligence","network","systems"],
    "Healthcare & Pharma": ["health","pharma","medical","biotech","clinical","hospital","care"],
    "Consumer Goods & Retail": ["consumer","retail","brand","foods","beverage","apparel","fashion"],
    "Energy & Utilities": ["energy","oil","gas","power","utility","electric","renewable"],
    "Industrials & Manufacturing": ["industrial","manufacturing","aerospace","defense","engineering","logistics","supply"],
    "Real Estate & REITs": ["real estate","reit","property","realty"],
}


# ── Gmail connection ──────────────────────────────────────────────────────────

def get_gmail_service():
    creds = Credentials(
        token=None,
        refresh_token=REFRESH_TOKEN,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        scopes=["https://mail.google.com/"],
    )
    creds.refresh(Request())
    return build("gmail", "v1", credentials=creds)


def fetch_recent_emails(service, days=3):
    after = int((datetime.datetime.now() - datetime.timedelta(days=days)).timestamp())
    query = (
        f"after:{after} "
        "(subject:application OR subject:interview OR subject:offer OR "
        "subject:\"thank you for applying\" OR subject:\"application received\" OR "
        "subject:\"we received your application\" OR subject:hirevue OR "
        "subject:\"phone screen\" OR subject:rejected OR subject:\"next steps\")"
    )
    results = service.users().messages().list(
        userId="me",
        q=query,
        maxResults=200
    ).execute()
    messages = results.get("messages", [])

    emails = []
    for i, msg in enumerate(messages):
        if i > 0 and i % 10 == 0:
            time.sleep(1)
        m = service.users().messages().get(userId="me", id=msg["id"], format="full").execute()
        headers = {h["name"].lower(): h["value"] for h in m["payload"].get("headers", [])}
        emails.append({
            "id":      msg["id"],
            "subject": headers.get("subject", ""),
            "from":    headers.get("from", ""),
            "snippet": m.get("snippet", ""),
            "body":    _extract_body(m["payload"]),
        })
    return emails


def _extract_body(payload):
    if payload.get("mimeType") == "text/plain":
        data = payload.get("body", {}).get("data", "")
        if data:
            return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
    for part in payload.get("parts", []):
        result = _extract_body(part)
        if result:
            return result
    return ""


# ── Classification ────────────────────────────────────────────────────────────

def classify_email(email_text):
    text = email_text.lower()
    for status in STATUS_PRIORITY:
        for phrase in KEYWORDS[status]:
            if phrase in text:
                return status
    return None


def is_job_email(email):
    sender  = email["from"].lower()
    subject = email["subject"].lower()
    body    = (email.get("body", "") + " " + email.get("snippet", "")).lower()
    full    = sender + " " + subject + " " + body

    for kw in NON_JOB_SENDERS:
        if kw in sender:
            return False

    domain_match = re.search(r'@([\w.-]+)', sender)
    sender_domain = domain_match.group(1) if domain_match else ""

    if sender_domain in RELAY_DOMAINS:
        return False
    for d in RELAY_DOMAINS:
        if sender_domain.endswith("." + d):
            return False

    for phrase in REJECT_SUBJECTS:
        if phrase in subject:
            return False

    JOB_SUBJECT_KEYWORDS = [
        "application", "apply", "applied", "applicant", "position", "role",
        "interview", "candidate", "recruiting", "recruitment", "hiring",
        "job", "career", "program", "offer", "internship",
        "thank you for applying", "we received your application",
    ]
    for kw in JOB_SUBJECT_KEYWORDS:
        if kw in full:
            return True
    return False


# ── Company matching ──────────────────────────────────────────────────────────

def _build_patterns(co):
    name = co["company"].lower()
    short = re.sub(
        r'\s*(inc\.?|corp\.?|llc\.?|ltd\.?|group|holdings|&\s*co\.?|'
        r'laboratories|lab|solutions|technologies|systems|services|financial|capital)$',
        '', name
    ).strip()

    if len(short) < 4:
        return short, []

    pats = [
        re.compile(r'\b' + re.escape(short) + r'\b'),
        re.compile(r'\b' + re.escape(name) + r'\b'),
        re.compile(re.escape(short.replace(' ', ''))),
    ]
    first_word = short.split()[0] if short.split() else ""
    if len(first_word) >= 5:
        pats.append(re.compile(r'\b' + re.escape(first_word) + r'\b'))
    return short, pats


def _matches(pats, text):
    for p in pats:
        if p.search(text):
            return True
    return False


def _extract_workday_company(domain):
    m = re.match(r'^([\w-]+)\.wd\d+\.myworkdayjobs\.com$', domain)
    if m:
        return m.group(1).replace('-', ' ').replace('_', ' ')
    return None


def match_company(email, companies):
    sender  = email["from"].lower()
    subject = email["subject"].lower()
    body    = (email.get("body", "") + " " + email.get("snippet", "")).lower()

    domain_m      = re.search(r'@([\w.-]+)', sender)
    sender_domain = domain_m.group(1) if domain_m else ""
    sender_name   = re.sub(r'<.*?>', '', sender).strip().strip('"')

    workday_co = _extract_workday_company(sender_domain)
    if workday_co:
        sender_domain = workday_co + " " + sender_domain

    confirmed = False
    for phrase in STRONG_CONFIRMATION_PHRASES:
        if phrase in body or phrase in subject:
            confirmed = True
            break

    domain_hits, name_hits, subject_hits, body_hits = [], [], [], []

    for co in companies:
        short, pats = _build_patterns(co)
        if not pats:
            continue

        if _matches(pats, sender_domain):
            domain_hits.append(co["id"])
        elif _matches(pats, sender_name):
            name_hits.append(co["id"])
        elif confirmed and _matches(pats, subject):
            subject_hits.append(co["id"])
        elif confirmed and _matches(pats, body):
            body_hits.append(co["id"])

    if len(domain_hits) == 1:
        return domain_hits
    if len(domain_hits) > 1:
        return []

    if len(name_hits) == 1:
        return name_hits
    if len(name_hits) > 1:
        return []

    if len(subject_hits) == 1:
        return subject_hits
    if len(subject_hits) > 1:
        return []

    if len(body_hits) == 1:
        return body_hits

    return []


# ── Helpers ───────────────────────────────────────────────────────────────────

def extract_sender_company(email):
    frm = email["from"]
    match = re.match(r'^"?([^"<]+)"?\s*<', frm)
    if match:
        name = match.group(1).strip()
        name = re.sub(r'\s*(recruiting|careers|talent|hr|noreply|no-reply|jobs|hiring).*$', '', name, flags=re.I).strip()
        if len(name) > 2:
            return name
    domain_match = re.search(r'@([\w-]+)\.(com|org|net|io|co)', frm.lower())
    if domain_match:
        return domain_match.group(1).replace('-', ' ').replace('_', ' ').title()
    return None


def guess_sector(text):
    t = text.lower()
    for sector, hints in SECTOR_HINTS.items():
        for hint in hints:
            if hint in t:
                return sector
    return "Other"


def extract_interview_details(email):
    body    = email.get("body", "")
    subject = email.get("subject", "")
    full    = subject + " " + body

    date_str = None
    date_patterns = [
        r'\b((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:st|nd|rd|th)?,?\s*\d{4})\b',
        r'\b((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*,?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s*\d{4})?)\b',
        r'\b(\d{1,2}/\d{1,2}/\d{4})\b',
        r'\b(\d{4}-\d{2}-\d{2})\b',
    ]
    for pat in date_patterns:
        m = re.search(pat, full, re.I)
        if m:
            date_str = m.group(1).strip()
            break

    time_str = None
    time_m = re.search(r'\b(\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)(?:\s*[A-Z]{1,3}T)?)\b', full)
    if time_m:
        time_str = time_m.group(1).strip()

    t = full.lower()
    if "hirevue" in t:
        fmt = "HireVue (Recorded Video)"
    elif "in-person" in t or "onsite" in t or "on-site" in t:
        fmt = "In-Person"
    elif "zoom" in t or "microsoft teams" in t or "google meet" in t or "video interview" in t:
        fmt = "Video Call"
    elif "phone screen" in t or "phone interview" in t or "phone call" in t:
        fmt = "Phone Screen"
    elif "online assessment" in t or "pymetrics" in t or "codility" in t:
        fmt = "Online Assessment"
    elif "superday" in t or "final round" in t:
        fmt = "Superday / Final Round"
    else:
        fmt = "Interview"

    summary = ""
    if body:
        cleaned = re.sub(r'^(dear\s+[\w\s,]+[.]\s*)', '', body.strip(), flags=re.I)
        cleaned = re.sub(r'(best regards?|sincerely|thank you,?|regards?,?|unsubscribe|privacy policy)[\s\S]*$', '', cleaned, flags=re.I).strip()
        cleaned = re.sub(r'\s+', ' ', cleaned)
        summary = cleaned[:450].strip()
        if len(cleaned) > 450:
            summary += "…"

    return {"date": date_str, "time": time_str, "format": fmt, "summary": summary}


def extract_role_from_subject(subject):
    cleaned = re.sub(
        r'^(thank you for (applying|your application|your interest)|application (received|confirmation|for|submitted)|we received your application (for|to)|your application to|re:|fw:)\s*',
        '', subject, flags=re.I
    ).strip()
    cleaned = re.sub(r'\s+at\s+\S.*$', '', cleaned, flags=re.I).strip()
    return cleaned if len(cleaned) > 3 else subject


# ── Main ──────────────────────────────────────────────────────────────────────

def _load_json(path, default):
    try:
        p = Path(path)
        if p.exists():
            return json.loads(p.read_text())
    except Exception:
        pass
    return default


def _save_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2))


def run_parser():
    if not all([CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN]):
        print("  Gmail credentials not set — skipping parser.")
        return {}

    print("  Connecting to Gmail...")
    service    = get_gmail_service()
    companies  = _load_json(COMPANIES_FILE, [])
    app_status = _load_json(STATUS_FILE, {})
    custom_apps = _load_json(CUSTOM_APPS_FILE, [])
    custom_ids  = {a["_id"] for a in custom_apps}

    emails  = fetch_recent_emails(service, days=120)
    updates = {}
    print(f"  Fetched {len(emails)} emails (120-day window).")

    for email in emails:
        if not is_job_email(email):
            continue

        full_text       = email["subject"] + " " + email["body"] + " " + email["snippet"]
        detected_status = classify_email(full_text)
        if not detected_status:
            continue

        matched_ids = match_company(email, companies)

        if matched_ids:
            for cid in matched_ids:
                key         = str(cid)
                current     = app_status.get(key, {}).get("status", "Not Applied")
                current_pri = STATUS_PRIORITY.index(current) if current in STATUS_PRIORITY else 99
                new_pri     = STATUS_PRIORITY.index(detected_status) if detected_status in STATUS_PRIORITY else 99

                if new_pri < current_pri:
                    entry = {
                        "status":    detected_status,
                        "updated":   datetime.datetime.now().isoformat(timespec="seconds"),
                        "email_sub": email["subject"][:100],
                    }
                    if detected_status in ("First Round", "Second Round", "Offer"):
                        details = extract_interview_details(email)
                        entry["interview"] = details
                        co_name = next((c["company"] for c in companies if c["id"] == cid), key)
                        print(f"  [{co_name}] Interview details — {details['format']}")

                    app_status[key] = entry
                    updates[key]    = detected_status
                    co_name = next((c["company"] for c in companies if c["id"] == cid), key)
                    print(f"  [{co_name}] {current} → {detected_status}")

        else:
            if detected_status != "Applied":
                continue

            strong_hit = False
            for phrase in STRONG_CONFIRMATION_PHRASES:
                if phrase in full_text.lower() or phrase in email["subject"].lower():
                    strong_hit = True
                    break
            if not strong_hit:
                continue

            domain_m = re.search(r'@([\w.-]+)', email["from"].lower())
            sender_domain = domain_m.group(1) if domain_m else ""

            if sender_domain in RELAY_DOMAINS or sender_domain in FREEMAIL_DOMAINS:
                continue
            for d in RELAY_DOMAINS:
                if sender_domain.endswith("." + d):
                    continue

            sender_company = extract_sender_company(email)
            if not sender_company:
                continue

            if sender_company.lower().strip() in ATS_PLATFORMS:
                continue

            email_key = "email_" + re.sub(r'[^a-z0-9]', '_', sender_company.lower())[:40]
            if email_key in custom_ids:
                continue

            role   = extract_role_from_subject(email["subject"])
            sector = guess_sector(full_text)

            new_app = {
                "_id":     email_key,
                "company": sender_company,
                "program": role,
                "sector":  sector,
                "url":     "",
                "opens":   "",
                "closes":  "",
                "notes":   f"Auto-added from email: {email['subject'][:80]}",
                "added":   datetime.datetime.now().isoformat(timespec="seconds"),
                "auto":    True,
            }
            app_status[email_key] = {
                "status":    "Applied",
                "updated":   datetime.datetime.now().isoformat(timespec="seconds"),
                "email_sub": email["subject"][:100],
            }
            custom_apps.append(new_app)
            custom_ids.add(email_key)
            print(f"  [NEW] Auto-added: {sender_company} — {role}")

    _save_json(STATUS_FILE, app_status)
    _save_json(CUSTOM_APPS_FILE, custom_apps)
    print(f"  Updated {len(updates)} status(es), {sum(1 for a in custom_apps if a.get('auto'))} auto entries total.")
    return updates


if __name__ == "__main__":
    run_parser()

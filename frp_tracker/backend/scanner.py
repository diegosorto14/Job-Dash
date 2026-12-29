"""
FRP Job Scanner — runs daily via GitHub Actions.
  - Scans Indeed / LinkedIn / Handshake for new FRP postings
  - Sends deadline alerts (7-day warning) for programs closing soon
  - Emails a daily digest and, on Sundays, a weekly summary
"""

import json
import os
import re
import smtplib
import datetime
import time
import random
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# ── Config ────────────────────────────────────────────────────────────────────
EMAIL_TO   = "diego.sorto14@gmail.com"
EMAIL_FROM = "diego.sorto14@gmail.com"
EMAIL_PASS = os.environ.get("GMAIL_APP_PASSWORD", "")

BASE         = Path(__file__).parent
FRONTEND     = BASE.parent / "frontend" / "src" / "data"
SEEN_FILE         = FRONTEND / "seen_jobs.json"
SEEN_COS_FILE     = FRONTEND / "seen_companies.json"  # company-level cooldown
NEW_JOBS_FILE     = FRONTEND / "new_jobs.json"
NEW_PROGRAMS_FILE = FRONTEND / "new_programs.json"
ACTIVITY_LOG      = FRONTEND / "activity_log.json"
COMPANIES_FILE    = FRONTEND / "companies.json"
STATUS_FILE       = FRONTEND / "app_status.json"
CUSTOM_APPS_FILE  = FRONTEND / "custom_apps.json"

MONTH_TO_NUM = {
    "january":1,"february":2,"march":3,"april":4,"may":5,"june":6,
    "july":7,"august":8,"september":9,"october":10,"november":11,"december":12
}

SEARCH_TERMS = [
    # Finance Rotational Programs
    '"finance rotational program" 2027',
    '"finance leadership development program" 2027',
    '"finance leadership development" program 2027',
    '"financial management program" 2027',
    '"finance rotation program" 2027',
    '"financial rotational program" 2027',
    '"finance development program" 2027',
    '"finance associate program" 2027',
    '"finance analyst program" 2027',
    '"FDP" finance rotational 2027',
    '"FLDP" finance 2027',
    'finance rotational program "new grad" 2027',
    'finance leadership program "full time" 2027',
    # FP&A / Financial Analyst new grad
    '"financial analyst" "new grad" 2027',
    '"fp&a analyst" "new grad" 2027',
    '"financial planning" analyst "class of 2027"',
    '"financial analyst" "full time" 2027 entry level',
    '"fp&a" associate "new grad" 2027',
    # Consulting entry level
    '"associate consultant" "new grad" 2027',
    '"business analyst" consulting "new grad" 2027',
    '"analyst" consulting "class of 2027"',
    '"management consulting" analyst "new grad" 2027',
    '"strategy analyst" "new grad" 2027',
    # Business Development Rotational
    '"business development rotational" 2027',
    '"business development program" "new grad" 2027',
    'rotational program "business development" 2027',
    # Broad catch
    'rotational program "new grad" "full time" 2027 finance',
    'entry level analyst "class of 2027" finance consulting',
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

# ── Helpers ───────────────────────────────────────────────────────────────────
def load_json(path, default):
    try:
        p = Path(path)
        if p.exists():
            return json.loads(p.read_text())
    except Exception:
        pass
    return default

def save_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2))

TARGET_KEYWORDS = [
    # Finance Rotational
    "rotational", "rotation program",
    "leadership development program", "ldp",
    "finance development program", "fdp",
    "finance leadership development", "fldp",
    "finance rotational", "finance rotation",
    "finance associate program",
    "fp&a rotational", "frap", "afrp",
    # FP&A / Financial Analyst new grad
    "financial analyst", "fp&a analyst",
    "financial planning and analysis",
    "financial planning & analysis",
    "fp&a associate",
    # Consulting entry level
    "associate consultant",
    "business analyst",
    "management consulting",
    "strategy analyst",
    "consulting analyst",
    # Business Development Rotational
    "business development rotational",
    "business development program",
    "business development associate",
]

TARGET_BLOCKLIST = [
    "investment banking",
    "summer analyst",
    "internship",
    "intern ",
    "senior",
    "director",
    "manager",
    "vice president",
    " vp ",
    "associate, ",
    "quantitative",
    "data analyst",
    "software",
    "marketing analyst",
    "hr analyst",
    "it analyst",
    "legal analyst",
]

# Keep old name as alias so rest of code doesn't break
ROTATIONAL_KEYWORDS = TARGET_KEYWORDS
ROTATIONAL_BLOCKLIST = TARGET_BLOCKLIST

def is_rotational(title):
    """Return True if title matches any 2027 new-grad target role."""
    t = title.lower()
    if not any(kw in t for kw in TARGET_KEYWORDS):
        return False
    if any(bad in t for bad in TARGET_BLOCKLIST):
        return False
    return True

# Phrases in a job description that confirm this is a 2027-cohort role.
# At least ONE must appear in the fetched page body.
YEAR_CONFIRM_PHRASES = [
    "2027", "class of 2027", "graduating in 2027", "graduate of 2027",
    "start date: 2027", "starting in 2027", "summer 2027", "fall 2027", "june 2027", "july 2027", "august 2027",
]

def verify_year_in_description(job):
    """Fetch the job posting page and confirm a 2027 cohort phrase appears.
    Returns True if confirmed, False if the page loads but no 2027 mention found,
    True (pass-through) if the page is unreachable so we don't silently drop jobs
    due to network issues."""
    url = job.get("link", "")
    if not url or not url.startswith("http"):
        return True  # no URL to check — don't drop it

    # Company-page jobs are already verified via trigger_phrases in check_company_pages
    if job.get("id", "").startswith("cp_"):
        return True

    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        if resp.status_code != 200:
            # Can't reach the page (auth wall, redirect, etc.) — pass through
            return True
        text = resp.text.lower()
        confirmed = any(phrase in text for phrase in YEAR_CONFIRM_PHRASES)
        if not confirmed:
            print(f"  [SKIP — no 2027 in description] {job.get('title','')[:60]} @ {job.get('company','')}")
        return confirmed
    except Exception:
        # Network error — pass through rather than silently drop
        return True

def known_companies():
    companies = load_json(COMPANIES_FILE, [])
    return {c["company"].lower() for c in companies}

def already_applied_companies():
    app_status = load_json(STATUS_FILE, {})
    companies  = load_json(COMPANIES_FILE, [])
    custom_apps = load_json(CUSTOM_APPS_FILE, [])
    applied_statuses = {"Applied", "First Round", "Second Round", "Offer", "Rejected"}
    applied_ids = {cid for cid, v in app_status.items()
                   if v.get("status") in applied_statuses}
    # Companies from the main list
    names = {c["company"].lower() for c in companies if str(c["id"]) in applied_ids}
    # Also include custom apps (email-detected or manually added)
    for app in custom_apps:
        if app_status.get(app["_id"], {}).get("status") in applied_statuses:
            names.add(app["company"].lower())
    return names

# ── Scrapers ──────────────────────────────────────────────────────────────────
def search_indeed(query):
    jobs = []
    try:
        url = f"https://www.indeed.com/jobs?q={requests.utils.quote(query)}&sort=date&fromage=7"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(resp.text, "html.parser")
        for card in soup.select("div.job_seen_beacon")[:8]:
            title_el   = card.select_one("h2.jobTitle span")
            company_el = card.select_one("span[data-testid='company-name']")
            link_el    = card.select_one("a[data-jk]")
            if title_el and company_el and link_el:
                jk = link_el.get("data-jk", "")
                jobs.append({
                    "title":   title_el.get_text(strip=True),
                    "company": company_el.get_text(strip=True),
                    "link":    f"https://www.indeed.com/viewjob?jk={jk}",
                    "source":  "Indeed",
                    "date":    datetime.date.today().isoformat(),
                    "id":      f"indeed_{jk}",
                })
    except Exception as e:
        print(f"  Indeed error: {e}")
    return jobs

def search_linkedin(query):
    """Use LinkedIn's guest jobs API — returns real HTML fragments unlike the
    JS-rendered main search page which always comes back empty to scrapers."""
    jobs = []
    try:
        # Past-week filter (r604800 = 604800 seconds = 7 days) so we catch anything
        # posted in the last week, not just the last 24h which is too narrow for slow
        # posting cycles on rotational programs.
        url = (
            "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
            f"?keywords={requests.utils.quote(query)}"
            "&location=United+States&geoId=103644278"
            "&f_TPR=r604800&start=0"
        )
        resp = requests.get(url, headers=HEADERS, timeout=12)
        soup = BeautifulSoup(resp.text, "html.parser")
        for card in soup.select("li")[:10]:
            title_el   = card.select_one("h3.base-search-card__title")
            company_el = card.select_one("h4.base-search-card__subtitle")
            link_el    = card.select_one("a.base-card__full-link")
            if not (title_el and company_el and link_el):
                continue
            link = link_el.get("href", "").split("?")[0]
            uid  = link.split("-")[-1] if link else str(random.randint(10000, 99999))
            jobs.append({
                "title":   title_el.get_text(strip=True),
                "company": company_el.get_text(strip=True),
                "link":    link,
                "source":  "LinkedIn",
                "date":    datetime.date.today().isoformat(),
                "id":      f"li_{uid}",
            })
    except Exception as e:
        print(f"  LinkedIn error: {e}")
    return jobs

def search_ziprecruiter(query):
    jobs = []
    try:
        url = f"https://www.ziprecruiter.com/candidate/search?search={requests.utils.quote(query)}&days=7"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(resp.text, "html.parser")
        for card in soup.select("article.job_result")[:8]:
            title_el   = card.select_one("h2.title")
            company_el = card.select_one("a.company_name")
            link_el    = card.select_one("a.job_link")
            if title_el and company_el and link_el:
                link = link_el.get("href", "")
                uid  = abs(hash(link)) % 10**8
                jobs.append({
                    "title":   title_el.get_text(strip=True),
                    "company": company_el.get_text(strip=True),
                    "link":    link,
                    "source":  "ZipRecruiter",
                    "date":    datetime.date.today().isoformat(),
                    "id":      f"zr_{uid}",
                })
    except Exception as e:
        print(f"  ZipRecruiter error: {e}")
    return jobs

def search_simplyhired(query):
    jobs = []
    try:
        url = f"https://www.simplyhired.com/search?q={requests.utils.quote(query)}&t=1"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(resp.text, "html.parser")
        for card in soup.select("div[data-testid='searchSerpJob']")[:8]:
            title_el   = card.select_one("h3[data-testid='searchSerpJobTitle']")
            company_el = card.select_one("span[data-testid='searchSerpJobCompanyName']")
            link_el    = card.select_one("a")
            if title_el and company_el and link_el:
                href = link_el.get("href", "")
                link = f"https://www.simplyhired.com{href}" if href.startswith("/") else href
                uid  = abs(hash(link)) % 10**8
                jobs.append({
                    "title":   title_el.get_text(strip=True),
                    "company": company_el.get_text(strip=True),
                    "link":    link,
                    "source":  "SimplyHired",
                    "date":    datetime.date.today().isoformat(),
                    "id":      f"sh_{uid}",
                })
    except Exception as e:
        print(f"  SimplyHired error: {e}")
    return jobs

def check_company_pages():
    """Check each company's own career page for confirmed 2027 FRP postings.
    Requires specific class-of-2027 phrases to avoid false positives from
    copyright notices or unrelated date mentions."""
    companies  = load_json(COMPANIES_FILE, [])
    app_status = load_json(STATUS_FILE, {})
    applied_ids = {cid for cid, v in app_status.items()
                   if v.get("status") in {"Applied","First Round","Second Round","Offer","Rejected"}}
    jobs = []
    # Must find one of these specific phrases — not just "2027" appearing anywhere
    trigger_phrases = [
        "class of 2027",
        "2027 program",
        "2027 cohort",
        "for 2027",
        "2027 graduate",
        "graduating in 2027",
        "start in 2027",
        "starting in 2027",
        "beginning 2027",
        "summer 2027",
        "fall 2027",
        "apply for 2027",
        "applications for 2027",
    ]

    for co in companies:
        if str(co["id"]) in applied_ids:
            continue
        try:
            resp = requests.get(co["link"], headers=HEADERS, timeout=8)
            text = resp.text.lower()
            if any(phrase in text for phrase in trigger_phrases):
                uid = f"cp_{co['id']}"
                jobs.append({
                    "title":   co["program"] + " — Class of 2027",
                    "company": co["company"],
                    "link":    co["link"],
                    "source":  "Company Page",
                    "date":    datetime.date.today().isoformat(),
                    "id":      uid,
                    "program": co["program"],
                    "note":    f"Apply directly at {co['company']}",
                })
                print(f"  [Company Page] {co['company']} — confirmed 2027 posting")
            time.sleep(random.uniform(1, 2))
        except Exception:
            pass
    return jobs

# ── Classify new vs known programs ────────────────────────────────────────────
def classify_jobs(jobs):
    companies   = load_json(COMPANIES_FILE, [])
    known_map   = {c["company"].lower(): c for c in companies}
    known_names = set(known_map.keys())
    known_jobs, new_programs = [], []

    for job in jobs:
        co = job.get("company", "").lower()
        if "multiple" in co or "handshake" in co:
            known_jobs.append(job)
            continue
        matched = next(
            (known_map[k] for k in known_names
             if (k in co and len(k) >= 5) or (co in k and len(co) >= 5)), None
        )
        if matched:
            # Keep the original job-board URL (direct posting link from LinkedIn/Indeed)
            # Only fall back to the company careers page if no specific URL was captured
            original_link = job.get("link", "")
            careers_page  = matched["link"]
            direct_link   = original_link if (
                original_link and
                original_link != careers_page and
                "linkedin.com/jobs/view" in original_link or
                "indeed.com/viewjob" in original_link or
                "ziprecruiter.com" in original_link or
                "simplyhired.com" in original_link
            ) else careers_page
            job = {
                **job,
                "link":    direct_link,
                "apply_link": careers_page,   # always keep the careers page as backup
                "program": matched.get("program", job.get("title", "")),
                "note":    f"Apply directly at {matched['company']}",
            }
            known_jobs.append(job)
        else:
            new_programs.append(job)

    return known_jobs, new_programs

# ── Deadline alerts ───────────────────────────────────────────────────────────
def get_deadline_alerts(days_ahead=7):
    companies  = load_json(COMPANIES_FILE, [])
    app_status = load_json(STATUS_FILE, {})
    today      = datetime.date.today()
    alerts     = []

    for co in companies:
        closes = co.get("closesMonth", "").lower()
        num    = MONTH_TO_NUM.get(closes)
        if not num:
            continue
        year = today.year if num >= today.month else today.year + 1
        try:
            close_date = datetime.date(year, num, 1)
        except ValueError:
            continue
        days_left = (close_date - today).days
        if 0 <= days_left <= days_ahead:
            status = app_status.get(str(co["id"]), {}).get("status", "Not Applied")
            if status == "Not Applied":
                alerts.append({**co, "days_left": days_left, "close_date": close_date.isoformat()})

    alerts.sort(key=lambda x: x["days_left"])
    return alerts

# ── Weekly summary ────────────────────────────────────────────────────────────
def get_weekly_summary():
    app_status = load_json(STATUS_FILE, {})
    companies  = load_json(COMPANIES_FILE, [])
    today      = datetime.date.today()

    counts = {"Applied": 0, "First Round": 0, "Second Round": 0,
              "Offer": 0, "Rejected": 0, "Not Applied": 0}
    closing_soon = []

    for co in companies:
        cid    = str(co["id"])
        status = app_status.get(cid, {}).get("status", "Not Applied")
        counts[status] = counts.get(status, 0) + 1

        closes = co.get("closesMonth", "").lower()
        num    = MONTH_TO_NUM.get(closes)
        if num:
            year = today.year if num >= today.month else today.year + 1
            try:
                close_date = datetime.date(year, num, 1)
                days_left  = (close_date - today).days
                if 0 <= days_left <= 14 and status == "Not Applied":
                    closing_soon.append({**co, "days_left": days_left})
            except ValueError:
                pass

    closing_soon.sort(key=lambda x: x["days_left"])
    return counts, closing_soon[:10]

# ── Main scan ─────────────────────────────────────────────────────────────────
def _co_title_key(job):
    """Normalised key so the same role at the same company deduplicates across sources."""
    co    = re.sub(r'[^a-z0-9]', '', job.get("company", "").lower())
    title = re.sub(r'[^a-z0-9]', '', job.get("title",   "").lower())
    return f"{co}|{title}"

def scan_all():
    seen        = set(load_json(SEEN_FILE, []))
    applied_cos = already_applied_companies()
    today       = datetime.date.today()
    today_iso   = today.isoformat()

    # Company cooldown: {normalised_company: "YYYY-MM-DD last emailed"}
    # Once a company's job is emailed, skip it for 30 days unless a different title appears.
    seen_cos    = load_json(SEEN_COS_FILE, {})
    COOLDOWN_DAYS = 30

    def _co_key(name):
        return re.sub(r'[^a-z0-9]', '', name.lower())

    def company_on_cooldown(job):
        ck = _co_key(job.get("company", ""))
        if ck not in seen_cos:
            return False
        last = datetime.date.fromisoformat(seen_cos[ck]["date"])
        if (today - last).days < COOLDOWN_DAYS:
            return True
        return False

    def record_company_seen(job):
        ck = _co_key(job.get("company", ""))
        seen_cos[ck] = {"date": today_iso, "title": job.get("title", "")}

    new_jobs, errors = [], []
    seen_this_run = set()   # deduplicates by company+title within one scan

    for term in SEARCH_TERMS:
        print(f"  Scanning: {term}")
        found = []
        try:
            found += search_indeed(term)
            time.sleep(random.uniform(2, 4))
            found += search_linkedin(term)
            time.sleep(random.uniform(2, 4))
            found += search_ziprecruiter(term)
            time.sleep(random.uniform(2, 4))
            found += search_simplyhired(term)
            time.sleep(random.uniform(2, 4))
        except Exception as e:
            errors.append(str(e))

        for job in found:
            if job["id"] in seen:
                continue
            co = job.get("company", "").lower()
            if any(k in co or co in k for k in applied_cos):
                continue
            if not is_rotational(job.get("title", "")):
                continue
            # Skip if we already have this company+role from another source this run
            ck = _co_title_key(job)
            if ck in seen_this_run:
                seen.add(job["id"])
                continue
            # Skip if this company was already emailed within the cooldown window
            if company_on_cooldown(job):
                seen.add(job["id"])
                continue
            # Fetch the actual job description and confirm it mentions 2027
            time.sleep(random.uniform(1, 2))
            if not verify_year_in_description(job):
                seen.add(job["id"])
                continue
            seen.add(job["id"])
            seen_this_run.add(ck)
            record_company_seen(job)
            new_jobs.append(job)

    # Check company career pages — re-checked daily but only emailed once per posting.
    # We track cp_ IDs in seen_jobs.json like any other job; they're reset when the
    # posting disappears and re-added only when a new 2027 trigger phrase appears.
    print("  Checking company career pages...")
    company_page_jobs = check_company_pages()
    for job in company_page_jobs:
        if job["id"] not in seen and not company_on_cooldown(job):
            seen.add(job["id"])
            record_company_seen(job)
            new_jobs.append(job)
        else:
            seen.add(job["id"])

    save_json(SEEN_FILE, list(seen))
    save_json(SEEN_COS_FILE, seen_cos)

    known_jobs, new_progs = classify_jobs(new_jobs)

    # Merge new jobs into existing list, preserving original dates on already-seen entries
    existing_jobs = load_json(NEW_JOBS_FILE, [])
    existing_by_id = {j["id"]: j for j in existing_jobs}
    for job in known_jobs:
        if job["id"] not in existing_by_id:
            existing_by_id[job["id"]] = job
    # Keep list capped; newest first
    merged_jobs = known_jobs + [j for j in existing_jobs if j["id"] not in {k["id"] for k in known_jobs}]
    save_json(NEW_JOBS_FILE, merged_jobs[:200])

    existing_progs = load_json(NEW_PROGRAMS_FILE, [])
    existing_ids   = {p["id"] for p in existing_progs}
    fresh_progs    = [p for p in new_progs if p["id"] not in existing_ids]
    save_json(NEW_PROGRAMS_FILE, (fresh_progs + existing_progs)[:500])

    print(f"  Found {len(known_jobs)} new job postings, {len(fresh_progs)} new programs.")
    return known_jobs, fresh_progs, errors

# ── Activity log ──────────────────────────────────────────────────────────────
def log_activity(new_jobs, new_programs, email_sent, email_error=None, errors=None):
    log = load_json(ACTIVITY_LOG, [])
    entry = {
        "ts":           datetime.datetime.now().isoformat(timespec="seconds"),
        "date":         datetime.date.today().isoformat(),
        "new_jobs":     len(new_jobs),
        "new_programs": len(new_programs),
        "email_sent":   email_sent,
        "email_error":  email_error,
        "scan_errors":  errors or [],
    }
    log.insert(0, entry)
    save_json(ACTIVITY_LOG, log[:90])
    return entry

# ── Email builders ────────────────────────────────────────────────────────────
def _job_rows(jobs):
    rows = []
    for j in jobs:
        display_title = j.get("program") or j.get("title", "")
        main_link     = j.get("link", "")
        apply_link    = j.get("apply_link", "")
        source        = j.get("source", "")
        company_short = j["company"].split("(")[0].strip()

        # Primary link: direct job posting if available, otherwise careers page
        if "linkedin.com" in main_link or "indeed.com" in main_link or \
           "ziprecruiter.com" in main_link or "simplyhired.com" in main_link:
            view_cell = "<a href='{}' style='color:#1d4ed8'>View posting →</a>".format(main_link)
            if apply_link and apply_link != main_link:
                view_cell += "&nbsp;&nbsp;<a href='{}' style='color:#16a34a;font-size:12px'>Apply at {} →</a>".format(apply_link, company_short)
        else:
            view_cell = "<a href='{}' style='color:#1d4ed8'>Apply at {} →</a>".format(main_link, company_short)

        rows.append(
            "<tr>"
            "<td style='padding:10px;border-bottom:1px solid #eee'>"
            "<strong>{}</strong><br>"
            "<span style='color:#666'>{}</span>"
            "</td>"
            "<td style='padding:10px;border-bottom:1px solid #eee;color:#888'>{}</td>"
            "<td style='padding:10px;border-bottom:1px solid #eee'>{}</td>"
            "</tr>".format(display_title, j["company"], source, view_cell)
        )
    return "".join(rows)

def _deadline_rows(alerts):
    rows = []
    for a in alerts:
        s = "s" if a["days_left"] != 1 else ""
        rows.append(
            "<tr>"
            "<td style='padding:10px;border-bottom:1px solid #eee'>"
            "<strong>{}</strong><br>"
            "<span style='color:#666;font-size:13px'>{}</span>"
            "</td>"
            "<td style='padding:10px;border-bottom:1px solid #eee;color:#dc2626;font-weight:bold'>"
            "{} day{} left"
            "</td>"
            "<td style='padding:10px;border-bottom:1px solid #eee'>"
            "<a href='{}' style='color:#1d4ed8'>Apply →</a>"
            "</td>"
            "</tr>".format(a["company"], a["program"], a["days_left"], s, a["link"])
        )
    return "".join(rows)

def send_daily_email(new_jobs, new_programs, deadline_alerts):
    if not EMAIL_PASS:
        print("  GMAIL_APP_PASSWORD not set — skipping email.")
        return False, "GMAIL_APP_PASSWORD not set"
    # Always send so you know the scanner ran, even if nothing new was found

    today_str = datetime.date.today().strftime("%B %d, %Y")
    subject_parts = []
    if new_jobs:        subject_parts.append(f"{len(new_jobs)} new jobs")
    if new_programs:    subject_parts.append(f"{len(new_programs)} new programs")
    if deadline_alerts: subject_parts.append(f"{len(deadline_alerts)} deadlines soon")
    summary_label = ", ".join(subject_parts) if subject_parts else "No new postings today"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "Job Scanner — {} ({})".format(summary_label, today_str)
    msg["From"]    = EMAIL_FROM
    msg["To"]      = EMAIL_TO

    jobs_section = ""
    if new_jobs:
        jobs_section = (
            "<h3 style='margin:20px 0 10px;color:#1e293b'>New Job Postings ({})</h3>"
            "<table style='width:100%;border-collapse:collapse;background:white;border-radius:8px'>"
            "<thead><tr style='background:#eff6ff'>"
            "<th style='padding:10px;text-align:left'>Role / Company</th>"
            "<th style='padding:10px;text-align:left'>Source</th>"
            "<th style='padding:10px;text-align:left'>Link</th>"
            "</tr></thead>"
            "<tbody>{}</tbody>"
            "</table>"
        ).format(len(new_jobs), _job_rows(new_jobs))

    progs_section = ""
    if new_programs:
        progs_section = (
            "<h3 style='margin:20px 0 10px;color:#1e293b'>New Programs Discovered ({})</h3>"
            "<p style='font-size:13px;color:#64748b;margin-bottom:8px'>New companies discovered — not yet in your tracked list.</p>"
            "<table style='width:100%;border-collapse:collapse;background:white;border-radius:8px'>"
            "<thead><tr style='background:#f0fdf4'>"
            "<th style='padding:10px;text-align:left'>Role / Company</th>"
            "<th style='padding:10px;text-align:left'>Source</th>"
            "<th style='padding:10px;text-align:left'>Link</th>"
            "</tr></thead>"
            "<tbody>{}</tbody>"
            "</table>"
        ).format(len(new_programs), _job_rows(new_programs))

    deadline_section = ""
    if deadline_alerts:
        deadline_section = (
            "<h3 style='margin:20px 0 10px;color:#dc2626'>Deadlines in 7 Days ({})</h3>"
            "<p style='font-size:13px;color:#64748b;margin-bottom:8px'>You have NOT applied to these yet — act now!</p>"
            "<table style='width:100%;border-collapse:collapse;background:white;border-radius:8px'>"
            "<thead><tr style='background:#fef2f2'>"
            "<th style='padding:10px;text-align:left'>Company / Program</th>"
            "<th style='padding:10px;text-align:left'>Time Left</th>"
            "<th style='padding:10px;text-align:left'>Link</th>"
            "</tr></thead>"
            "<tbody>{}</tbody>"
            "</table>"
        ).format(len(deadline_alerts), _deadline_rows(deadline_alerts))

    html = (
        "<html><body style='font-family:Arial,sans-serif;color:#333;max-width:700px;margin:0 auto'>"
        "<div style='background:#0f172a;padding:20px;border-radius:8px 8px 0 0'>"
        "<h2 style='color:white;margin:0'>Daily Job Scan</h2>"
        "<p style='color:#94a3b8;margin:4px 0 0'>{}</p>"
        "</div>"
        "<div style='padding:20px;background:#f8fafc;border-radius:0 0 8px 8px'>"
        "<p>Hey Diego — here's your daily jobs update. Only NEW roles you haven't seen are listed.</p>"
        "{}{}{}"
        "</div>"
        "</body></html>"
    ).format(today_str, deadline_section, jobs_section, progs_section)

    msg.attach(MIMEText(html, "html"))
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
            s.login(EMAIL_FROM, EMAIL_PASS)
            s.sendmail(EMAIL_FROM, EMAIL_TO, msg.as_string())
        print(f"  Daily email sent to {EMAIL_TO}")
        return True, None
    except Exception as e:
        print(f"  Email failed: {e}")
        return False, str(e)

def send_weekly_email():
    if not EMAIL_PASS:
        return False, "GMAIL_APP_PASSWORD not set"

    counts, closing_soon = get_weekly_summary()
    today_str = datetime.date.today().strftime("%B %d, %Y")

    def stat_card(label, value, color):
        return (
            "<td style='text-align:center;padding:16px;background:white;border-radius:8px;margin:4px'>"
            "<div style='font-size:28px;font-weight:bold;color:{}'>{}</div>"
            "<div style='font-size:12px;color:#64748b;margin-top:4px'>{}</div>"
            "</td>"
        ).format(color, value, label)

    closing_rows = []
    for c in closing_soon:
        closing_rows.append(
            "<tr>"
            "<td style='padding:10px;border-bottom:1px solid #eee'><strong>{}</strong></td>"
            "<td style='padding:10px;border-bottom:1px solid #eee;color:#dc2626'>{} days</td>"
            "<td style='padding:10px;border-bottom:1px solid #eee'>"
            "<a href='{}' style='color:#1d4ed8'>Apply →</a>"
            "</td>"
            "</tr>".format(c["company"], c["days_left"], c["link"])
        )

    closing_section = ""
    if closing_soon:
        closing_section = (
            "<h3 style='color:#dc2626;margin:24px 0 10px'>Closing in 14 Days</h3>"
            "<table style='width:100%;border-collapse:collapse;background:white;border-radius:8px'>"
            "<thead><tr style='background:#fef2f2'>"
            "<th style='padding:10px;text-align:left'>Company</th>"
            "<th style='padding:10px;text-align:left'>Days Left</th>"
            "<th style='padding:10px;text-align:left'>Link</th>"
            "</tr></thead>"
            "<tbody>{}</tbody>"
            "</table>"
        ).format("".join(closing_rows))

    html = (
        "<html><body style='font-family:Arial,sans-serif;color:#333;max-width:700px;margin:0 auto'>"
        "<div style='background:#0f172a;padding:20px;border-radius:8px 8px 0 0'>"
        "<h2 style='color:white;margin:0'>FRP Weekly Summary</h2>"
        "<p style='color:#94a3b8;margin:4px 0 0'>Week of {}</p>"
        "</div>"
        "<div style='padding:20px;background:#f8fafc;border-radius:0 0 8px 8px'>"
        "<h3 style='color:#1e293b;margin:0 0 16px'>Your Application Pipeline</h3>"
        "<table style='width:100%;border-spacing:8px;border-collapse:separate'>"
        "<tr>{}{}{}{}{}</tr>"
        "</table>"
        "{}"
        "<p style='margin-top:24px;color:#94a3b8;font-size:12px'>Not Applied: {} programs remaining to explore.</p>"
        "</div>"
        "</body></html>"
    ).format(
        today_str,
        stat_card("Applied", counts.get("Applied", 0), "#1d4ed8"),
        stat_card("First Round", counts.get("First Round", 0), "#7c3aed"),
        stat_card("Second Round", counts.get("Second Round", 0), "#0891b2"),
        stat_card("Offers", counts.get("Offer", 0), "#16a34a"),
        stat_card("Rejected", counts.get("Rejected", 0), "#dc2626"),
        closing_section,
        counts.get("Not Applied", 0),
    )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "FRP Weekly Summary — {}".format(today_str)
    msg["From"]    = EMAIL_FROM
    msg["To"]      = EMAIL_TO
    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
            s.login(EMAIL_FROM, EMAIL_PASS)
            s.sendmail(EMAIL_FROM, EMAIL_TO, msg.as_string())
        print(f"  Weekly summary sent to {EMAIL_TO}")
        return True, None
    except Exception as e:
        print(f"  Weekly email failed: {e}")
        return False, str(e)

# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print(f"=== FRP Scanner — {datetime.datetime.now()} ===")
    new_jobs, new_programs, scan_errors = scan_all()
    deadline_alerts = get_deadline_alerts(days_ahead=7)
    if deadline_alerts:
        print(f"  {len(deadline_alerts)} deadline alert(s) to send.")

    email_sent, email_error = send_daily_email(new_jobs, new_programs, deadline_alerts)

    if datetime.date.today().weekday() == 6:
        print("  Sending weekly summary...")
        send_weekly_email()

    log_activity(new_jobs, new_programs, email_sent, email_error, scan_errors)
    print("Done.")

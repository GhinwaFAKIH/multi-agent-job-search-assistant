"""Daily search → source verification → CV match → draft → private review.
This process never sends applications to recruiters.
"""
import argparse
import datetime as dt
import fcntl
import json
import shutil
import sys
from pathlib import Path
from config import ROOT, PRIVATE, MIN_SCORE, MAX_CANDIDATES, MAX_LETTERS, MODEL, BASE_URL, cv_path
from cv_reader import read_cv
from search_tool import collect_candidates
from verification_tool import fetch_listing
from matching import evaluate
from application_writer import generate_letter
from pdf_generator import generate_pdf
from letter_quality import validate_letter_pdf, LetterQualityError
from database import get_job, save_job, update_job
import queue_store as q
from telegram_bot import notify_pending, configured, message

TERMINAL = {"applied", "submitted", "sent", "rejected", "send_uncertain", "manual_submitted", "approved", "sending"}

def llm_client():
    from crewai import LLM
    return LLM(model=f"ollama/{MODEL.removeprefix('ollama/')}", base_url=BASE_URL, temperature=0.1)

def save_files(job, letter, source_cv):
    # Unique directory per URL, so same employer/title cannot overwrite another letter.
    import hashlib
    key = hashlib.sha256(job["url"].encode()).hexdigest()[:20]
    folder = PRIVATE / "drafts" / key
    folder.mkdir(parents=True, exist_ok=True)
    text = folder / "letter.txt"
    text.write_text(letter, encoding="utf-8")
    pdf = Path(generate_pdf(text))
    cv = folder / "cv.pdf"
    shutil.copyfile(source_cv, cv)
    return cv, pdf

def run(only_url=None):
    source_cv = cv_path("fr")
    cv = read_cv(source_cv).strip()
    if len(cv) < 150:
        raise ValueError("CV text is empty/too short. Use a selectable-text PDF.")
    llm = llm_client()
    candidates, errors = ([{"url": only_url, "title": "Manual URL", "snippet": ""}], []) if only_url else collect_candidates(MAX_CANDIDATES)
    for error in errors: print(error)
    counts = dict(discovered=len(candidates), source_backed=0, skipped=0, rejected=0, scored=0, drafts=0, errors=len(errors))
    manual = []
    seen = set()
    for lead in candidates:
        if counts["drafts"] >= MAX_LETTERS: break
        listing, note = fetch_listing(lead["url"])
        if not listing:
            if note.startswith(("Listing explicitly closed", "Application deadline passed", "HTTP 404", "HTTP 410", "Not an individual vacancy URL", "Redirected to non-listing")):
                counts["rejected"] += 1
                print(f"Rejected: {lead.get('title', lead['url'])} ({note})")
            else:
                manual.append({**lead, "reason": note})
            continue
        url = listing["url"]
        if url in seen or q.find(url):
            counts["skipped"] += 1
            continue
        seen.add(url)
        counts["source_backed"] += 1
        try:
            old = get_job(url)
            if old and old.get("status") in TERMINAL:
                counts["skipped"] += 1
                continue
            match = evaluate(listing, cv, llm)
            counts["scored"] += 1
            listing.update(compatibility_score=match.score,
                           match_evidence=match.evidence, gaps=match.gaps)
            # Restrict data to columns already in the user's Supabase schema.
            row = {key: listing[key] for key in
                   ("title", "company", "location", "url", "compatibility_score")}
            row["description"] = listing["description"] + "\n\nCV match: " + match.evidence + "\nGaps: " + match.gaps
            if old:
                update_job(url, **{k:v for k,v in row.items() if k != "url"})
            else:
                save_job(row)
            if match.score < MIN_SCORE:
                print(f"Below threshold: {listing['title']} ({match.score})")
                continue
            selected = cv_path(match.language)
            # If an optional language-specific CV is specified, use it for the letter too.
            selected_text = read_cv(selected).strip()
            if len(selected_text) < 150:
                raise ValueError("Selected CV PDF could not be read")
            letter = generate_letter(listing, selected_text, llm, match.language)
            cv_snapshot, pdf = save_files(listing, letter, selected)
            validate_letter_pdf(pdf, listing, match.language)
            item = q.add(listing, cv_snapshot, pdf, match.language)
            try:
                update_job(url, status="pending_review")
            except Exception as exc:
                print(f"Draft stored locally; status sync failed ({type(exc).__name__})")
            counts["drafts"] += 1
            print(f"Draft #{item['id']}: {listing['title']} — {listing['company']}")
        except LetterQualityError as exc:
            counts["errors"] += 1
            print(f"Letter blocked for {listing['title']}: {exc}")
        except Exception as exc:
            counts["errors"] += 1
            # Do not dump exceptions that could contain CV prompts or secrets.
            print(f"Could not process {listing['title']}: {type(exc).__name__}")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    manual_path = PRIVATE / f"manual-leads-{stamp}.json"
    manual_path.write_text(json.dumps(manual, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = f"Job search complete. {counts}; {len(manual)} manual-review leads. No applications sent."
    print(summary, flush=True)
    print(f"Manual leads: {manual_path}")
    if configured():
        try:
            notify_pending()
            message(summary)
            if manual:
                links = "\n\n".join(f"{m['title']}\n{m['url']}\n{m['reason']}" for m in manual[:4])
                message("Manual-review leads (not verified; no letters or emails generated):\n" + links)
        except Exception as exc:
            print(f"Notification failed ({type(exc).__name__}). Drafts remain in /pending.")
    return counts

def check():
    from database import client
    path = cv_path("fr")
    print("CV:", "OK" if path.is_file() and len(read_cv(path).strip()) >= 150 else "Missing or unreadable")
    try:
        client().table("jobs").select("id").limit(1).execute()
        print("Supabase: OK")
    except Exception as exc:
        print("Supabase: failed", type(exc).__name__)
    try:
        import requests
        r = requests.get(BASE_URL.rstrip("/") + "/api/tags", timeout=5)
        r.raise_for_status()
        names = [m["name"] for m in r.json().get("models", [])]
        requested = MODEL.removeprefix("ollama/")
        print("Ollama:", "OK" if any(n == requested or n == requested + ":latest" for n in names) else f"Model {requested} not found")
    except Exception as exc:
        print("Ollama: failed", type(exc).__name__)
    print("Telegram configured:", configured())
    print("Gmail credentials present:", (PRIVATE / "gmail_token.json").exists())

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--url", help="Inspect one specific public job URL instead of searching")
    args = parser.parse_args()
    if args.check: check(); sys.exit(0)
    with (PRIVATE / "daily.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Daily agent already running."); sys.exit(0)
        run(args.url)

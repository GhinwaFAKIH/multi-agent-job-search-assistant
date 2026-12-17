"""Assist with a supported, user-approved portal. Never click Submit."""
import os
import sys
from pathlib import Path
from config import ROOT
import queue_store as q

def fill_unique(page, labels, value):
    if not value: return False
    for label in labels:
        field = page.get_by_label(label, exact=True)
        if field.count() == 1 and field.is_visible() and field.is_editable():
            field.fill(value)
            return True
    return False

def upload_unique(page, labels, path):
    for label in labels:
        field = page.get_by_label(label, exact=True)
        if field.count() == 1 and field.get_attribute("type") == "file":
            field.set_input_files(str(path))
            return True
    return False

def main():
    if len(sys.argv) != 2: raise SystemExit("Usage: python browser_apply.py ID")
    row = q.get(int(sys.argv[1]))
    if not row or row["state"] not in ("pending", "previewed"):
        raise SystemExit("Application not pending.")
    from letter_quality import validate_letter_pdf
    validate_letter_pdf(row['letter'], row['job'], row['language'])
    from playwright.sync_api import sync_playwright
    print("Review the official employer portal and its automation rules. "
          "Complete login/CAPTCHA manually. No final submission is automated.")
    print("CV:", row["cv"], "\nLetter:", row["letter"])
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()
        page.goto(row["url"], wait_until="domcontentloaded", timeout=45000)
        input("Navigate to the actual application form in the browser. Press Enter when ready: ")
        if input(f"Allow filling explicitly labeled fields and uploading files to {page.url}? Type YES: ") == "YES":
            pairs = [
                (["First name", "First Name", "Prénom"], os.getenv("CANDIDATE_FIRST_NAME", "")),
                (["Last name", "Last Name", "Nom"], os.getenv("CANDIDATE_LAST_NAME", "")),
                (["Email", "Email address", "E-mail", "Adresse e-mail"], os.getenv("CANDIDATE_EMAIL", "")),
                (["Phone", "Phone number", "Téléphone"], os.getenv("CANDIDATE_PHONE", "")),
            ]
            for labels, value in pairs:
                try: fill_unique(page, labels, value)
                except Exception: print("Could not fill:", labels[0])
            validate_letter_pdf(row["letter"], row["job"], row["language"])
            for labels, path in ((["CV", "Resume", "Résumé", "Upload CV"], row["cv"]),
                                 (["Cover letter", "Lettre de motivation", "Upload cover letter"], row["letter"])):
                try: upload_unique(page, labels, path)
                except Exception: print("Could not upload:", labels[0])
        answer = input("Review all fields, answer remaining questions, and submit in the browser yourself. "
                       "Type SUBMITTED only after receiving confirmation, or press Enter to exit: ")
        if answer == "SUBMITTED":
            from application_service import sync_status
            if q.transition(row["id"], ["pending", "previewed"], "manual_submitted"):
                sync_status(row, "applied")
                print("Recorded as submitted based on your confirmation.")
        browser.close()

if __name__ == "__main__": main()

"""Audit or regenerate a queued letter; never sends an application."""
import sys
from pathlib import Path
from uuid import uuid4
from config import ROOT
import queue_store as q
from letter_quality import validate_letter_pdf, reject_placeholders, pdf_text, LetterQualityError

def audit():
    for row in q.list_items(["pending", "previewed"], limit=10000):
        try:
            validate_letter_pdf(row["letter"], row["job"], row["language"])
            print(f"#{row['id']}: format OK (manual factual review still needed)")
        except LetterQualityError as exc:
            print(f"#{row['id']}: BLOCKED – {exc}")
    for path in sorted((ROOT / "applications").glob("*.pdf")):
        try:
            reject_placeholders(pdf_text(path))
            print(f"{path.name}: no recognized placeholders (manual review needed)")
        except LetterQualityError as exc:
            print(f"{path.name}: BLOCKED – {exc}")

def regenerate(id):
    from main import llm_client
    from cv_reader import read_cv
    from application_writer import generate_letter
    from pdf_generator import generate_pdf
    from verification_tool import fetch_listing
    row = q.get(id)
    if not row or row["state"] not in ("pending", "previewed"):
        raise SystemExit("Only pending drafts can be regenerated.")
    job, _ = fetch_listing(row["url"])
    if not job or any(job[k].casefold().strip() != row["job"][k].casefold().strip() for k in ("title", "company")):
        raise SystemExit("Could not reconfirm the listing. Review manually.")
    cv = read_cv(row["cv"]).strip()
    if len(cv) < 150: raise SystemExit("CV could not be read.")
    letter = generate_letter(job, cv, llm_client(), row["language"])
    txt = Path(row["letter"]).with_name(f"letter_revised_{uuid4().hex[:8]}.txt")
    txt.write_text(letter, encoding="utf-8")
    pdf = generate_pdf(txt)
    validate_letter_pdf(pdf, job, row["language"])
    if not q.replace_letter(id, pdf):
        raise SystemExit("State changed; draft was not replaced.")
    print(f"Revised draft #{id}: {pdf}. Old approval invalidated. Review again before sending.")

if __name__ == "__main__":
    if sys.argv[1:] == ["--audit"]:
        audit()
    elif len(sys.argv) == 2:
        regenerate(int(sys.argv[1]))
    else:
        raise SystemExit("Usage: python repair_letter.py --audit | ID")

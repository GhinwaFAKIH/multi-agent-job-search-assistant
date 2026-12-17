"""Conservative letter guards: don't let an LLM invent template fields."""
import os
import re
from pypdf import PdfReader

PLACEHOLDER = re.compile(
    r"\[[^\]]{1,300}\]|\{[^}]{1,300}\}|<[^>]{1,160}>|"
    r"\b(?:TBD|XXX+|your name|your address|your email|your phone number|"
    r"insert (?:name|date|address|company|position)|company name here|"
    r"à compléter|à renseigner|insérer (?:le |la |votre )?nom|"
    r"votre nom|votre adresse|votre numéro de téléphone)\b",
    re.IGNORECASE,
)
TEMPLATE_LINE = re.compile(
    r"(?im)^\s*(?:name|address|city, country|email(?: address)?|phone(?: number)?|date|"
    r"nom|adresse|ville, pays|courriel|téléphone)\s*(?::[^\n]*|\s*)$"
)
META_LINE = re.compile(
    r"(?im)^\s*(?:here is (?:a|the|your) (?:cover|motivation) letter|"
    r"voici (?:une|la|votre) lettre de motivation|subject:|objet:|"
    r"dear (?:hiring|recruitment|recruiter|sir|madam)|to whom it may concern|"
    r"madame,? monsieur|monsieur,? madame|sincerely|kind regards|best regards|"
    r"cordialement|bien cordialement|je vous prie d'agréer)\b"
)

class LetterQualityError(ValueError):
    pass

def normalized(text):
    return " ".join(str(text).split())

def candidate_name():
    first = os.getenv("CANDIDATE_FIRST_NAME", "").strip()
    last = os.getenv("CANDIDATE_LAST_NAME", "").strip()
    if not first or not last:
        raise LetterQualityError("Candidate name is missing")
    return normalized(first + " " + last)

def reject_placeholders(text):
    if PLACEHOLDER.search(text) or TEMPLATE_LINE.search(text) or "```" in text:
        raise LetterQualityError("Unfinished placeholders or template fields")

def heading(job, language):
    title = normalized(job["title"])
    company = normalized(job["company"])
    if not title or not company:
        raise LetterQualityError("Verified employer or job title missing")
    return ("Objet : Candidature – " if language == "fr" else "Re: Application – ") + title + " – " + company

def greeting(language):
    return "Madame, Monsieur," if language == "fr" else "Dear Hiring Team,"

def closing(language):
    return "Bien cordialement," if language == "fr" else "Kind regards,"

def format_letter(body, job, language):
    body = body.strip()
    reject_placeholders(body)
    if META_LINE.search(body):
        raise LetterQualityError("The model added a template, heading, salutation or closing")
    words = len(body.split())
    if not 100 <= words <= 430:
        raise LetterQualityError("Letter body must be 100–430 words")
    if len({w.lower() for w in body.split()}) < 45:
        raise LetterQualityError("Letter body too repetitive")
    text = "\n\n".join((heading(job, language), greeting(language), body, closing(language) + "\n" + candidate_name()))
    validate_final_letter(text, job, language)
    return text

def validate_final_letter(text, job, language):
    reject_placeholders(text)
    clean = normalized(text)
    if not clean.startswith(normalized(heading(job, language) + " " + greeting(language))):
        raise LetterQualityError("Letter header does not match the exact vacancy and employer")
    if not clean.endswith(normalized(closing(language) + " " + candidate_name())):
        raise LetterQualityError("Letter signature or closing is missing or inconsistent")
    if len(clean.split()) < 110:
        raise LetterQualityError("Incomplete or unreadable letter")
    return True

def pdf_text(path):
    try:
        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    except Exception as exc:
        raise LetterQualityError("Cannot read the letter PDF") from exc

def validate_letter_pdf(path, job, language):
    return validate_final_letter(pdf_text(path), job, language)

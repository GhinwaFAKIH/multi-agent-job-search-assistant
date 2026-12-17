"""User approval is separate from the LLM; it authorizes an exact preview."""
from datetime import datetime, timezone
import queue_store as q
from gmail_sender import valid_email, send_application
from verification_tool import fetch_listing
from letter_quality import validate_letter_pdf, LetterQualityError, candidate_name

def prepare_email(application_id, recipient):
    recipient = recipient.strip()
    if not valid_email(recipient): raise ValueError("Supply a single valid email address.")
    row = q.get(application_id)
    if not row: raise ValueError("No such application.")
    validate_letter_pdf(row["letter"], row["job"], row["language"])
    title = " ".join(row["job"]["title"].split())[:180]
    name = candidate_name()
    if row["language"] == "fr":
        subject = f"Candidature – {title}"
        body = f"Madame, Monsieur,\n\nJe souhaite vous proposer ma candidature au poste de {title}. Vous trouverez ci-joints mon CV et ma lettre de motivation. Je serais ravie d'échanger avec vous au sujet de cette opportunité.\n\nBien cordialement,\n{name}"
    else:
        subject = f"Application – {title}"
        body = f"Dear Hiring Team,\n\nI am writing to apply for the {title} position. Please find my CV and motivation letter attached. I would welcome the opportunity to discuss my application with you.\n\nKind regards,\n{name}"
    return q.prepare(application_id, recipient, subject, body)

def sync_status(row, state):
    from database import update_job
    fields = {"status": state}
    if state == "applied":
        fields["applied_at"] = datetime.now(timezone.utc).isoformat()
    try:
        return bool(update_job(row["url"], **fields))
    except Exception as exc:
        print(f"Supabase status sync failed: {type(exc).__name__}", flush=True)
        return False

def approve_send(application_id, nonce, send=send_application, inspect=fetch_listing,
                 sync=sync_status):
    row = q.get(application_id)
    if not row or row["state"] != "previewed" or row["nonce"] != nonce:
        return "This preview is no longer valid or was already processed."
    if q.attachment_hash(row["cv"], row["letter"]) != row["attachment_hash"]:
        return "Attachments changed. Prepare a fresh preview."
    try:
        validate_letter_pdf(row["letter"], row["job"], row["language"])
    except LetterQualityError as exc:
        return f"Letter blocked: {exc}. Regenerate before sending. No email sent."
    listing, _ = inspect(row["url"])
    if not listing or any(listing[k].casefold().strip() != row["job"][k].casefold().strip()
                          for k in ("title", "company")):
        return "Cannot reconfirm this listing. No email sent. Review manually."
    # Claim atomically before external action. A second callback cannot send again.
    row = q.claim(application_id, nonce)
    if not row:
        return "Approval already processed."
    try:
        # Recheck after the claim as well.
        if q.attachment_hash(row["cv"], row["letter"]) != row["attachment_hash"]:
            q.transition(application_id, ["sending"], "previewed")
            return "Attachments changed. Prepare a fresh preview."
        try:
            validate_letter_pdf(row["letter"], row["job"], row["language"])
        except LetterQualityError:
            q.transition(application_id, ["sending"], "previewed")
            return "Letter blocked by final quality check. No email sent."
        message_id = send(row)
    except Exception as exc:
        q.transition(application_id, ["sending"], "uncertain")
        sync(row, "send_uncertain")
        return f"Send not confirmed ({type(exc).__name__}). Check Gmail Sent before any retry; no automatic retry."
    q.transition(application_id, ["sending"], "sent", message_id)
    synced = sync(row, "applied")
    return "Gmail accepted the email. Delivery is not guaranteed." + ("" if synced else " Local status saved; Supabase sync needs attention.")

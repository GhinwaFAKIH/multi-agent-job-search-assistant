"""Least-privilege Google OAuth; no passwords and no AI-controlled recipient."""
import base64
import os
import re
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from config import PRIVATE, ROOT

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
TOKEN = PRIVATE / "gmail_token.json"
CREDENTIALS = ROOT / "gmail_credentials.json"

def valid_email(value):
    return bool(re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}", value or "")) and len(value) <= 254

def oauth(interactive=False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        if not interactive:
            raise RuntimeError("Run python gmail_sender.py authorize on your Mac first")
        from google_auth_oauthlib.flow import InstalledAppFlow
        creds = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), SCOPES).run_local_server(port=0)
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    TOKEN.chmod(0o600)
    return creds

def build_message(recipient, subject, body, cv, letter):
    if not valid_email(recipient):
        raise ValueError("Enter exactly one valid recruiter email")
    if not subject or "\n" in subject or "\r" in subject:
        raise ValueError("Invalid subject")
    message = EmailMessage()
    message["To"] = recipient
    message["Subject"] = subject
    message["Message-ID"] = make_msgid()
    message.set_content(body)
    for path, name in ((cv, "CV.pdf"), (letter, "Motivation_Letter.pdf")):
        data = Path(path).read_bytes()
        if not data.startswith(b"%PDF"):
            raise ValueError("Attachment must be a PDF")
        message.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return message

def send_application(row):
    from google.auth.transport.requests import AuthorizedSession
    from letter_quality import validate_letter_pdf
    validate_letter_pdf(row["letter"], row["job"], row["language"])
    message = build_message(row["recipient"], row["subject"], row["body"], row["cv"], row["letter"])
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    # One send attempt. Timeout or unexpected response is ambiguous and must be reconciled manually.
    with AuthorizedSession(oauth(False)) as session:
        response = session.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                                json={"raw": raw}, timeout=45)
    response.raise_for_status()
    message_id = response.json().get("id")
    if not message_id:
        raise RuntimeError("Gmail did not return a message ID")
    return message_id

if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["authorize"]:
        oauth(True)
        print("Gmail send-only authorization saved locally.")
    else:
        print("Usage: python gmail_sender.py authorize")

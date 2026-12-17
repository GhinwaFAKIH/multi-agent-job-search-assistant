"""Private owner-only Telegram control panel. Keep running alongside the daily agent."""
import json
import os
import time
from pathlib import Path
from config import PRIVATE
import queue_store as q
from application_service import prepare_email, approve_send, sync_status

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
OWNER = os.getenv("TELEGRAM_CHAT_ID", "").strip()
OFFSET = PRIVATE / "telegram_offset.txt"

def api(method, payload=None, files=None, timeout=30):
    import requests
    if not TOKEN: raise RuntimeError("Set TELEGRAM_BOT_TOKEN in .env")
    try:
        r = requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}",
                          data=payload or {}, files=files, timeout=timeout)
        data = r.json()
        if not r.ok or not data.get("ok"):
            raise RuntimeError(f"Telegram method failed ({method}, HTTP {r.status_code})")
        return data["result"]
    except requests.RequestException:
        # Do not log a URL containing the bot token.
        raise RuntimeError(f"Telegram request failed ({method})") from None

def configured():
    return bool(TOKEN and OWNER.isdigit())

def message(text, keyboard=None):
    if not configured(): raise RuntimeError("Set bot token and numeric private TELEGRAM_CHAT_ID")
    payload = {"chat_id": OWNER, "text": str(text)[:4000], "disable_web_page_preview": "true"}
    if keyboard:
        payload["reply_markup"] = json.dumps({"inline_keyboard": keyboard})
    return api("sendMessage", payload)

def document(path, name):
    with Path(path).open("rb") as file:
        return api("sendDocument", {"chat_id": OWNER}, {"document": (name, file, "application/pdf")})

def describe(row):
    j = row["job"]
    return (f"Application #{row['id']} — {row['state']}\n{j['title']} — {j['company']}\n"
            f"{j['location']}\nCV match estimate: {j['compatibility_score']}/100\n"
            f"{j['url']}\nCheck that applications are open before sending.")

def notify_pending():
    if not configured(): return
    for row in reversed(q.list_items(["pending"], limit=100)):
        if row["notified"]: continue
        message(describe(row) + f"\n/review {row['id']} to see the draft and suggested contact leads.")
        q.mark_notified(row["id"])

def is_owner(update):
    data = update.get("message") or update.get("callback_query") or {}
    chat = data.get("chat") or (data.get("message") or {}).get("chat") or {}
    return (configured() and chat.get("type") == "private"
            and str(chat.get("id")) == OWNER and str(data.get("from", {}).get("id")) == OWNER)

def preview(row):
    # Send the precise attachments first, then the exact email and approval button.
    document(row["cv"], "CV.pdf")
    document(row["letter"], "Motivation_Letter.pdf")
    message(f"EMAIL PREVIEW #{row['id']}\nTo: {row['recipient']}\nSubject: {row['subject']}\n\n"
            f"{row['body']}\n\nAttachments: CV.pdf + Motivation_Letter.pdf\n"
            "Confirm the address belongs to the recruiter and the vacancy is open. Approve to send this exact email.",
            [[{"text": "✅ Approve & send", "callback_data": f"send:{row['id']}:{row['nonce']}"},
              {"text": "❌ Reject", "callback_data": f"reject:{row['id']}:{row['nonce']}"}]])

def handle(update):
    if not is_owner(update): return
    if "callback_query" in update:
        c = update["callback_query"]
        api("answerCallbackQuery", {"callback_query_id": c["id"]})
        action, app_id, nonce = c["data"].split(":", 2)
        app_id = int(app_id)
        if action == "send":
            message(approve_send(app_id, nonce))
        elif action == "reject":
            row = q.get(app_id)
            if row and row["nonce"] == nonce and q.transition(app_id, ["previewed"], "rejected"):
                sync_status(row, "rejected")
                message(f"Application #{app_id} rejected. No email sent.")
            else:
                message("This preview is no longer valid.")
        return
    text = update["message"].get("text", "").strip()
    args = text.split()
    if not args: return
    command = args[0].split("@")[0]
    if command in ("/start", "/help"):
        message("/pending — list drafts\n/review ID — read listing and PDF\n"
                "/email ID recruiter@example.com — preview and approve an email\n"
                "/reject ID — discard a draft\n/manual ID — open application page yourself\n"
                "/submitted ID — record a completed manual application\n/status — latest states")
    elif command in ("/pending", "/status"):
        rows = q.list_items(["pending", "previewed"] if command == "/pending" else None, limit=15)
        message("\n\n".join(f"#{r['id']} · {r['state']} · {r['job']['title']} — {r['job']['company']}" for r in rows) or "No applications yet.")
    elif command in ("/review", "/email", "/reject", "/manual", "/submitted") and len(args) >= 2:
        row = q.get(int(args[1]))
        if not row:
            message("No such application."); return
        if command == "/review":
            leads = ", ".join(row["job"].get("source_emails", [])) or "None found"
            message(describe(row) + "\nMatch evidence: " + row["job"].get("match_evidence", "")[:700] + "\nGaps: " + row["job"].get("gaps", "")[:500] + "\nContacts displayed on source page (not verified as recruiters): " + leads
                    + f"\n/email {row['id']} ADDRESS to prepare an email; use /manual if the employer requires a portal.")
            document(row["letter"], "Motivation_Letter.pdf")
        elif command == "/email" and len(args) == 3:
            preview(prepare_email(row["id"], args[2]))
        elif command == "/reject":
            if q.transition(row["id"], ["pending", "previewed"], "rejected"):
                sync_status(row, "rejected"); message("Rejected. No email sent.")
            else: message("Cannot reject an application already processed.")
        elif command == "/manual":
            message(describe(row) + f"\nOn your Mac: python browser_apply.py {row['id']}\nSubmit manually and only then send /submitted {row['id']}.")
        elif command == "/submitted":
            if q.transition(row["id"], ["pending", "previewed", "uncertain"], "manual_submitted"):
                sync_status(row, "applied"); message("Marked submitted based on your confirmation.")
            else: message("Already processed or rejected.")
        else:
            message("Usage: /email ID recruiter@example.com")
    else:
        message("Use /help for available commands.")

def poll():
    if not configured(): raise RuntimeError("Configure TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    offset = int(OFFSET.read_text()) if OFFSET.exists() else 0
    while True:
        try:
            updates = api("getUpdates", {"offset": offset, "timeout": 25, "allowed_updates": json.dumps(["message", "callback_query"])}, timeout=35)
            for update in updates:
                # Persist offset before action. If interrupted after a send claim, no automatic resend.
                offset = update["update_id"] + 1
                OFFSET.write_text(str(offset))
                try: handle(update)
                except Exception as exc:
                    from letter_quality import LetterQualityError
                    if isinstance(exc, LetterQualityError) and is_owner(update):
                        message(f"Letter blocked: {exc}. On your Mac, run python repair_letter.py ID to regenerate the affected draft.")
                        continue
                    print(f"Bot command error: {type(exc).__name__}", flush=True)
                    if is_owner(update): message("Command failed. Check configuration and try a new review. No automatic resend.")
        except KeyboardInterrupt: return
        except Exception as exc:
            print(f"Bot polling error: {type(exc).__name__}", flush=True)
            time.sleep(8)

if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["chat-id"]:
        # Bot owner should send /start in their private chat first.
        for u in api("getUpdates", {"timeout": 0}):
            m = u.get("message", {})
            if m.get("chat", {}).get("type") == "private":
                print("Private chat ID:", m["chat"]["id"])
    else:
        poll()

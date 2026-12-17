"""Manual recovery for uncertain Gmail outcomes, never automatically retries."""
import sys
import queue_store as q
from application_service import sync_status
if __name__ == "__main__":
    if len(sys.argv) != 2: raise SystemExit("Usage: python reconcile.py ID")
    row = q.get(int(sys.argv[1]))
    if not row or row["state"] not in ("sending", "uncertain"):
        raise SystemExit("Not an ambiguous sending state.")
    print("Stop the Telegram bot before reconciliation. Check Gmail Sent and recipient.",
          "\nRecipient:", row["recipient"], "\nSubject:", row["subject"])
    choice = input("Type SENT only if confirmed sent, or NOT SENT only if confirmed not sent: ")
    if choice == "SENT" and q.transition(row["id"], ["sending", "uncertain"], "sent"):
        sync_status(row, "applied")
        print("Marked sent based on your confirmation.")
    elif choice == "NOT SENT" and q.transition(row["id"], ["sending", "uncertain"], "pending"):
        sync_status(row, "pending_review")
        print("Reset to pending. A new preview and approval are required.")
    else:
        print("No change.")

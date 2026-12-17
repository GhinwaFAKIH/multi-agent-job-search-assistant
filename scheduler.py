"""macOS launchd (local clock). Install after successful manual tests."""
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from config import ROOT, PRIVATE

AGENTS = Path.home() / "Library" / "LaunchAgents"
DOMAIN = f"gui/{os.getuid()}"

def labels():
    return {"com.portfolio.job-agent.search": "main.py", "com.portfolio.job-agent.telegram": "telegram_bot.py"}

def uninstall():
    for label in labels():
        path = AGENTS / f"{label}.plist"
        subprocess.run(["launchctl", "bootout", DOMAIN, str(path)], capture_output=True)
        path.unlink(missing_ok=True)

def install():
    if sys.platform != "darwin": raise SystemExit("This scheduler is for macOS only.")
    AGENTS.mkdir(parents=True, exist_ok=True)
    for label, script in labels().items():
        path = AGENTS / f"{label}.plist"
        subprocess.run(["launchctl", "bootout", DOMAIN, str(path)], capture_output=True)
        cfg = {"Label": label, "ProgramArguments": [sys.executable, "-u", str(ROOT / script)],
               "WorkingDirectory": str(ROOT), "StandardOutPath": str(PRIVATE / (label + ".log")),
               "StandardErrorPath": str(PRIVATE / (label + ".error.log")),
               "EnvironmentVariables": {"PATH": f"{Path(sys.executable).parent}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"},
               "ProcessType": "Background"}
        if script == "main.py":
            cfg["StartCalendarInterval"] = {"Hour": 8, "Minute": 0}
        else:
            cfg.update(RunAtLoad=True, KeepAlive=True, ThrottleInterval=15)
        path.write_bytes(plistlib.dumps(cfg))
        subprocess.run(["launchctl", "bootstrap", DOMAIN, str(path)], check=True)
        print("Installed:", label)
    print("Search scheduled for 08:00 Mac local time. Telegram bot runs while logged in.")
    print("Run python main.py now for the first search.")

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("install", "uninstall"):
        raise SystemExit("Usage: python scheduler.py install|uninstall")
    if sys.platform != "darwin": raise SystemExit("macOS only.")
    install() if sys.argv[1] == "install" else uninstall()

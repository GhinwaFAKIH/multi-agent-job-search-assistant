import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=True)
# Avoid exporting CV prompts in optional tracing. Do not enable CrewAI sharing.
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
PRIVATE = ROOT / "state"
PRIVATE.mkdir(mode=0o700, exist_ok=True)
MIN_SCORE = int(os.getenv("MIN_SCORE", "75"))
MAX_CANDIDATES = int(os.getenv("MAX_CANDIDATES", "24"))
MAX_LETTERS = int(os.getenv("MAX_LETTERS", "8"))
MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")
BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

def cv_path(language="fr"):
    name = "CV_EN_PATH" if language == "en" else "CV_FR_PATH"
    value = os.getenv(name) or os.getenv("CV_PATH", "data/cv.pdf")
    path = Path(value).expanduser()
    return (ROOT / path).resolve()

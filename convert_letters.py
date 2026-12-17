from pathlib import Path
from pdf_generator import generate_pdf
from config import ROOT

if __name__ == "__main__":
    for file in (ROOT / "applications").glob("*.txt"):
        print("Created:", generate_pdf(file))

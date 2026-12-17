
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer
)
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import A4
from pathlib import Path
from xml.sax.saxutils import escape


def generate_pdf(txt_path):

    txt_path = Path(txt_path)
    pdf_path = txt_path.with_suffix(".pdf")

    letter = txt_path.read_text(encoding="utf-8")

    styles = getSampleStyleSheet()

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        rightMargin=50,
        leftMargin=50,
        topMargin=50,
        bottomMargin=50
    )

    story = []

    for line in letter.split("\n"):

        if line.strip():
            story.append(
                Paragraph(escape(line), styles["Normal"])
            )
        else:
            story.append(Spacer(1, 10))

    doc.build(story)

    return str(pdf_path)

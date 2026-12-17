
from pypdf import PdfReader

def read_cv(file_path):
    reader = PdfReader(file_path)

    text = ""

    for page in reader.pages:
        text += (page.extract_text() or "") + "\n"

    return text


if __name__ == "__main__":
    cv = read_cv("data/cv.pdf")
    print(cv)

import datetime as dt
import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import queue_store as q
import telegram_bot as tg
from job_validator import canonical_url, is_job_url
from verification_tool import extract_listing
from search_tool import collect_candidates
from gmail_sender import build_message, valid_email
from application_service import prepare_email, approve_send
from models import Match
from letter_quality import format_letter, validate_letter_pdf, reject_placeholders, LetterQualityError
from pdf_generator import generate_pdf

def setUpModule():
    global name_patch
    name_patch = patch.dict(os.environ, {"CANDIDATE_FIRST_NAME": "Alex", "CANDIDATE_LAST_NAME": "Example"})
    name_patch.start()

def tearDownModule():
    name_patch.stop()

URL = "https://careers.example.org/jobs/123"
DESC = "Develop RDF knowledge graphs, implement SPARQL queries, design ontologies, maintain Python services and build reliable RAG pipelines. Lead data modeling, evaluate graph quality, and collaborate with researchers. Experience with semantic technologies is required."
JOB = {"title":"Knowledge Graph Engineer","company":"Example Employer","location":"Paris","description":DESC,"url":URL,"compatibility_score":81}

SAMPLE_BODY = """My doctoral research focused on semantic technologies, with particular attention to knowledge graph representation and SPARQL query processing. I am interested in applying this background to the engineering responsibilities described in your vacancy. My work involved designing graph structures, evaluating query performance, and implementing software for structured data retrieval. These projects taught me to document assumptions and evaluate technical decisions against explicit requirements.

The combination of ontology engineering, graph databases, and Python development in this role is particularly relevant to my research experience. I would bring careful problem decomposition, familiarity with academic evaluation, and an interest in reliable data pipelines. I would welcome the opportunity to develop the additional production engineering skills required by your team.

I am drawn to the applied research aspects of this position and would appreciate an opportunity to discuss the technical challenges, the collaboration with other engineers, and how my background could contribute to the project. Thank you for considering my application."""

def fixture_letter(path, text=None):
    txt = path.with_suffix(".txt")
    txt.write_text(text or format_letter(SAMPLE_BODY, JOB, "fr"), encoding="utf-8")
    generate_pdf(txt)

def html(post):
    return '<html><script type="application/ld+json">' + json.dumps(post) + '</script></html>'

class TestSource(unittest.TestCase):
    def test_filters(self):
        for url in ["https://github.com/a/b","https://fr.linkedin.com/jobs/ontology-emplois",
                    "https://fr.indeed.com/q-knowledge-graph-emplois.html",
                    "https://www.glassdoor.fr/Emploi/knowledge-graph-engineer-emplois-SRCH_KO0,24.htm"]:
            self.assertFalse(is_job_url(url))
        self.assertTrue(is_job_url("https://www.linkedin.com/jobs/view/123"))
        self.assertEqual(canonical_url(URL + "?utm_source=x&job=2"), URL + "?job=2")
    def test_search(self):
        rows, errors = collect_candidates(3, search=lambda *a,**k: [
            {"href":"https://github.com/cv/project","title":"Invalid"},
            {"href": URL,"title":"Job","body":DESC}])
        self.assertEqual([r["url"] for r in rows], [URL])
        self.assertEqual(errors, [])
    def test_listing(self):
        post={"@type":"JobPosting","title":JOB["title"],"hiringOrganization":{"name":JOB["company"]},
              "description":DESC, "validThrough":"2030-01-01",
              "jobLocation":{"address":{"addressLocality":"Paris"}}}
        result, note=extract_listing(html(post), URL, dt.date(2026,12,16))
        self.assertEqual(result["company"], JOB["company"])
        self.assertEqual(result["description"], DESC)
        post["validThrough"]="2020-01-01"
        self.assertIsNone(extract_listing(html(post), URL, dt.date(2026,12,16))[0])
        self.assertIsNone(extract_listing("<p>200 OK</p>", URL)[0])
        post["validThrough"]="2030-01-01"
        self.assertIsNone(extract_listing(html([post, {**post,"title":"Different Job"}]), URL)[0])
    def test_match(self):
        self.assertEqual(Match(technical=35,specialization=20,education=15,experience=6,location=5,
                             evidence="Source evidence from the job and CV.", gaps="None", language="fr").score,81)

class TestApproval(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=q.DB
        q.DB=Path(self.tmp.name)/"test.sqlite"
        self.cv=Path(self.tmp.name)/"cv.pdf"
        self.letter=Path(self.tmp.name)/"letter.pdf"
        self.cv.write_bytes(b"%PDF-1.4 sample CV")
        fixture_letter(self.letter)
        self.row=q.add(JOB,self.cv,self.letter,"fr")
        self.send=Mock(return_value="fake-gmail-id")
        self.inspect=Mock(return_value=(JOB,"source-backed"))
        self.sync=Mock(return_value=True)
    def tearDown(self):
        q.DB=self.old
        self.tmp.cleanup()
    def approve(self, nonce):
        return approve_send(self.row["id"], nonce, self.send, self.inspect, self.sync)
    def test_no_send_without_preview(self):
        self.approve("made-up")
        self.send.assert_not_called()
    def test_one_send_and_stale_nonce(self):
        first=prepare_email(self.row["id"],"recruiter@example.org")
        second=prepare_email(self.row["id"],"newrecruiter@example.org")
        self.approve(first["nonce"])
        self.send.assert_not_called()
        self.approve(second["nonce"])
        self.approve(second["nonce"])
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0]["recipient"], "newrecruiter@example.org")
        self.assertEqual(q.get(self.row["id"])["state"],"sent")
        self.sync.assert_called_once()
    def test_changed_attachment(self):
        draft=prepare_email(self.row["id"],"recruiter@example.org")
        self.cv.write_bytes(b"%PDF changed")
        self.approve(draft["nonce"])
        self.send.assert_not_called()
    def test_listing_unverified(self):
        draft=prepare_email(self.row["id"],"recruiter@example.org")
        self.inspect.return_value=(None,"HTTP 404")
        self.approve(draft["nonce"])
        self.send.assert_not_called()
    def test_uncertain_not_retried(self):
        draft=prepare_email(self.row["id"],"recruiter@example.org")
        self.send.side_effect=TimeoutError()
        self.approve(draft["nonce"])
        self.approve(draft["nonce"])
        self.send.assert_called_once()
        self.assertEqual(q.get(self.row["id"])["state"],"uncertain")
    def test_reject(self):
        draft=prepare_email(self.row["id"],"recruiter@example.org")
        q.transition(self.row["id"],["previewed"],"rejected")
        self.approve(draft["nonce"])
        self.send.assert_not_called()
    def test_mime(self):
        self.assertFalse(valid_email("a@example.org,b@example.org"))
        m=build_message("a@example.org","Application","Hello",self.cv,self.letter)
        self.assertEqual(m["To"],"a@example.org")
        self.assertEqual([part.get_filename() for part in m.iter_attachments()],["CV.pdf","Motivation_Letter.pdf"])
    def test_private_owner(self):
        with patch.object(tg,"TOKEN","fake"),patch.object(tg,"OWNER","123"):
            self.assertTrue(tg.is_owner({"message":{"chat":{"id":123,"type":"private"},"from":{"id":123}}}))
            self.assertFalse(tg.is_owner({"message":{"chat":{"id":123,"type":"group"},"from":{"id":123}}}))
            self.assertFalse(tg.is_owner({"message":{"chat":{"id":123,"type":"private"},"from":{"id":456}}}))


class TestDailyPipeline(unittest.TestCase):
    def test_only_source_backed_jobs_create_drafts(self):
        import main
        from reportlab.pdfgen import canvas
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            cv=folder/"cv.pdf"
            doc=canvas.Canvas(str(cv))
            doc.drawString(40, 800, "PhD Computer Science RDF OWL SPARQL AI NLP Research Engineer GraphRAG. " * 4)
            doc.save()
            match=Match(technical=35,specialization=20,education=15,experience=6,location=5,
                        evidence="RDF and SPARQL are stated in both CV and vacancy.",gaps="Production experience",language="fr")
            with patch.object(q,"DB",folder/"queue.sqlite"), patch.object(main,"PRIVATE",folder), \
                 patch.object(main,"cv_path",return_value=cv), patch.object(main,"llm_client"), \
                 patch.object(main,"collect_candidates",return_value=([{"url":"https://github.com/a/b","title":"invalid"},{"url":URL,"title":"valid"}],[])), \
                 patch.object(main,"fetch_listing",side_effect=[(None,"not a vacancy"),(JOB.copy(),"source-backed")]), \
                 patch.object(main,"evaluate",return_value=match) as evaluate, \
                 patch.object(main,"get_job",return_value=None), patch.object(main,"save_job",return_value=[JOB]) as saved, \
                 patch.object(main,"update_job",return_value=[JOB]), patch.object(main,"configured",return_value=False), \
                 patch.object(main,"generate_letter",return_value=format_letter(SAMPLE_BODY, JOB, "fr")):
                counts=main.run()
                self.assertEqual(counts["drafts"],1)
                self.assertEqual(counts["source_backed"],1)
                saved.assert_called_once()
                self.assertIn("PhD Computer Science",evaluate.call_args.args[1])
                self.assertTrue(Path(q.list_items()[0]["letter"]).read_bytes().startswith(b"%PDF"))
                self.assertEqual(q.list_items()[0]["state"],"pending")

class TestLetterQuality(unittest.TestCase):
    def test_placeholders(self):
        for text in ("[Your Name]","[City, Country]","[Date]","[Address]","{email}",
                     "TBD", "Your Phone Number", "Nom : à compléter", "Date:"):
            with self.subTest(text=text), self.assertRaises(LetterQualityError):
                reject_placeholders(text)
    def test_header_and_signature(self):
        letter = format_letter(SAMPLE_BODY, JOB, "en")
        self.assertTrue(letter.startswith("Re: Application – Knowledge Graph Engineer – Example Employer"))
        self.assertTrue(letter.endswith("Alex Example"))
        with self.assertRaises(LetterQualityError):
            format_letter("[Your Name]\n" + SAMPLE_BODY, JOB, "en")
        with self.assertRaises(LetterQualityError):
            format_letter("Dear Hiring Team,\n" + SAMPLE_BODY, JOB, "en")
    def test_pdf_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"letter.pdf"
            fixture_letter(path)
            self.assertTrue(validate_letter_pdf(path, JOB, "fr"))
            with self.assertRaises(LetterQualityError):
                validate_letter_pdf(path, {**JOB,"title":"Different role"}, "fr")
    def test_pdf_placeholder_blocks_preview(self):
        with tempfile.TemporaryDirectory() as td, patch.object(q,"DB",Path(td)/"queue.sqlite"):
            cv=Path(td)/"cv.pdf"; cv.write_bytes(b"%PDF sample")
            letter=Path(td)/"letter.pdf"
            fixture_letter(letter, "[Your Name]\n" + format_letter(SAMPLE_BODY, JOB, "fr"))
            row=q.add(JOB,cv,letter,"fr")
            with self.assertRaises(LetterQualityError):
                prepare_email(row["id"], "someone@example.org")
            self.assertEqual(q.get(row["id"])["state"], "pending")
    def test_old_preview_blocked(self):
        with tempfile.TemporaryDirectory() as td, patch.object(q,"DB",Path(td)/"queue.sqlite"):
            cv=Path(td)/"cv.pdf"; cv.write_bytes(b"%PDF sample")
            letter=Path(td)/"letter.pdf"
            fixture_letter(letter, "[Your Name]\n" + format_letter(SAMPLE_BODY, JOB, "fr"))
            row=q.add(JOB,cv,letter,"fr")
            # Simulate an approval token prepared by version 1 before the new validation.
            old=q.prepare(row["id"],"someone@example.org","Application","Hello")
            sender=Mock()
            result=approve_send(row["id"],old["nonce"],send=sender)
            self.assertIn("Letter blocked",result)
            sender.assert_not_called()
    def test_repair_revokes_preview(self):
        with tempfile.TemporaryDirectory() as td, patch.object(q,"DB",Path(td)/"queue.sqlite"):
            cv=Path(td)/"cv.pdf"; cv.write_bytes(b"%PDF sample")
            letter=Path(td)/"letter.pdf"; fixture_letter(letter)
            row=q.add(JOB,cv,letter,"fr")
            old=prepare_email(row["id"],"someone@example.org")
            revised=Path(td)/"revised.pdf"; fixture_letter(revised)
            self.assertTrue(q.replace_letter(row["id"],revised))
            self.assertIsNone(q.claim(row["id"],old["nonce"]))
            self.assertEqual(q.get(row["id"])["state"], "pending")

if __name__ == "__main__": unittest.main()

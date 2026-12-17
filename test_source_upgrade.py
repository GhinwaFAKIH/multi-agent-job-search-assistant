import datetime as dt
import json
import unittest
from job_validator import is_job_url
from search_tool import collect_candidates
from verification_tool import extract_listing, extract_smartrecruiters

TODAY = dt.date(2026,12,16)
DESC = "Develop RDF knowledge graphs and ontology models, write SPARQL and Python, implement semantic retrieval and evaluate data quality. Collaborate with the research team and document software design, experiments and reproducible results. Experience with graph technologies is required."
CNRS = "https://emploi.cnrs.fr/Offres/CDD/UMR1234-TEST-001/Default.aspx"
EU = "https://euraxess.ec.europa.eu/jobs/123456"
SR = "https://jobs.smartrecruiters.com/example/123456-ontology-engineer"

def cnrs_html(deadline="vendredi 18 décembre 2026 23:59"):
    return f"""<html><body><h1>Ingénieur de recherche</h1>
    <h3>L’unité</h3><p>Laboratoire de recherche</p>
    <h3>Lieu de Travail</h3><p>Nantes</p>
    <button>Postuler</button><div>Date limite de candidature : {deadline}</div>
    <h2>Description du Poste</h2><h3>Les Missions</h3><p>{DESC}</p>
    <h2>Ces offres pourraient aussi vous intéresser !</h2><p>Unrelated vacancy</p>
    </body></html>"""

def eu_html(deadline="31 Dec 2026 - 23:59 (Europe/Paris)"):
    return f"""<html><body><h1>Job offer</h1><h1>Postdoctoral Researcher</h1>
    <h2>Job Information</h2><div>Organisation/Company</div><div>Example University</div>
    <div>Country</div><div>France</div><div>Application Deadline</div><div>{deadline}</div>
    <h2>Offer Description</h2><p>{DESC}</p><h2>Where to apply</h2><p>Website</p>
    <a href="https://careers.example.org/apply/123">Apply now</a>
    <h2>Requirements</h2><p>PhD in Computer Science</p></body></html>"""

def smart_payload():
    return {"id":"123456","active":True,"company":{"identifier":"example","name":"Example Employer"},
            "name":"Ontology Engineer","location":{"city":"Paris","country":"fr"},
            "applyUrl":SR+"?oga=true","jobAd":{"sections":{"jobDescription":{"text":DESC}}}}

class UpgradeTests(unittest.TestCase):
    def test_noise_filtered(self):
        urls=["https://www.bing.com/aclick?x=1","https://scifind.ai/salaries",
              "https://fr.jooble.org/emploi-nlp","https://jobs.lever.co/lingarogroup?workplaceType=remote",
              "https://www.upwork.com/freelance-jobs/ontology/","https://himalayas.app/jobs/worldwide/agentic-ai",
              "https://jobs.smartrecruiters.com/example","https://euraxess.ec.europa.eu/jobs",
              "https://fr.jobsavior.com/offres-d-emploi/nantes/query-enseignant-chercheur-informatique",
              "https://scholarshipdb.net/knowledge-graph-scholarships/Program-Postdoctoral"]
        for url in urls:
            with self.subTest(url=url):
                self.assertFalse(is_job_url(url))
        rows, errors = collect_candidates(3, per_query=12, search=lambda *a,**k:[{"href":u} for u in urls]+[{"href":CNRS}])
        self.assertEqual([r["url"] for r in rows],[CNRS])
        self.assertFalse(errors)

    def test_cnrs_open_closed_expired(self):
        job, _ = extract_listing(cnrs_html(), CNRS, TODAY)
        self.assertEqual(job["company"], "CNRS – Laboratoire de recherche")
        self.assertEqual(job["location"],"Nantes")
        self.assertNotIn("Unrelated vacancy",job["description"])
        self.assertIsNone(extract_listing(cnrs_html("15 décembre 2026"),CNRS,TODAY)[0])
        self.assertIsNone(extract_listing(cnrs_html("16 décembre 2026"),CNRS,TODAY)[0])
        self.assertIsNone(extract_listing(cnrs_html().replace("<button>Postuler</button>",""),CNRS,TODAY)[0])
        self.assertIsNone(extract_listing(cnrs_html().replace("<body>","<body><h1>L'offre demandée n'est plus disponible</h1>"),CNRS,TODAY)[0])

    def test_euraxess_open_expired(self):
        job, _ = extract_listing(eu_html(),EU,TODAY)
        self.assertEqual(job["company"],"Example University")
        self.assertEqual(job["valid_through"],"2026-12-31")
        self.assertIsNone(extract_listing(eu_html("11 Dec 2026 - 23:59"),EU,TODAY)[0])
        self.assertIsNone(extract_listing(eu_html("Unknown"),EU,TODAY)[0])
        self.assertIsNone(extract_listing(eu_html(),"https://untrusted.example.org/jobs/123456",TODAY)[0])

    def test_smart_active_only(self):
        p = smart_payload()
        self.assertEqual(extract_smartrecruiters(p,SR)[0]["company"],"Example Employer")
        for change in ({"active":False},{"active":None},{"id":"123457"},{"applyUrl":"https://elsewhere.example.org"},
                       {"company":{"identifier":"other","name":"Example Employer"}}):
            with self.subTest(change=change):
                self.assertIsNone(extract_smartrecruiters({**p,**change},SR)[0])

    def test_structured_explicit_closure(self):
        post={"@type":"JobPosting","title":"Engineer","hiringOrganization":{"name":"Employer"},"description":DESC,"validThrough":"2026-12-31"}
        html="<script type='application/ld+json'>"+json.dumps(post)+"</script>"
        self.assertIsNotNone(extract_listing(html,SR,TODAY)[0])
        self.assertIsNone(extract_listing(html+"<p>This job is no longer available</p>",SR,TODAY)[0])
        self.assertIsNone(extract_listing(html+"<p>Applications are closed</p>",SR,TODAY)[0])
        post["validThrough"]="not a date"
        self.assertIsNone(extract_listing("<script type='application/ld+json'>"+json.dumps(post)+"</script>",SR,TODAY)[0])

if __name__=="__main__":
    unittest.main()

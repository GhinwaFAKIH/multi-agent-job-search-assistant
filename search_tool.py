"""Search results are collected by Python, not invented by the LLM."""
from job_validator import canonical_url, is_job_url
import re

QUERIES = [
    'site:emploi.cnrs.fr/Offres/ "intelligence artificielle" "date limite de candidature" ingénieur recherche',
    'site:euraxess.ec.europa.eu/jobs "knowledge graph" "application deadline" postdoc',
    'site:jobs.smartrecruiters.com "knowledge graph" engineer France',
    'site:jobs.lever.co "ontology" engineer Europe',
    'site:jobs.inria.fr "knowledge graph" OR "semantic web" postdoctoral research',
    'site:jobs.inria.fr "intelligence artificielle" ingénieur recherche',
    'site:recrutement.nantes-universite.fr informatique recherche recrutement',

    '"knowledge graph engineer" France Nantes Paris job',
    '"ontology engineer" OR "semantic web" job France Europe remote',
    '"graph database engineer" OR "Neo4j" emploi France',
    '"AI engineer" "RAG" France Nantes Paris careers',
    '"agentic AI" OR "LLM engineer" remote Europe job',
    '"NLP engineer" OR "data scientist" France Nantes',
    'site:emploi.cnrs.fr "intelligence artificielle" ingénieur recherche',
    'site:euraxess.ec.europa.eu/jobs "knowledge graph" postdoc',
    '"enseignant-chercheur" informatique Nantes France recrutement',
    '"knowledge graph" postdoc France Germany Belgium Switzerland',
    'site:jobs.smartrecruiters.com "knowledge graph" France',
    'site:jobs.lever.co "AI engineer" remote Europe',
]

def collect_candidates(max_candidates=24, per_query=8, search=None):
    if search is None:
        from ddgs import DDGS
        search = DDGS().text
    # Round-robin so the first query cannot monopolize the daily batch.
    groups, errors = [], []
    for query in QUERIES:
        try:
            groups.append(list(search(query, max_results=per_query)))
        except Exception as exc:
            errors.append(f"Search failed for {query}: {type(exc).__name__}")
            groups.append([])
    found = {}
    for i in range(per_query):
        for group in groups:
            if i >= len(group):
                continue
            row = group[i]
            raw = row.get("href") or row.get("url") or ""
            title = str(row.get("title", ""))
            if re.search(r"\b(?:jobs hiring work from home|search ai engineer jobs|academic salaries|browse remote jobs)\b", title, re.I):
                continue
            if not is_job_url(raw):
                continue
            url = canonical_url(raw)
            if url not in found:
                found[url] = {"url": url, "title": str(row.get("title", ""))[:300],
                              "snippet": str(row.get("body", ""))[:1000]}
            if len(found) >= max_candidates:
                return list(found.values()), errors
    return list(found.values()), errors

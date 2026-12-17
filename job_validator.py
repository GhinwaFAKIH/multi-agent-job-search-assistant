import re
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

def host_is(host, domain):
    return host == domain or host.endswith("." + domain)

def canonical_url(url):
    p = urlparse(str(url).strip())
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise ValueError("Invalid public URL")
    # Keep identifiers, remove known tracking parameters.
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                       if not (k.lower().startswith("utm_") or k.lower() in {"gclid", "fbclid", "msclkid"})])
    return urlunparse((p.scheme, p.netloc.lower(), p.path or "/", "", query, ""))

def is_job_url(url):
    try:
        p = urlparse(canonical_url(url))
    except (ValueError, TypeError):
        return False
    d, path = p.hostname.lower(), p.path.lower()
    if any(host_is(d, x) for x in ("github.com", "gitlab.com", "arxiv.org", "example.com", "bing.com", "doubleclick.net", "jooble.org", "jobsavior.com", "scholarshipdb.net")):
        return False
    if host_is(d, "linkedin.com"):
        return "/jobs/view/" in path
    if re.search(r"(^|\.)indeed\.[a-z.]+$", d):
        return path == "/viewjob"
    if re.search(r"(^|\.)glassdoor\.[a-z.]+$", d):
        return "/job-listing/" in path
    if host_is(d, "hellowork.com"):
        return bool(re.search(r"/emplois/\d+\.html$", path))
    if d == "emploi.cnrs.fr":
        return bool(re.fullmatch(r"/offres/[^/]+/[^/]+/default\.aspx/?", path))
    if d == "euraxess.ec.europa.eu":
        return bool(re.fullmatch(r"/jobs/\d+/?", path))
    if d == "jobs.smartrecruiters.com":
        return bool(re.fullmatch(r"/[a-z0-9_-]+/\d+(?:-[^/]+)?/?", path))
    if d == "jobs.lever.co":
        return bool(re.fullmatch(r"/[^/]+/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/?", path))
    if host_is(d, "upwork.com"):
        return "/jobs/~" in path or "/freelance-jobs/apply/" in path
    if host_is(d, "himalayas.app"):
        return bool(re.fullmatch(r"/companies/[^/]+/jobs/[^/]+/?", path))
    if host_is(d, "scifind.ai"):
        return path.startswith("/jobs/") and len(path.strip("/").split("/")) >= 2
    return path not in ("", "/") and not any(x in path for x in (
        "/jobs/search", "/jobs/collection", "-emplois-srch_", "/jobs/ontology-emplois", "/aclick", "/salaries", "/salary", "/search-jobs"))

def is_valid_job(job):
    return (is_job_url(job.get("url", "")) and bool(job.get("title", "").strip())
            and job.get("company", "").strip().lower() not in
            {"", "unknown", "various", "indeed", "linkedin", "glassdoor"}
            and len(job.get("description", "").strip()) >= 180)

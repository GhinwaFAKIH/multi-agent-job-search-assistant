"""Conservative source-evidence extraction. Unknown pages become manual leads."""
import datetime as dt
import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from job_validator import canonical_url, is_job_url, is_valid_job
from source_html import closure, extract_official_html

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts, self.parts, self.mailto = [], [], []
        self.capture, self.buffer, self.skip = False, [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script":
            self.capture = (a.get("type", "").lower() == "application/ld+json")
            self.buffer = []
            self.skip += 1
        elif tag == "style":
            self.skip += 1
        elif tag == "a" and str(a.get("href", "")).lower().startswith("mailto:"):
            self.mailto.append(a["href"][7:].split("?")[0])

    def handle_endtag(self, tag):
        if tag == "script":
            if self.capture:
                self.scripts.append("".join(self.buffer))
            self.capture = False
            self.skip = max(0, self.skip - 1)
        elif tag == "style":
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if self.capture:
            self.buffer.append(data)
        elif not self.skip:
            self.parts.append(data)

def plain(value):
    page = Page()
    page.feed(str(value or ""))
    return re.sub(r"\s+", " ", " ".join(page.parts)).strip()

def walk(node):
    if isinstance(node, dict):
        typ = node.get("@type", [])
        if typ == "JobPosting" or (isinstance(typ, list) and "JobPosting" in typ):
            yield node
        for value in node.values():
            if isinstance(value, (dict, list)):
                yield from walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk(item)

def expired(value, today=None):
    if not value:
        return False
    try:
        return dt.date.fromisoformat(str(value)[:10]) < (today or dt.date.today())
    except ValueError:
        return False

def location_of(post):
    places = post.get("jobLocation", [])
    if isinstance(places, dict): places = [places]
    descriptions = []
    for place in places or []:
        if not isinstance(place, dict): continue
        a = place.get("address") or {}
        if isinstance(a, str):
            descriptions.append(a)
        elif isinstance(a, dict):
            descriptions.append(", ".join(str(a[k]) for k in ("addressLocality", "addressRegion", "addressCountry") if a.get(k)))
    if post.get("jobLocationType") == "TELECOMMUTE":
        descriptions.append("Remote (check geographic eligibility)")
    return "; ".join(filter(None, descriptions)) or "Unknown"

def extract_listing(html, url, today=None):
    page = Page()
    page.feed(html)
    if closure(" ".join(page.parts)):
        return None, "Listing explicitly closed or unavailable"
    posts = []
    for raw in page.scripts:
        try:
            posts.extend(walk(json.loads(raw)))
        except (ValueError, TypeError):
            pass
    # Exact copies from duplicate markup are OK; multiple vacancies are not.
    posts = list({json.dumps(p, sort_keys=True): p for p in posts}.values())
    if not posts:
        return extract_official_html(html, url, today)
    if len(posts) != 1:
        return None, "Multiple structured vacancies; manual review needed"
    post = posts[0]
    valid = post.get("validThrough")
    if valid:
        try:
            dt.date.fromisoformat(str(valid)[:10])
        except ValueError:
            return None, "Unparseable structured deadline; manual review needed"
    if expired(valid, today):
        return None, "Application deadline passed"
    org = post.get("hiringOrganization") or {}
    if not isinstance(org, dict):
        return None, "Employer missing"
    desc = plain(post.get("description"))
    # Structured descriptions are source text, not LLM-produced.
    job = {"title": plain(post.get("title")), "company": plain(org.get("name")),
           "location": location_of(post), "description": desc[:16000],
           "url": canonical_url(url), "valid_through": str(post.get("validThrough") or ""),
           "date_posted": str(post.get("datePosted") or ""),
           "source_emails": list(dict.fromkeys(page.mailto))[:10]}
    if not is_valid_job(job):
        return None, "Incomplete or non-vacancy source"
    # A current structured listing is evidence, not proof that submissions are open.
    return job, "Source-backed listing; confirm availability before applying"

def smart_id(url, allow_apply_host=False):
    p = urlparse(url)
    if p.hostname == "jobs.smartrecruiters.com" or (allow_apply_host and p.hostname == "www.smartrecruiters.com"):
        m = re.fullmatch(r"/([a-zA-Z0-9_-]+)/(\d+)(?:-[^/]+)?/?", p.path)
        if m:
            return m.groups()
    return None

def extract_smartrecruiters(payload, url):
    identity = smart_id(url)
    if not identity or not isinstance(payload, dict):
        return None, "Invalid SmartRecruiters posting response"
    company_id, posting_id = identity
    company = payload.get("company") or {}
    if not isinstance(company, dict) or str(payload.get("id")) != posting_id or str(company.get("identifier", "")).casefold() != company_id.casefold():
        return None, "SmartRecruiters posting identity mismatch"
    if payload.get("active") is not True:
        return None, "SmartRecruiters posting activity not confirmed"
    # Ensure an application route for the same posting is advertised.
    apply_url = str(payload.get("applyUrl") or "")
    apply_identity = smart_id(apply_url, allow_apply_host=True)
    if urlparse(apply_url).scheme != "https" or not apply_identity or tuple(x.casefold() for x in apply_identity) != tuple(x.casefold() for x in identity):
        return None, "SmartRecruiters application route not confirmed"
    ad = payload.get("jobAd") or {}
    sections = ad.get("sections") or {}
    description = "\n".join(plain((sections.get(k) or {}).get("text")) for k in
                          ("jobDescription", "qualifications", "additionalInformation")).strip()
    if closure(description):
        return None, "Listing explicitly closed or unavailable"
    loc = payload.get("location") or {}
    location = ", ".join(str(loc[k]) for k in ("city", "region", "country") if loc.get(k))
    if loc.get("remote") is True:
        location += " (remote; check eligibility)"
    job = {"title":plain(payload.get("name")), "company":plain(company.get("name")),
           "location":location or "Unknown", "description":description[:16000],
           "url":canonical_url(url), "valid_through":"", "date_posted":str(payload.get("releasedDate") or ""),
           "source_emails":[], "source_method":"smartrecruiters_api"}
    if not is_valid_job(job):
        return None, "Incomplete SmartRecruiters posting"
    return job, "Active posting returned by public ATS API; confirm before applying"

def fetch_smartrecruiters(session, url):
    cid, pid = smart_id(url)
    endpoint = f"https://api.smartrecruiters.com/v1/companies/{cid}/postings/{pid}"
    check_public(endpoint)
    with session.get(endpoint, timeout=(8, 15), allow_redirects=False, stream=True,
                     headers={"Accept":"application/json","User-Agent":"MultiAgentJobSearch/1.0 (personal job search)"}) as r:
        if r.status_code != 200:
            return None, f"SmartRecruiters public API HTTP {r.status_code}; manual review needed"
        data = bytearray()
        for chunk in r.iter_content(65536):
            data.extend(chunk)
            if len(data) > 3_000_000:
                return None, "SmartRecruiters API response too large"
        return extract_smartrecruiters(json.loads(data), url)

def check_public(url):
    p = urlparse(canonical_url(url))
    if p.port not in (None, 80, 443):
        raise ValueError("Nonstandard port")
    ips = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80),
                             type=socket.SOCK_STREAM)
    if not ips or any(not ipaddress.ip_address(item[4][0]).is_global for item in ips):
        raise ValueError("Non-public host")

def fetch_listing(url):
    # Never fetch a URL generated by a model. Check every redirect and limit size.
    import requests
    if not is_job_url(url):
        return None, "Not an individual vacancy URL"
    try:
        with requests.Session() as session:
            session.trust_env = False
            current = url
            for _ in range(5):
                check_public(current)
                with session.get(current, timeout=(8, 15), allow_redirects=False,
                                 stream=True, headers={"User-Agent": "MultiAgentJobSearch/1.0 (personal job search)"}) as r:
                    if r.is_redirect:
                        current = urljoin(current, r.headers["Location"])
                        continue
                    if r.status_code != 200:
                        return None, f"HTTP {r.status_code}; not verified"
                    if not is_job_url(current):
                        return None, "Redirected to non-listing"
                    data = bytearray()
                    for chunk in r.iter_content(65536):
                        data.extend(chunk)
                        if len(data) > 3_000_000:
                            return None, "Page too large; manual review needed"
                    listing, note = extract_listing(data.decode(r.encoding or "utf-8", errors="replace"), current)
                    if not listing and note.startswith("No unique structured JobPosting") and smart_id(current):
                        return fetch_smartrecruiters(session, current)
                    return listing, note
            return None, "Too many redirects"
    except Exception as exc:
        return None, f"Unable to inspect page ({type(exc).__name__})"

"""Fail-closed extraction for explicitly supported official recruitment pages.

No search snippets, guessed company names, or LLM-produced fields are used.
Unknown page layouts, missing evidence and same-day deadline uncertainty remain
manual leads. The existing application approval and PDF checks still apply.
"""
import datetime as dt
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import urlparse
from job_validator import canonical_url, is_valid_job

def norm(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold().replace("’", "'"))
    return " ".join("".join(c for c in value if not unicodedata.combining(c)).split())

CLOSED = re.compile(
    r"\b(?:l'offre demandee n'est plus disponible|offre n'est plus disponible|"
    r"offre (?:expiree|cloturee|pourvue)|candidatures (?:cloturees|fermees)|"
    r"(?:this |the )?(?:job|position|vacancy|offer|posting) (?:is )?(?:no longer available|closed|expired|filled)|"
    r"(?:applications|application period) (?:are |is )?closed|no longer accepting applications)\b"
)

def closure(text):
    return bool(CLOSED.search(norm(text)))

class VisiblePage(HTMLParser):
    BLOCKS = {"div", "p", "section", "article", "main", "li", "dt", "dd",
              "h1", "h2", "h3", "h4", "br", "tr", "td", "th", "header", "footer"}
    VOID = {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
    OMIT = {"script","style","template","noscript","head","nav","footer"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.chunks = []
        self.headings = []
        self.controls = []
        self.heading = None
        self.control = None

    def hidden(self):
        return any(item[1] for item in self.stack)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = self.hidden() or tag in self.OMIT or "hidden" in attrs or attrs.get("aria-hidden") == "true" or bool(
            re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", attrs.get("style") or "", re.I))
        if not hidden:
            if tag in self.BLOCKS:
                self.chunks.append("\n")
            if tag in ("h1", "h2", "h3"):
                self.heading = [tag, []]
            if tag in ("a", "button") and "disabled" not in attrs and attrs.get("aria-disabled") != "true":
                self.control = [tag, []]
            if tag == "input" and attrs.get("type") in ("button", "submit") and "disabled" not in attrs:
                self.controls.append(attrs.get("value", ""))
        if tag not in self.VOID:
            self.stack.append((tag, hidden))

    def handle_endtag(self, tag):
        match = next((i for i in range(len(self.stack)-1, -1, -1) if self.stack[i][0] == tag), None)
        if match is None:
            return
        if not self.hidden():
            if self.heading and self.heading[0] == tag:
                self.headings.append((tag, " ".join(" ".join(self.heading[1]).split())))
                self.heading = None
            if self.control and self.control[0] == tag:
                self.controls.append(" ".join(" ".join(self.control[1]).split()))
                self.control = None
            if tag in self.BLOCKS:
                self.chunks.append("\n")
        del self.stack[match:]

    def handle_data(self, data):
        if not self.hidden():
            self.chunks.append(data)
            if self.heading:
                self.heading[1].append(data)
            if self.control:
                self.control[1].append(data)

    @property
    def lines(self):
        return [" ".join(line.split()) for line in "".join(self.chunks).splitlines() if line.strip()]

def unique(values):
    vals = {norm(v): v for v in values if v and norm(v)}
    return next(iter(vals.values())) if len(vals) == 1 else ""

def field(lines, *names):
    values = []
    labels = {norm(n) for n in names}
    for i, line in enumerate(lines):
        if norm(line).rstrip(":").strip() in labels and i+1 < len(lines):
            values.append(lines[i+1])
        elif ":" in line and norm(line.split(":",1)[0]) in labels:
            values.append(line.split(":",1)[1].strip())
    return unique(values)

MONTHS = {k:i for i, names in enumerate([
    "jan january janvier", "feb february fevrier", "mar march mars",
    "apr april avril", "may mai", "jun june juin", "jul july juillet",
    "aug august aout", "sep sept september septembre", "oct october octobre",
    "nov november novembre", "dec december decembre"],1) for k in names.split()}

def parse_date(text):
    text = norm(text)
    try:
        m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
        if m:
            return dt.date(*map(int,m.groups()))
        m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text)
        if m:
            day, month, year = map(int,m.groups())
            return dt.date(year,month,day)
        m = re.search(r"\b(\d{1,2})\s+([a-z]+)\.?\s+(\d{4})\b", text)
        if m and m[2] in MONTHS:
            return dt.date(int(m[3]),MONTHS[m[2]],int(m[1]))
    except ValueError:
        pass
    return None

def section(lines, names, stop):
    starts = [i for i,l in enumerate(lines) if norm(l) in names]
    if len(starts) != 1:
        return ""
    result = []
    for line in lines[starts[0]+1:]:
        if any(norm(line).startswith(x) for x in stop):
            break
        result.append(line)
    return "\n".join(result).strip()

def extract_official_html(html, url, today=None):
    today = today or dt.date.today()
    p = urlparse(url)
    cnrs = p.hostname == "emploi.cnrs.fr" and bool(re.fullmatch(r"/Offres/[^/]+/[^/]+/Default\.aspx/?",p.path,re.I))
    euraxess = p.hostname == "euraxess.ec.europa.eu" and bool(re.fullmatch(r"/jobs/\d+/?",p.path))
    if not (cnrs or euraxess):
        return None, "No unique structured JobPosting; manual review needed"
    page = VisiblePage()
    page.feed(html)
    lines = page.lines
    if closure(" ".join(lines)):
        return None, "Listing explicitly closed or unavailable"
    generic = {"job offer","jobs and career opportunities in europe","offre d'emploi","le cnrs sur le web"}
    title = unique([v for tag,v in page.headings if tag == "h1" and norm(v) not in generic])
    if cnrs:
        lab = field(lines, "L'unité", "Unité")
        company = f"CNRS – {lab}" if lab else ""
        location = field(lines, "Lieu de Travail")
        deadline_texts = []
        for i, l in enumerate(lines):
            n = norm(l)
            marker = "date limite de candidature"
            if marker in n:
                rest = n.split(marker,1)[1].lstrip(" :")
                deadline_texts.append(rest or (lines[i+1] if i+1 < len(lines) else ""))
        deadlines = [parse_date(x) for x in deadline_texts]
        deadline = deadlines[0] if deadlines and all(x == deadlines[0] for x in deadlines) else None
        description = section(lines, {"description du poste"}, ("ces offres pourraient", "offres similaires", "postuler", "date limite de candidature", "toutes les offres"))
        controls_ok = any(norm(x) in {"postuler", "apply", "apply now"} for x in page.controls)
    else:
        company = field(lines, "Organisation/Company")
        location = field(lines, "Country")
        deadline = parse_date(field(lines, "Application Deadline"))
        description = section(lines, {"offer description"}, ("where to apply","requirements","additional information","work location","contact"))
        # Include qualifications when explicitly provided in the page.
        req = section(lines, {"requirements"}, ("additional information","work location","contact","where to apply"))
        if req:
            description += "\nRequirements\n" + req
        # "Where to apply" is an actual section, not an advertisement.
        apply_section = section(lines, {"where to apply"}, ("requirements","additional information","work location","contact"))
        controls_ok = any(norm(x).startswith("apply now") for x in page.controls) or bool(
            re.search(r"https://[^\s]+|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", apply_section, re.I))
    if deadline and deadline < today:
        return None, "Application deadline passed"
    if not deadline or deadline == today:
        return None, "Official listing without a confirmed future-day deadline; manual review needed"
    job = {"title":title,"company":company,"location":location,"description":description[:16000],
           "url":canonical_url(url),"valid_through":deadline.isoformat(),"date_posted":"",
           "source_emails":[],"source_method":"official_html"}
    if not controls_ok or not location or not is_valid_job(job):
        return None, "Official page missing unique title, employer, location, description or application evidence; manual review needed"
    return job, "Official HTML listing with future deadline; confirm before applying"

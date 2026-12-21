#!/usr/bin/env python3
"""Weekly update of data/publications.json from INSPIRE-HEP.

Run every week by .github/workflows/update-publications.yml. The website reads the file and:
  - adds papers that are not yet in its list,
  - shows the citation count of each paper,
  - fills in the journal reference of papers listed as submitted or accepted once they are published,
  - shows the total number of citations in "Research impact".

Nothing is removed from the website's own list. To keep a paper out, add its arXiv number to
`autoExclude` in index.html.
"""
import datetime
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request

OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "publications.json"
QUERIES = ['a "Rocher, Antoine"', "a Rocher, Antoine"]   # tried in turn, results merged
FIRST_YEAR = 2018
NAME = re.compile(r"^Rocher,\s*A(ntoine|\.)?\s*$", re.I)  # how the name appears in author lists
FIELDS = ("control_number,titles,authors.full_name,author_count,collaborations,arxiv_eprints,dois,"
          "publication_info,citation_count,document_type,earliest_date")
JOURNALS = {
    "JCAP": "Journal of Cosmology and Astroparticle Physics",
    "Mon.Not.Roy.Astron.Soc.": "Monthly Notices of the Royal Astronomical Society",
    "Astron.Astrophys.": "Astronomy & Astrophysics",
    "Astron.J.": "The Astronomical Journal",
    "Astrophys.J.": "The Astrophysical Journal",
    "Astrophys.J.Suppl.": "The Astrophysical Journal Supplement Series",
    "Astrophys.J.Lett.": "The Astrophysical Journal Letters",
    "Phys.Rev.D": "Physical Review D",
    "Phys.Rev.Lett.": "Physical Review Letters",
    "Sci.China Phys.Mech.Astron.": "Science China Physics, Mechanics & Astronomy",
    "Open J.Astrophys.": "The Open Journal of Astrophysics",
    "Publ.Astron.Soc.Pac.": "Publications of the Astronomical Society of the Pacific",
}


def fetch(query):
    url = "https://inspirehep.net/api/literature?" + urllib.parse.urlencode(
        {"q": query, "size": 100, "sort": "mostrecent", "fields": FIELDS})
    hits = []
    while url:
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": "antoine-rocher.github.io weekly update"})
        with urllib.request.urlopen(req, timeout=60) as r:
            page = json.load(r)
        hits += page["hits"]["hits"]
        url = page.get("links", {}).get("next")
    return hits


def short_name(full):
    """'Kneib, Jean-Paul' -> 'J.-P. Kneib'; 'Ross, Ashley J.' -> 'A. J. Ross'."""
    if "," not in full:
        return full.strip()
    last, given = [s.strip() for s in full.split(",", 1)]
    words = re.findall(r"[^\s.]+", given)
    initials = " ".join("-".join(w[0].upper() + "." for w in word.split("-") if w) for word in words)
    return f"{initials} {last}".strip()


def author_line(meta):
    names = [a.get("full_name", "") for a in meta.get("authors", [])]
    count = meta.get("author_count", len(names))
    collabs = [c.get("value") for c in meta.get("collaborations", []) if c.get("value")]
    surnames = [n.split(",")[0].lower() for n in names[:6]]
    if collabs and count > 30 and surnames == sorted(surnames):  # alphabetical list: a collaboration paper
        return f"{collabs[0]} Collaboration"
    me = next((i for i, n in enumerate(names) if NAME.match(n)), None)
    upto = me + 1 if me is not None and 3 <= me < 6 else 3
    line = ", ".join(short_name(n) for n in names[:upto])
    return line + (", et al." if count > upto else "")


def plain(title):
    """Titles from INSPIRE can hold LaTeX: 'Photo-$z$', '$z \\sim 1$' -> 'Photo-z', 'z ∼ 1'."""
    for tex, txt in [(r"\sim", "∼"), (r"\times", "×"), (r"\alpha", "α"), (r"\Lambda", "Λ"), ("--", "–")]:
        title = title.replace(tex, txt)
    return re.sub(r"\s+", " ", re.sub(r"[${}]", "", title)).strip()


def record(hit):
    m = hit["metadata"]
    names = [a.get("full_name", "") for a in m.get("authors", [])]
    if not any(NAME.match(n) for n in names):
        return None
    eprint = (m.get("arxiv_eprints") or [{}])[0]
    pub = next((p for p in m.get("publication_info", []) if p.get("journal_title")), {})
    astro = any(c.startswith("astro-ph") for c in eprint.get("categories", [])) or pub.get("journal_title") in JOURNALS
    if not astro:
        return None
    year = pub.get("year") or int((m.get("earliest_date") or "0")[:4] or 0)
    if year < FIRST_YEAR:
        return None
    jt = pub.get("journal_title")
    venue = ", ".join(str(x) for x in [JOURNALS.get(jt, jt), pub.get("journal_volume"),
                                         pub.get("artid") or pub.get("page_start")] if x) if jt else "arXiv preprint"
    types = m.get("document_type", [])
    return {
        "inspire": m.get("control_number"),
        "title": plain(m["titles"][0]["title"]),
        "authors": author_line(m),
        "year": year,
        "venue": venue,
        "journal": bool(jt),
        "doi": (m.get("dois") or [{}])[0].get("value", ""),
        "arxiv": eprint.get("value", ""),
        "citations": m.get("citation_count", 0),
        "type": "article" if "article" in types else (types[0] if types else ""),
    }


def main():
    seen, papers = set(), []
    for q in QUERIES:
        try:
            hits = fetch(q)
        except Exception as e:  # keep going with the other query
            print(f"query {q!r} failed: {e}", file=sys.stderr)
            continue
        for h in hits:
            rec = record(h)
            if rec and rec["inspire"] not in seen:
                seen.add(rec["inspire"]); papers.append(rec)
    total = sum(p["citations"] for p in papers)
    print(f"{len(papers)} papers, {total} citations")

    # guard against a broken answer from INSPIRE: never replace good data with much less
    old = json.loads(OUT.read_text()) if OUT.exists() else None
    if len(papers) < 10 or (old and total < 0.7 * old.get("citations", 0)):
        sys.exit("too few papers or citations: keeping the previous file")

    papers.sort(key=lambda p: (-p["year"], p["title"].lower()))
    data = {"source": "INSPIRE-HEP", "citations": total, "papers": papers}
    if old and {k: v for k, v in old.items() if k != "updated"} == data:
        print("no change"); return
    data = {"updated": datetime.date.today().isoformat(), **data}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()

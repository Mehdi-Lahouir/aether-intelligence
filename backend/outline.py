"""Navigate numbered report sections using the selected PDF's own contents."""
import re
import unicodedata
from dataclasses import dataclass
from difflib import get_close_matches

from sqlalchemy import text

import providers
from retrieval import SOURCE


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKD",value.casefold())
                   if not unicodedata.combining(c))


# Match concepts across languages and tolerate missing accents and minor typos.
GROUPS = (
    "task tasks assignment assignments work missions mission tache taches travail realisations travaux contributions achievements مهام المهام",
    "company organisation organization employer entreprise societe organisme accueil الشركة شركة",
    "technologies tools outils techniques logiciels",
    "goals objectives objectifs هدف اهداف",
    "results resultats outcomes النتائج",
    "method methodology methodologie demarche",
    "limitations limits limites contraintes constraints",
    "projects projets",
    "skills competences المهارات",
)
CONCEPTS = {word:g.split()[0] for g in GROUPS for word in g.split()}
COMMON = set("what which were where internship when during document rapport report stage these that this have with from about name premier premiere realiser combien dans durant pour avec sont".split())


def concept(word):
    if word in CONCEPTS:
        return CONCEPTS[word]
    if len(word)>=5:
        near = get_close_matches(word,CONCEPTS,n=1,cutoff=.84)
        if near:
            return CONCEPTS[near[0]]
    return word


ENTRY = re.compile(r"(?m)^[ \t]*(\d{1,3}(?:\.\d{1,3})*)\.?[ \t]+([^\n]{2,180}?)\s*\.{4,}[. \t]*(\d{1,4})[ \t]*$")
ORDER = re.compile(r"\b(how many|number of|combien de|nombre de|كم|first|premiere?|اول|last|derniere?|اخر)\s+(\w+)")


@dataclass
class Entry:
    number: str
    title: str
    page: int
    chunks: tuple


def entries(rows):
    # A dotted line may straddle two overlapping PDF windows.
    result = {}
    pages = {}
    for row in rows:
        if not providers.usable_evidence(row["text"]):
            continue
        pages.setdefault(row["locator"]["page"],[]).append(row)
    for parts in pages.values():
        body = ""
        intervals = []
        for row in parts:
            start = row["locator"]["offset"]
            if start>len(body):
                body += "\n"*(start-len(body))
            body += row["text"][len(body)-start:]
            intervals.append((start,start+len(row["text"]),row["chunk_id"]))
        for match in ENTRY.finditer(body):
            number, title, page = match.groups()
            chunks = tuple(key for a,b,key in intervals if a<match.end() and b>match.start())
            result.setdefault(number,Entry(number," ".join(title.split()),int(page),chunks))
    return list(result.values())


def match_section(question, index):
    words = normalize(question)
    order = ORDER.search(words)
    wanted = ({concept(order[2])} if order else
              {concept(s) for s in re.findall(r"\w{4,}",words) if s not in COMMON})
    def score(entry):
        return len(wanted.intersection(concept(w) for w in re.findall(r"\w+",normalize(entry.title))))
    parent = max(index,key=lambda e:(score(e),-e.number.count("."),-len(e.title)),default=None)
    if not parent or not score(parent):
        return None
    if not order:
        return "section",[parent]
    children = [e for e in index if e.number.rpartition(".")[0]==parent.number]
    # Do not silently count a partial sequence or nested subsections.
    if not children or any(e.number!=f"{parent.number}.{i}" for i,e in enumerate(children,1)):
        return None
    if order[1] in ("first","premier","premiere","اول"):
        return "first", children[:1]
    if order[1] in ("last","dernier","derniere","اخر"):
        return "last",children[-1:]
    return "count",children


def navigate(db,p,doc,question):
    base = SOURCE + " AND d.active_id=c.ingestion_id AND d.id=:doc AND v.format='pdf'"
    params = dict(p,doc=doc)
    rows = db.execute(text(base+" AND c.body LIKE '%....%' ORDER BY c.ordinal LIMIT 33"),params).mappings().all()
    if not rows or len(rows)>32:
        return None
    match = match_section(question,entries(rows))
    if not match:
        return None
    kind, items = match
    if kind=="count":
        return kind,items,list(dict.fromkeys(k for e in items for k in e.chunks))
    item = items[0]
    # Confirm the target heading, since printed and physical page numbers may differ.
    rows = db.execute(text(base + """
        AND c.body NOT LIKE '%....%' AND c.body LIKE :prefix
        ORDER BY (c.locator->>'page'=:page) DESC,c.ordinal LIMIT 32
    """),dict(params,prefix="%"+item.number+"%",page=str(item.page))).mappings()
    for row in rows:
        body = " ".join(row["text"].split())
        if normalize(item.title) in normalize(body) and providers.usable_evidence(body):
            keys = [row["chunk_id"]]
            if kind in ("first","last"):
                keys.extend(item.chunks)
            return kind,items,list(dict.fromkeys(keys))
    return None


def describe(kind, items, lang):
    first, last = items[0],items[-1]
    if kind=="count":
        n = len(items)
        span = f"{first.number}–{last.number}"
        return {
            "fr":f"Le sommaire présente {n} rubriques ({span}). Ce décompte concerne les rubriques du rapport, pas nécessairement toutes les tâches individuelles.",
            "en":f"The contents list {n} subsections ({span}). Individual assignments may be grouped together.",
            "ar":f"يسرد الفهرس {n} أقسام فرعية ({span}). قد يشمل كل قسم عدة مهام.",
        }[lang]
    label = {
        "fr":("Première rubrique présentée","Dernière rubrique présentée"),
        "en":("First listed section","Last listed section"),
        "ar":("أول قسم في الفهرس","آخر قسم في الفهرس"),
    }[lang][int(kind=="last")]
    return f"{label} ({first.number}) — {first.title}."

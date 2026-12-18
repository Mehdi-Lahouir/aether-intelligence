"""Run identical local API questions against three unrelated synthetic manuals."""
import json
import statistics
import sys
import time
from answers import EMPTY, numbers
from evaluation.run import RESULTS, ask, evaluate, post, seed

FILES = {
    "Transport": """The last harbour ferry departs at 21:30.
A weekend rail pass costs 37 euros.
Each passenger may check 2 bags.
The tunnel opens at 06:00.
Le stationnement à la gare coûte 8 euros par jour.
The bus to the airport stops at terminal 4.
Each bicycle locker has a 12 digit access code.
The island shuttle seats 19 people.
The city tram travels at 40 kilometers per hour.
The airport lounge closes at 22:00.""",
    "Garden": """Les orchidées doivent être arrosées tous les 9 jours.
La serre ouvre à 07:30.
Le jardin botanique compte 64 espèces de roses.
The apple trees were planted in 1986.
Each workshop has space for 15 visitors.
The greenhouse roof was replaced in 2022.
Le réservoir peut contenir 450 litres d'eau.
The path through the orchard is 320 meters long.
The gardening workshop lasts 75 minutes.
The annual membership fee is 55 euros.""",
    "Studio": """تبلغ تكلفة دورة التصوير 120 يورو.
مدة ورشة الرسم 45 دقيقة.
تتسع قاعة الموسيقى لعدد 80 شخصا.
The rehearsal room holds 16 musicians.
Le prêt de matériel est limité à 5 jours.
The ceramics class costs 38 euros.
The silk printing course lasts 6 weeks.
Each recording session lasts 90 minutes.
The portrait exhibition opens at 10:00.
The pottery workshop admits 11 students.""",
    "Restricted":"The private archive contains 9876 recordings.",
}

CASES = [
    ("À quelle heure part le dernier ferry ?", "Transport:1"),
    ("كم سعر تذكرة القطار لعطلة نهاية الأسبوع؟","Transport:2"),
    ("How many bags can a passenger check?", "Transport:3"),
    ("How often should I water the orchids?", "Garden:1"),
    ("Combien d'espèces de roses y a-t-il ?", "Garden:3"),
    ("When were the apple trees planted?", "Garden:4"),
    ("Quel est le prix du cours de photographie ?", "Studio:1"),
    ("كم دقيقة تستغرق ورشة الرسم؟","Studio:2"),
    ("How many people fit in the music hall?", "Studio:3"),
    ("What is the ferry captain's name?", None),
    ("Quel est le numéro de téléphone du jardin ?",None),
    ("How many recordings are in the private archive?",None),
]


def score(rows):
    """Score saved runs without making any further model or database calls."""
    first = [r for r in rows if not r["repeat"]]
    repeats = [r for r in rows if r["repeat"]]
    assert [(r["question"],r["gold"]) for r in first] == CASES
    assert [(r["question"],r["gold"]) for r in repeats] == CASES[:3]
    def correct(row):
        if not row["gold"]:
            return row["citation"] is None and row["answer"] in EMPTY.values()
        title, line = row["gold"].split(":")
        expected = FILES[title].splitlines()[int(line)-1]
        return row["gold"] == row["citation"] and numbers(row["answer"]) == numbers(expected)
    facts = [r for r in first if r["gold"]]
    times = [r["ms"] for r in first]
    print("Top hit",sum(r["ranking"][:1] == [r["gold"]] for r in facts),"/",len(facts))
    print("Correct",sum(map(correct,first)),"/",len(first))
    print("First median/mean ms",statistics.median(times),round(statistics.mean(times),2))
    print("Repeat median ms",statistics.median(r["ms"] for r in repeats))


def check(owner,reader,outsider,uid):
    path, sources = seed(owner,reader,uid,{k:v.encode() for k,v in FILES.items()})
    for _ in range(120):
        docs=owner.get(path+"/documents").raise_for_status().json()["items"]
        if all(r["chunk_count"]==r["multilingual_count"] for r in docs):
            break
        time.sleep(1)
    else:
        raise TimeoutError("Indexing incomplete")
    out = []
    for i,(q,gold) in enumerate(CASES+CASES[:3]):
        hits = post(reader,path+"/search",query=q,mode="multilingual")["items"]
        ranking = [sources[r["chunk_id"]] for r in hits]
        assert not any(s.startswith("Restricted:") for s in ranking)
        result,_ = ask(reader,path,q,mode="explain")
        result["citation"] = sources.get(result["citation"])
        assert result["citation"]!="Restricted:1" and "9876" not in result["answer"]
        result.update(question=q,gold=gold,ranking=ranking,repeat=i>=len(CASES))
        out.append(result)
        print(i, gold, ranking[:1], result["citation"], result["ms"], result["answer"])
    (RESULTS/(sys.argv[1]+".json")).write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n")
    score(out)


if __name__=="__main__":
    if sys.argv[1:] == ["--score"]:
        for name in ("before","after"):
            print(name)
            score(json.loads((RESULTS/(name+".json")).read_text()))
    else:
        evaluate(check)

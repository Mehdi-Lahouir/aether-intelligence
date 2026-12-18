"""Compute metrics from published samples without rerunning inference."""
import json
import math
from collections import Counter
from pathlib import Path
from statistics import mean


def latency(values):
    ordered = sorted(values)
    return [ordered[math.ceil(p*len(values))-1] for p in (.5,.95)]


def summarize(cases, run):
    positive = [c for c in cases if c["gold"]]
    cited = [c for c in cases if c["citation"]]
    assert len(cases)>=100 and len(cited)>0
    tokens = Counter()
    for c in cases:
        tokens.update(c["tokens"])
    result = dict(questions=len(cases),positive=len(positive),cited=len(cited),
                  supported=len(cited)-run["broken_citations"],
                  accurate_citations=sum(c["citation"]==c["gold"] for c in cited),
                  exact_answers=sum(c["answer"]==c["expected"] for c in positive),
                  abstained={group:sum(c["group"]==group and not c["citation"] for c in cases)
                             for group in ("Denied","Unknown")},
                  chat_ms=latency([c["ms"] for c in cases]),tokens=tokens,load=[])
    result["correct"]=result["exact_answers"]+sum(result["abstained"].values())
    for mode in run["configs"]:
        ranks = [c[mode].index(c["gold"])+1 if c["gold"] in c[mode] else 0 for c in positive]
        recall = mean(bool(r) for r in ranks)
        result[mode] = dict(precision5=recall/5,recall5=recall,top1=ranks.count(1)/len(ranks),
                            mrr5=mean(1/r if r else 0 for r in ranks))
    for batch in run["load"]:
        samples = batch["samples"]
        result["load"].append(dict(workers=batch["workers"],ms=latency([s[0] for s in samples]),
                                   requests_per_second=len(samples)/batch["seconds"],
                                   errors=sum(s[1]!="ok" for s in samples)/len(samples)))
    return result


if __name__=="__main__":
    root = Path("/results")
    cases = [json.loads(s) for s in (root/"cases.jsonl").read_text().splitlines()]
    print(json.dumps(summarize(cases,json.loads((root/"run.json").read_text())),indent=2))

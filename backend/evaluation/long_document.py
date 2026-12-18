"""Long document, cross-language facts, permission revocation and warm cache."""
import json
import time
from evaluation.run import RESULTS, ask, evaluate, post, seed, upload

QUESTIONS = [
    (6, "The lighthouse was built in 1874.", "En quelle année le phare a-t-il été construit ?", "1874"),
    (63, "La profondeur du lac est de 72 mètres.", "How deep is the lake?", "72"),
    (114, "تبلغ تكلفة تذكرة دخول المتحف 18 يورو.", "How much is a museum ticket?", "18"),
]


def check(owner,reader,outsider,uid):
    path,_ = seed(owner,reader,uid,{"Reference": b"The museum gift shop sells postcards."})
    docs = path+"/documents"
    lines = [f"Field observation {i} records weather at the northern station. "
             f"Staff counted {i+30} migratory birds in the wetlands and photographed the nesting area. "
             "The team reviewed the maps and marked footpaths for maintenance." for i in range(120)]
    for i,fact,_,_ in QUESTIONS:
        lines[i-1] = fact+" Visitors can obtain printed maps from the information kiosk."
    item = upload(owner,docs,"Travel guide","\n".join(lines).encode())
    doc = item["document_id"]
    access = docs+"/"+doc+"/access"
    owner.put(access,json={"visibility":"workspace"}).raise_for_status()
    for _ in range(150):
        status = next(r for r in owner.get(docs).json()["items"] if r["id"]==doc)
        if status["multilingual_count"]==len(lines):
            break
        time.sleep(1)
    else:
        raise TimeoutError("Indexing incomplete")
    out = []
    for line,_,q,value in QUESTIONS+QUESTIONS[:1]:
        opts = dict(mode="explain",filters={"document_id":doc})
        result,history = ask(reader,path,q,**opts)
        ref = result.pop("citation")
        source = reader.get(path+"/chunks/"+ref).raise_for_status().json() if ref else {}
        result.update(question=q,expected_line=line,actual_line=source.get("locator",{}).get("line"))
        result["passed"]=result["actual_line"]==line and value in result["answer"]
        out.append(result)
        print(result)
    assert ref and out[-1]["passed"]
    owner.put(access,json={"visibility":"restricted"}).raise_for_status()
    assert reader.get(path+"/chunks/"+ref).status_code==404
    assert reader.get(history).json()["items"][-1]["redacted"]
    denied,_ = ask(reader,path,q,**opts)
    assert not denied["citation"] and value not in denied["answer"]
    (RESULTS/"long.json").write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n")
    assert all(r["passed"] for r in out), "Wrong fact or citation in travel guide"
    print("Revocation overrides cached answer")


if __name__=="__main__":
    evaluate(check)

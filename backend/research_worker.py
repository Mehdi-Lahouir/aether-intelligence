"""One LangGraph transition per database transaction. Never serialize database handles."""
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import TypedDict
from uuid import UUID, uuid4

from langgraph.graph import END, START, StateGraph
from sqlalchemy import text

import providers
from database import engine
from research import permitted
from retrieval import overview_page, wants_overview, Filters, Search, retrieve, sources, terms


class State(TypedDict, total=False):
    stage: str
    queries: list[str]
    evidence: list[str]
    selected: list[str]
    matches: dict[str,list[str]]
    gaps: list[str]
    draft: str
    revision: int
    calls: int
    trace: list[str]
    overview: bool


class StopRun(Exception):
    pass


def planner(task):
    topic = re.sub(r"^(please )?(compare|summarize|analyse|analyze|research|contrast)\s+",
                   "", task, flags=re.I)
    parts = [q.strip() for q in re.split(r";|\s+(?:versus|vs\.?|and)\s+",topic,flags=re.I)
             if q.strip()]
    return {"queries":(parts or [task])[:3], "stage":"researcher"}


def researcher(state, db, p, job):
    if len(job.document_ids)==1 and len(state["queries"])==1 and wants_overview(job.task):
        page = overview_page(db,p,job.document_ids[0],job.task)
        if page:
            return {"matches":{state["queries"][0]:page},"evidence":page,
                    "overview":True,"stage":"analyst"}
    ids = []
    matches = {query:[] for query in state["queries"]}
    for doc in job.document_ids or [None]:
        for query in state["queries"]:
            search = Search(query=query,limit=12,filters=Filters(document_id=doc))
            rows = retrieve(db,p,search)["items"]
            wanted = set(terms(query))
            for row in rows:
                if not providers.usable_evidence(row["text"]):
                    continue
                overlap = wanted.intersection(terms(row["text"]))
                if row.get("similarity",0) >= 0.42 or (wanted and len(overlap)*2 >= len(wanted)):
                    ids.append(str(row["chunk_id"]))
                    matches[query].append(str(row["chunk_id"]))
    return {"matches":matches,"evidence":list(dict.fromkeys(ids)), "stage":"analyst"}


def analyst(state, evidence, job):
    if state.get("overview"):
        return {"selected":state["evidence"],"calls":0,"stage":"writer"}
    groups = {}
    for key in state["evidence"]:
        row = evidence[key]
        groups.setdefault(row["document_id"],[]).append(key)
    selected = []
    calls = 0
    for keys in list(groups.values())[:4]:
        # At most four 8-token selections. The model never supplies a quote or URL.
        candidates = keys[:3]
        pick = 1
        if len(candidates)>1:
            calls += 1
            try:
                pick = providers.select(job.task,[evidence[k] for k in candidates],job.tenant_id)
            except providers.ModelUnavailable:
                pick = 1
        if pick:
            selected.append(candidates[pick-1])
    if job.document_ids:
        selected.sort(key=lambda k:job.document_ids.index(evidence[k]["document_id"]))
    return {"selected":selected,"calls":calls,"stage":"writer"}


def compose(job, evidence, selected, gaps=()):
    lines = ["## Findings"]
    for i, key in enumerate(selected,1):
        row = evidence[key]
        lines.append(f"[{i}] {row['title']}\n" + "\n".join("> "+s for s in row["text"].splitlines()))
    covered = {evidence[k].get("document_id",k) for k in selected}
    if len(covered)>1:
        lines.append("## Comparison")
        quotes = [evidence[k]["text"] for k in selected]
        if len(set(quotes)) == 1:
            lines.append("The cited passages have identical wording.")
        else:
            amounts = [re.findall(r"\b(\d{1,8}) (days?|hours?|euros?)\b",q,re.I) for q in quotes]
            patterns = [re.sub(r"\b\d+\b","#",q.casefold()) for q in quotes]
            if (len(quotes)==2 and len(set(patterns))==1 and
                    all(len(a)==1 for a in amounts) and
                    all(len(re.findall(r"\d+",q))==1 for q in quotes)):
                delta = int(amounts[1][0][0])-int(amounts[0][0][0])
                unit = amounts[0][0][1].lower().rstrip("s")
                unit += "" if abs(delta)==1 else "s"
                relation = "higher" if delta>0 else "lower"
                if delta:
                    lines.append(f"The figure in [2] is {abs(delta)} {unit} {relation} than in [1].")
            else:
                lines.append("The cited passages differ in wording.")
            values = [re.findall(r"\b\d+(?:[.,]\d+)?(?:\s*(?:days?|hours?|euros?|USD|EUR|%))?",q,re.I)
                      for q in quotes]
            if any(values):
                lines.append("Figures mentioned in each passage")
                for i, figures in enumerate(values,1):
                    lines.append(f"[{i}] "+(", ".join(figures[:10]) or "No explicit figures"))
    if not selected:
        lines.append("No relevant passage was found in the accessible documents.")
    if job.document_ids:
        missing = len(job.document_ids)-len(covered)
        if missing:
            lines.append(f"Evidence missing for {missing} requested document(s).")
    if len(covered)<2 and re.search(r"compare|contrast|versus|\bvs\b",job.task,re.I):
        lines.append("A comparison requires evidence from at least two documents.")
    for query in gaps:
        lines.append(f"No cited passage covers the requested topic '{query}'.")
    return "\n\n".join(lines)


def writer(state, evidence, job):
    return {"draft":compose(job,evidence,state["selected"],state.get("gaps",[])), "stage":"reviewer"}


def reviewer(state, evidence, job):
    # Reconstruct the expected report from fresh source rows. Allow one rewrite.
    keys = state["selected"]
    valid = list(dict.fromkeys(k for k in keys if k in evidence))
    gaps = [topic for topic, ids in state.get("matches",{}).items() if not set(valid).intersection(ids)]
    if keys != valid or state["draft"] != compose(job,evidence,valid,gaps):
        if state.get("revision"):
            raise StopRun("review_failed")
        return {"stage":"writer","gaps":gaps,"selected":valid,"revision":1,"draft":""}
    return {"stage":"done"}


def graph(db, p, job, evidence):
    flow = StateGraph(State)
    stages = {
        "planner":lambda s:planner(job.task),
        "researcher":lambda s:researcher(s,db,p,job),
        "analyst":lambda s:analyst(s,evidence,job),
        "writer":lambda s:writer(s,evidence,job),
        "reviewer":lambda s:reviewer(s,evidence,job),
    }
    for name, function in stages.items():
        flow.add_node(name,function)
        flow.add_edge(name,END)
    flow.add_node("coordinator",lambda s:{"trace":[*s.get("trace",[]),s["stage"]]})
    flow.add_edge(START,"coordinator")
    flow.add_conditional_edges("coordinator",lambda s:s["stage"],{k:k for k in stages})
    return flow.compile()


def checked(db,p,job,state):
    if datetime.now(timezone.utc)>=job.deadline:
        raise StopRun("deadline")
    if not db.scalar(text("SELECT workspace_role(:t,:w)"),p) or not permitted(db,p,job.document_ids):
        raise StopRun("access_changed")
    ids = state.get("evidence",[])
    rows = sources(db,p,[UUID(k) for k in ids],active=True)
    if len(rows)!=len(ids):
        raise StopRun("access_changed")
    return {str(k):v for k,v in rows.items()}


def advance(db, job):
    if job.steps >= 7:
        raise StopRun("step_limit")
    p = {"t":job.tenant_id,"w":job.workspace_id,"id":job.id}
    evidence = checked(db,p,job,job.checkpoint)
    state = graph(db,p,job,evidence).invoke(job.checkpoint)
    checked(db,p,job,state)
    mid = None
    if state["stage"]=="done":
        mid = uuid4()
        db.execute(text("""
            INSERT INTO messages(tenant_id,workspace_id,thread_id,id,role,body,evidence,citations,provider)
            VALUES (:t,:w,:tid,:mid,'assistant',:report,:ids,:cited,'research')
        """),dict(p,tid=job.thread_id,mid=mid,report=state["draft"],
                  ids=[UUID(k) for k in state["evidence"]],cited=[UUID(k) for k in state["selected"]]))
        state.pop("draft")
    db.execute(text("""
        UPDATE research_runs SET checkpoint=CAST(:state AS jsonb),steps=steps+1,
            status=:status,result_message_id=:mid WHERE id=:id
    """),dict(p,state=json.dumps(state),status="ready" if mid else "running",mid=mid))


def tick():
    with engine.begin() as db:
        claim = db.execute(text("SELECT * FROM next_research()")).first()
        if not claim:
            return False
        db.execute(text("SELECT set_config('app.actor',:actor,true)"),{"actor":str(claim.principal)})
        job = db.execute(text("SELECT * FROM research_runs WHERE id=:id"),{"id":claim.run_id}).one()
        try:
            with db.begin_nested():
                advance(db,job)
        except Exception as exc:
            code = str(exc) if isinstance(exc,StopRun) else "stage_failed"
            logging.warning("run=%s stage=%s error=%s",job.id,job.checkpoint["stage"],type(exc).__name__)
            db.execute(text("""
                UPDATE research_runs SET status='failed',error_code=:code,
                    checkpoint=checkpoint-'draft' WHERE id=:id
            """),{"code":code,"id":job.id})
    return True


if __name__ == "__main__":
    while True:
        try:
            if not tick():
                time.sleep(1)
        except Exception as exc:
            logging.warning("Research worker retry after %s",type(exc).__name__)
            time.sleep(3)

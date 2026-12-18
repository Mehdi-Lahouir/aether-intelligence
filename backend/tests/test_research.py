import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

import research_worker as worker


def job():
    return SimpleNamespace(task="Compare annual leave",document_ids=[],tenant_id=uuid4())


def test_graph_restarts_between_steps(monkeypatch):
    docs = [uuid4(),uuid4()]
    rows = [{"document_id":doc,"chunk_id":uuid4(),"title":str(i),
             "text":f"Annual leave is {20+5*i} days."} for i,doc in enumerate(docs)]
    monkeypatch.setattr(worker,"retrieve",lambda *args:{"items":rows})
    state = {"stage":"planner"}
    data = {}
    task = job()
    for _ in range(5):
        state = worker.graph(None,{},task,data).invoke(json.loads(json.dumps(state)))
        data = {str(r["chunk_id"]):r for r in rows}
    assert state["trace"] == ["planner","researcher","analyst","writer","reviewer"]
    assert state["stage"]=="done" and len(state["selected"])==2
    assert "5 days higher" in state["draft"]


def test_reviewer_bounds_revisions():
    state = {"draft":"unsupported","selected":[]}
    revision = worker.reviewer(state,{},job())
    assert revision["stage"]=="writer"
    with pytest.raises(worker.StopRun,match="review_failed"):
        worker.reviewer(dict(state,revision=1),{},job())


def test_insufficient_evidence():
    assert "at least two" in worker.compose(job(),{},[])


def test_no_false_numeric_comparison():
    sources = {"a":{"title":"First","text":"Leave is 10 days."},
               "b":{"title":"Second","text":"Shipping takes 15 days."}}
    assert "5 days higher" not in worker.compose(job(),sources,["a","b"])


def test_unanswered_topic_triggers_revision():
    task = job()
    evidence = {"a":{"title":"First","text":"Leave is 10 days."}}
    state = {"selected":["a"], "matches":{"leave":["a"],"pension":[]}}
    state.update(worker.writer(state,evidence,task))
    state.update(worker.reviewer(state,evidence,task))
    assert state["revision"]==1 and state["gaps"]==["pension"]
    state.update(worker.writer(state,evidence,task))
    assert "pension" in state["draft"]
    assert worker.reviewer(state,evidence,task)["stage"]=="done"


def test_model_choice_and_fallback(monkeypatch):
    doc = uuid4()
    rows = {k:{"document_id":doc,"text":k} for k in ("a","b")}
    state = {"evidence":["a","b"]}
    monkeypatch.setattr(worker.providers,"select",lambda *a:2)
    assert worker.analyst(state,rows,job())["selected"]==["b"]
    def offline(*args):
        raise worker.providers.ModelUnavailable()
    monkeypatch.setattr(worker.providers,"select",offline)
    assert worker.analyst(state,rows,job())["selected"]==["a"]


def test_internship_overview_keeps_page_together(monkeypatch):
    task = job()
    task.task = "what the job that has been done during the internship"
    task.document_ids = [uuid4()]
    monkeypatch.setattr(worker,"overview_page",lambda *args:["first","second"])
    state = worker.researcher(worker.planner(task.task),None,{},task)
    data = {k:dict(title="Report",text=k,document_id=task.document_ids[0])
            for k in state["evidence"]}
    selected = worker.analyst(state,data,task)["selected"]
    assert selected == ["first","second"]
    report = worker.compose(task,data,selected)
    assert "Comparison" not in report and "missing" not in report
    assert not worker.wants_overview("What was the internship salary?")

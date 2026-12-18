import pytest
import answers
import outline
import chat
from uuid import uuid4
from fastapi import HTTPException


def contents():
    data = ("1. Présentation de l’entreprise ....... 2\n"
            "2. Réalisations ....................... 5\n"
            "2.1 Design ............................ 6\n"
            "2.1.1 Notes ........................... 7\n"
            "2.2 Implementation .................... 8\n"
            "2.3 Tests ............................. 9\n")
    rows = [{"locator":{"page":1,"offset":start},"chunk_id":i,"text":data[start:end]}
            for i,(start,end) in enumerate([(0,110),(103,len(data))])]
    return outline.entries(rows)


def test_overlapping_contents_and_nested_sections():
    index = contents()
    kind, matched = outline.match_section("Combien de taches réalisées ?", index)
    assert kind=="count"
    assert [entry.number for entry in matched]==["2.1","2.2","2.3"]
    assert matched[0].chunks==(0,1)
    assert "3 rubriques" in outline.describe(kind,matched,"fr")
    incomplete = [entry for entry in index if entry.number!="2.2"]
    assert not outline.match_section("How many tasks?",incomplete)


def test_first_item_and_cross_language_heading():
    index = contents()
    kind, items = outline.match_section("c'est le premier taches qu il a realiser",index)
    assert kind=="first" and items[0].title=="Design"
    kind, items = outline.match_section("what is the name of the compony?",index)
    assert kind=="section" and items[0].page==2
    assert not outline.match_section("How many days did the tasks take?",index)


def test_changed_permissions_block_outline(monkeypatch):
    body = chat.Question(question="How many tasks?",mode="explain",
                         filters={"document_id":uuid4()})
    monkeypatch.setattr(outline,"navigate",lambda *a:("count",contents(),[uuid4()]))
    monkeypatch.setattr(chat,"sources",lambda *a,**k:{})
    with pytest.raises(HTTPException) as exc:
        chat.document_answer(None,{},body,"en")
    assert exc.value.status_code==409


@pytest.mark.parametrize("reply",[
    "The passage does not provide the answer.",
    "Le document ne mentionne pas cette information.",
    "لم يتم ذكر هذه المعلومة.",
])
def test_model_refusals_do_not_become_cited_answers(monkeypatch,reply):
    monkeypatch.setattr(answers,"complete",lambda *a,**kw:reply)
    assert answers.explain("Question", "Evidence", "fr") is None

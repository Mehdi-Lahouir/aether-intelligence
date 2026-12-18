import pytest

import providers
from chat import choose
from retrieval import Search, variants


def test_hosted_timeout_falls_back_to_local(monkeypatch):
    monkeypatch.setenv("HOSTED_TENANTS","allowed")
    monkeypatch.setenv("HOSTED_MODEL","test")
    monkeypatch.setenv("HOSTED_URL","https://example.invalid/chat")
    monkeypatch.setenv("HOSTED_TOKEN","test")
    calls = []

    def fake(url, payload, timeout, token):
        calls.append((url,token))
        if token:
            raise providers.ModelUnavailable()
        return {"choices":[{"message":{"content":"1"}}]}

    monkeypatch.setattr(providers,"post",fake)
    rows = [{"text":"A supported quote"}]
    with pytest.raises(providers.ModelUnavailable):
        providers.select("question",rows,"other",True)
    assert not calls
    assert choose("question",rows,"allowed",True) == (rows[0],"local")
    assert len(calls)==2 and calls[1][1] is None


def test_invalid_reference_and_offline(monkeypatch):
    rows = [{"text":"HR covers travel expenses"}]
    monkeypatch.setattr(providers,"post",lambda *a:{"choices":[{"message":{"content":"9"}}]})
    assert choose("vacation",rows,"t",False) == (None,"none")
    def timeout(*args):
        raise providers.ModelUnavailable()
    monkeypatch.setattr(providers,"post",timeout)
    assert choose("travel expenses",rows,"t",False) == (rows[0],"exact-match")


def test_rewrite():
    assert variants(Search(query="What is leave and travel?", multi_query=True)) == [
        "leave travel","What is leave and travel?","What is leave","travel"]

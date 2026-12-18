import json
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

import providers
from access import DB
from workspace import check

PREFIX = "/api/v1/tenants/{tenant_id}/workspaces/{workspace_id}"
router = APIRouter(prefix=PREFIX, tags=["Retrieval"])


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: UUID | None = None
    format: Literal["txt","pdf","csv","docx","xlsx"] | None = None


class Search(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    query: str = Field(min_length=1, max_length=450, pattern=r"^[^\x00]+$")
    limit: int = Field(default=5, ge=1, le=20)
    filters: Filters = Field(default_factory=Filters)
    mode: Literal["vector","keyword","hybrid","multilingual"] = "hybrid"
    contextual: bool = True
    rerank: bool = True
    rewrite: bool = True
    multi_query: bool = False


SOURCE = """
    SELECT c.id AS chunk_id,c.document_id,j.version_id,d.title,v.format,
           c.locator,c.body AS text
    FROM chunks c JOIN documents d
      ON (d.tenant_id,d.workspace_id,d.id)=(c.tenant_id,c.workspace_id,c.document_id)
    JOIN ingestions j ON j.id=c.ingestion_id
    JOIN versions v ON (v.tenant_id,v.workspace_id,v.document_id,v.id)=
                       (j.tenant_id,j.workspace_id,j.document_id,j.version_id)
    WHERE c.tenant_id=:t AND c.workspace_id=:w
"""


def sources(db, p, ids, active=False):
    if not ids:
        return {}
    sql = SOURCE + " AND c.id=ANY(CAST(:ids AS uuid[]))"
    if active:
        sql += " AND d.active_id=c.ingestion_id"
    rows = db.execute(text(sql), dict(p, ids=list(ids))).mappings()
    return {r.chunk_id:dict(r) for r in rows}


STOP = set("a an and are can could do does for from how i in is it many of on or please tell me the to what when where which who with".split())


def terms(value):
    return [s for s in re.findall(r"[^\W_]+", value.casefold()) if s not in STOP][:32]


def variants(body):
    original = body.query
    clean = " ".join(terms(original)) or original
    result = [clean if body.rewrite else original]
    if body.multi_query:
        result.extend([original, clean])
        result.extend(part.strip() for part in re.split(r"\s+and\s+|[?;]",original, flags=re.I)
                      if part.strip())
    return list(dict.fromkeys(result))[:4]


def retrieve(db, p, body):
    # Both rankings operate on the same RLS-filtered active versions.
    base = SOURCE + " AND d.active_id=c.ingestion_id"
    params = dict(p)
    for field, column in (("document_id","c.document_id"),("format","v.format")):
        value = getattr(body.filters, field)
        if value is not None:
            base += f" AND {column}=:{field}"
            params[field] = value
    hits = {}
    fallback = False

    def add(rows, method):
        for rank, row in enumerate(rows,1):
            item = hits.setdefault(row.chunk_id, dict(row, score=0.0, methods=[]))
            item["score"] += 1/(60+rank)
            if method not in item["methods"]:
                item["methods"].append(method)
            if method == "vector":
                item["similarity"] = max(item.get("similarity",-1),row.metric)

    multilingual = body.mode == "multilingual"
    for query in ([body.query] if multilingual else variants(body)):
        if body.mode in ("hybrid","keyword"):
            tokens = terms(query) or re.findall(r"[^\W_]+", query)[:16]
            if tokens:
                ts = "to_tsquery('english',:q)"
                vec = "c.search_vector"
                if body.contextual:
                    vec = "(c.search_vector || setweight(to_tsvector('english',d.title),'B'))"
                sql = base.replace("FROM chunks",f",ts_rank_cd({vec},{ts}) AS metric FROM chunks")
                sql += f" AND {vec} @@ {ts} ORDER BY metric DESC,c.id LIMIT 40"
                add(db.execute(text(sql), dict(params,q=" | ".join(tokens))).mappings(),"keyword")
        if body.mode != "keyword" and not fallback:
            try:
                vector = providers.embed(query, prefix="query: ") if multilingual else providers.embed(query)
            except providers.ModelUnavailable:
                if body.mode != "hybrid":
                    raise HTTPException(503,"Embedding provider unavailable") from None
                fallback = True
                continue
            column = "e5_embedding" if multilingual else "embedding"
            sql = base.replace("FROM chunks",f",1-(c.{column} <=> CAST(:v AS vector)) AS metric FROM chunks")
            sql += f" AND c.{column} IS NOT NULL ORDER BY metric DESC,c.id LIMIT 40"
            add(db.execute(text(sql), dict(params,v=json.dumps(vector))).mappings(),"vector")

    wanted = set(terms(body.query))
    for hit in hits.values():
        hit.pop("metric")
        words = set(terms(hit["text"]))
        overlap = len(words & wanted) / max(1,len(wanted))
        if body.rerank and not multilingual:
            hit["score"] *= 1 + overlap + 0.3*max(0,hit.get("similarity",0))
    ranked = sorted(hits.values(),key=lambda x:-x["score"])[:body.limit]
    # Embedding calls can outlive a permission grant or active version.
    visible = sources(db,p,[r["chunk_id"] for r in ranked],active=True)
    return {"items":[r for r in ranked if r["chunk_id"] in visible],
            "keyword_fallback":fallback}


@router.post("/search")
def search(tenant_id: UUID, workspace_id: UUID, body: Search, db: DB):
    return retrieve(db, check(db,tenant_id,workspace_id), body)


@router.get("/chunks/{chunk_id}")
def passage(tenant_id: UUID, workspace_id: UUID, chunk_id: UUID, db: DB):
    item = sources(db,check(db,tenant_id,workspace_id),[chunk_id]).get(chunk_id)
    if not item:
        raise HTTPException(404,"Passage not found")
    return item


def wants_overview(task):
    task = task.casefold()
    if re.fullmatch(r"(?:.*\b(?:sujet|thème|objet|résumé|topic|subject|summary|overview) (?:de|du|of) (?:ce |cet |this |the )?(?:document|rapport|report|pdf)|what is this (?:document|report|pdf) about|ما موضوع هذا المستند)\s*[?.!؟]*", task):
        return True
    return bool(re.search(r"\b(?:internship|stage|placement|التدريب)\b",task)
                and re.search(r"\b(?:work|job|tasks?|missions?|travaux|accomplishments|responsibilities|مهام|المهام)\b",task)
                and not re.search(r"\b(?:salary|pay|cost|salaire|rémunération|راتب)\b",task))


def overview_page(db,p,doc,task):
    # Look for a report's own abstract before ranking individual fragments.
    sql = SOURCE + r"""
        AND d.active_id=c.ingestion_id AND d.id=:doc
        AND c.locator ? 'page' AND c.locator->>'offset'='0'
        AND c.body ~* '^[[:space:]0-9]*(résumé|abstract|executive summary|summary|ملخص)[[:space:]]'
        ORDER BY c.ordinal LIMIT 3"""
    for row in db.execute(text(sql),dict(p,doc=doc)).mappings():
        if re.search(r"\b(?:internship|stage|placement|التدريب)\b",task,re.I) and not re.search(r"\b(?:internship|stage|placement|التدريب)\b",row["text"],re.I):
            continue
        parts = db.execute(text(SOURCE + """
            AND d.active_id=c.ingestion_id AND d.id=:doc
            AND c.locator->>'page'=:page ORDER BY c.ordinal LIMIT 4"""),
            dict(p,doc=doc,page=str(row["locator"]["page"]))).mappings()
        return [str(r["chunk_id"]) for r in parts if providers.usable_evidence(r["text"])]
    return []

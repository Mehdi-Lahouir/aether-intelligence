# Architecture and decisions

Proposed decisions for M1. Review after measuring the first working scenario.

~~~mermaid
flowchart LR
  UI[Angular] --> ID[Keycloak]
  UI --> API[FastAPI]
  API --> DB[(PostgreSQL + pgvector)]
  API --> R[(Redis)]
  API --> S[(MinIO)]
  DB --> Relay[Outbox relay]
  Relay --> Q[RabbitMQ]
  Q --> W[Workers]
  W --> S
  W --> DB
  W --> M[Model adapters]
  API --> M
  API --> O[OpenTelemetry]
  W --> O
~~~

## Decisions

1. **Modular monolith with separate workers.** One Python codebase with identity, documents, retrieval, chat and research modules. Workers scale independently. Shared migrations simplify transactions but require coordinated releases.
2. **PostgreSQL for metadata, text and vectors.** Combine full-text and pgvector ranking using reciprocal rank fusion. This keeps access checks close to data. Benchmark filtered recall and database load before considering a separate search service.
3. **Durable jobs through RabbitMQ.** Redis handles short-lived rate counters. PostgreSQL owns job state. Extra infrastructure buys independent retries and queue backpressure.
4. **Docker-only workflow.** Compose runs Angular, FastAPI, workers, relay, Keycloak, data services and tooling. Bind mount source, keep dependencies and data in named volumes. Run lint, migrations, builds, tests and Terraform in containers. Pin images and lock dependencies. Image pulls and package downloads during builds still require network access.
5. **Model boundary.** Use separate embedding and generation interfaces. Local inference runs in internal llama.cpp containers. Hosted generation requires explicit tenant opt-in. Never send restricted data to an unapproved provider. Set deadlines and allow one approved fallback before streaming begins. After partial output, mark interrupted and require retry.

## Processing

Upload to a private object key, validate size and type, then commit version, ingestion job and outbox event together. Sweep abandoned objects. Relay publishes IDs only with broker confirmation. A worker claims a timed lease, extracts text in a resource-limited parser, preserves source locations, chunks, embeds and writes a staged index. Publish by atomically switching the document's active index if the job is still current. Acknowledge after commit. Retry transient errors with bounded exponential backoff, then dead-letter. Reject corrupt inputs without repeated retries.

For chat, authenticate, resolve workspace rights and filter candidates before ranking. Rerank authorized chunks, build a bounded context and stream the answer. Validate citation IDs against supplied evidence. Suppress unsupported references and flag missing evidence. Save evidence dependencies for every generated response.

For research, a LangGraph coordinator checkpoints planner, researcher, analyst, writer and reviewer outputs. The reviewer can request one revision. Bound steps, tokens and duration. Resume only after checking current permissions. Tools expose authorized search and passage reads only.

## Threats and operations

- Verify Keycloak issuer, audience, signature and expiry. Use authorization code with PKCE for the browser. Resolve membership from PostgreSQL on each request. Never trust a tenant header.
- Treat files and retrieved text as untrusted. Disable macros, limit decompression and isolate parsing. Keep tool permissions outside prompts. Test instructions embedded in documents.
- Recheck access at prompt assembly, before returning saved results and on citation reads. Block an entire derived response if any dependency becomes inaccessible. No shared answer cache.
- Limit request size, concurrency and token budgets per tenant and principal. Store secrets outside Git. Run containers as non-root where supported and expose only required ports.
- Trace request, job and model calls by opaque ID. Exclude content, credentials and prompts from logs. Alert on queue age, dead letters, provider failures and elevated latency.
- Proposed staging uses Cloud Run for HTTP, Cloud SQL, Cloud Storage and a continuously running worker environment. Confirm broker hosting, compute cost and local model capacity before provisioning. Test restoring database and object versions together and rebuilding indexes.

## M1 review

The first implementation boundary is health checks and migrations. Give the API a separate non-owner login from day one. Before adding tenant data, enforce scoped keys and test isolation with the runtime login. Use a separate, narrowly scoped path for creating the first tenant and membership to avoid requiring membership before it exists.

Research checkpoints must carry the IDs of all consulted passages. Revalidate them on resume and before emitting results. A revoked document must invalidate dependent summaries even if the final answer never cites it.

Use GitHub Actions for this GitHub repository. Keep the test command portable through Compose. Defer broker and model containers until their first consumers exist.

## M3 implementation decisions

Use a single ingestion row for the job, replay record and transactional outbox. The relay locks due rows with SKIP LOCKED and clears dispatch_at after RabbitMQ confirms durable publication. Crashes can duplicate delivery. A conditional claim starts a 90-second lease. Attempt numbers fence off stale workers. The relay requeues expired leases. Retry transient errors after 2 and 4 seconds. At three attempts or on invalid content, mark failed and publish the job ID to aether.ingest.dead. Reprocess the source version through the API after correcting a transient cause. Upload a corrected version for invalid content.

The parser runs in a child process with a clean environment, 768 MiB address-space cap, 15 CPU seconds and 25 seconds wall time. It shares the worker network and filesystem. This is limited isolation for local development. Office archives are limited to 3,000 entries and 50 MB expanded. The parser rejects VBA projects, reads cached spreadsheet values and skips OCR. Each document is limited to five million normalized characters and 20,000 passages. Split long sections into 1,200-character passages with 120-character overlap. Offsets refer to normalized, trimmed text within the source section.

Local limitations include the legacy storage image, broad storage credentials, and a shared worker database role with cross-workspace ingestion access. Before deployment, provision maintained storage and least-privilege service credentials, isolate parsing from network access, and reconcile orphan objects from rolled-back database transactions. A workspace lock currently serializes uploads with membership changes.

## M4 implementation

Active passages have two independent 384-dimensional cosine-search vectors. Migration 0008 adds multilingual E5 with passage and query prefixes. A separate indexing thread backfills it without rewriting MiniLM data. The indexer mean-pools normalized MiniLM windows for long passages and skips previously embedded rows. Migration 0006 adds a generated English tsvector and GIN index. Embeddings can lag extraction. Keyword search continues during backfill. Changing the embedding model requires a full vector rebuild.

Hybrid ranking adds reciprocal ranks (constant 60) from up to 40 candidates per method and query. The contextual option includes the document title in the lexical ranking. Rewrite removes common English question words. Multi-query adds the original and split clauses, bounded to four distinct queries. A deterministic reranker boosts lexical overlap and cosine similarity. These are baseline heuristics for evaluation. Both database row policies and an explicit active-version join restrict candidates. Only IDs still visible after retrieval can be returned.

In quote mode, a strong MiniLM match can return a passage directly. Other local cases use Qwen to select from at most three authorized passages or abstain. Explanation mode uses E5 search and a second Qwen call on one selected passage. The server checks length, number consistency and common link patterns. These checks cannot guarantee semantic accuracy. A hosted adapter uses a compatible chat completions endpoint and falls back locally on failure. The server validates the chosen index and rechecks current access and version before returning any text or source metadata. Output streams in 80-character segments after selection. No model output is executed. All candidate IDs are retained for history redaction, including sources that were considered but never cited.

### Local retrieval smoke results

The four queries in backend/tests/smoke_retrieval.py cover annual leave, expense approval, office hours and delivery time. The expected result is the corresponding line in one synthetic file.

| Configuration | Correct first passage |
| --- | --- |
| Keyword only | 3/4 |
| Exact vector baseline | 4/4 |
| Hybrid fusion | 4/4 |
| Hybrid with title, reranking, rewrite, multi-query or file filter | 4/4 each |

The lexical baseline missed “delivery time” against “Domestic shipping takes three business days.” This small check cannot establish general quality or the benefit of each option. M7 still needs a larger labeled corpus with unanswerable and restricted examples.

## M5 research

A PostgreSQL queue stores one row per run. Each transaction claims one pending row with FOR UPDATE SKIP LOCKED. A LangGraph coordinator dispatches the next stage from the JSON checkpoint. The worker commits after that stage. Process loss rolls back only unfinished work. The final message and completion state commit together.

The planner splits the task into up to three topics. The researcher uses permission-filtered hybrid search. The analyst groups candidates by document and can ask the local selector to choose one of up to three relevant passages per document. Single matches bypass model selection. A provider outage falls back to the highest-ranked candidate. The writer quotes the evidence, lists figures and computes a numeric difference only for two closely matching statements with a single supported integer quantity. The reviewer reconstructs the report from current evidence and requests one rewrite for invalid selections, inconsistent output or missing topics.

Limits are four represented documents, four model calls of eight output tokens each, seven stages and a three-minute deadline checked between operations. The worker can only read authorized evidence and write private research results. It has no external action tools. The coordinator and consistency checks use deterministic logic. The checks establish correspondence to source passages, not the truth of source claims.

## M6 browser application

Angular uses strict template checking, ahead-of-time compilation and the Angular linker. Tailwind, Lucide icons and the Manrope font ship with the bundle. The Node service serves static files on loopback port 4200 and forwards /api/v1 requests to FastAPI. It streams the response body so chat events can be read incrementally.

Keycloak handles authorization code login with PKCE. The browser keeps tokens in memory, refreshes them before requests and remembers workspace identifiers locally. Workspace changes cancel pending fetches and clear the active conversation, passages and selections. The API still enforces membership on every call. Database request dependencies finish before sending success so immediately opening a newly created thread sees the committed row.

The browser test runs in a separate Compose project. Chromium shares the web container network namespace to exercise the exact localhost redirect. A test-only loopback proxy forwards its Keycloak traffic to the isolated realm. The test stores screenshots on the host and uses the existing model weights in Docker.

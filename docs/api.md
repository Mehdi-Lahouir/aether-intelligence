# HTTP contract draft

Base path `/api/v1`. JSON unless specified. Protected requests use a bearer token or scoped API key. IDs are UUIDs. Lists return `{items, next_cursor}` with opaque cursor pagination. In the table, W expands to `/tenants/{tenant_id}/workspaces/{workspace_id}`.

| Method and path | Request | Success |
| --- | --- | --- |
| GET /health/live, GET /health/ready | Public | 200 status or 503 if unready |
| GET /tenants | Signed-in user | 200 memberships |
| POST /tenants | name | 201 tenant, creator becomes admin |
| POST /tenants/{tenant_id}/members | user_id, role | 201 tenant membership |
| POST /tenants/{tenant_id}/workspaces | name | 201 workspace with creator as workspace admin |
| GET /tenants/{tenant_id}/workspaces | Current membership | 200 workspaces |
| PUT W/members/{user_id} | role, status | 200 membership |
| POST W/keys | scopes, expires_at | 201 id and one-time secret |
| DELETE W/keys/{id} | Issuer or admin | 204 revoked |
| POST W/documents | Multipart file, title | 202 document_id, version_id, ingestion_id |
| GET W/documents | Optional cursor | 200 accessible documents |
| POST W/documents/{id}/versions | Multipart file | 202 version_id, ingestion_id |
| POST W/documents/{id}/reprocess | version_id | 202 ingestion_id |
| PUT W/documents/{id}/access | visibility, reader_ids | 200 replaced permissions |
| DELETE W/documents/{id} | Owner or admin | 204 hidden immediately |
| GET W/ingestions/{id} | Document access | 200 status, error_code |
| POST W/search | query, filters, limit | 200 ranked passages with chunk_id, document_id, version_id, locator and text |
| GET W/chunks/{id} | Current document access | 200 passage and locator |
| POST W/threads | title | 201 thread_id |
| GET W/threads/{id}/messages | Owner | 200 history with inaccessible answers redacted |
| POST W/threads/{id}/messages | question | 200 event stream |
| POST W/threads/{id}/research | task | 202 run_id |
| GET W/research/{id} | Owner | 200 status and result_message_id when complete |
| GET W/audit, GET W/usage | Workspace admin | 200 paginated events |

## Reliability and errors

Require `Idempotency-Key` for uploads, reprocessing and research. Same actor, workspace, operation, key and payload return the original IDs after reauthorization. Changed payload returns 409. Poll asynchronous resources until ready or failed.

Stream server-sent events in order. Send zero or more `delta` events with text, then verified `citation` events with chunk_id, version_id and locator, then `done` with message_id and outcome (answered or insufficient_evidence). A terminal `error` replaces done on failure. Never treat partial output as a completed answer.

Errors use `{"code":"access_denied","message":"Access denied","request_id":"…"}`. Use 401 for invalid credentials, 403 for denied actions on visible resources, 404 for absent or invisible objects, 413 for oversized files, 415 for unsupported types, 422 for invalid fields, 429 with Retry-After for quotas and 503 for unavailable dependencies.

## M2.2 status

GET /api/v1/me returns user_id for the verified Keycloak principal. The organization endpoints above accept bearer tokens. Tenant roles are admin and member. Workspace roles are admin, editor and reader with active or inactive status. The last active workspace administrator cannot be removed. Lists currently return all visible memberships with a null cursor. Errors currently use FastAPI detail responses.

## M2.3 workspace access

W denotes /api/v1/tenants/{tenant_id}/workspaces/{workspace_id}. Use either an OAuth bearer token or the X-API-Key header on the following reads. All other protected operations require OAuth.

| Read | Key scope | Current issuer permission |
| --- | --- | --- |
| GET W | workspace:read | Active member |
| GET W/audit | audit:read | Workspace admin |
| GET W/usage | usage:read | Workspace admin |

POST W/keys accepts a nonempty scopes array and a future expires_at with timezone. The response includes id and a one-time secret. GET W/keys lists key metadata for the issuer, or all keys for an admin. DELETE W/keys/{key_id} revokes an active key for its issuer or an admin. Deactivation revokes all keys held by the affected member in this workspace.

Audit and usage lists take limit (1–100, default 50) and cursor. Pass next_cursor to continue in descending event ID order. Audit records committed membership and key changes. Tenant-level membership events stay in the database outside the workspace feed. Usage records successful requests routed through W, including reads of these feeds, with actor, optional key ID, operation and elapsed milliseconds. It excludes failed requests, tenant-only routes and model billing. Each read sees prior committed activity.

Redis applies 60-second fixed windows beginning on first use. USER_RPM defaults to 60 across all credentials for one actor. TENANT_RPM defaults to 600 across members of one tenant on tenant-scoped routes. Set these in .env and recreate the API to change them. Requests exceeding either counter receive 429 and Retry-After in seconds. Redis failure returns 503 for protected calls. Health endpoints remain independent of quotas.

## M3 implementation

All document routes currently require a user bearer token. POST W/documents and POST W/documents/{doc}/versions accept multipart with Content-Length. Uploads require a filename and a file of 1 byte to 10 MiB. The initial title must contain 1–200 characters. Use UTF-8 for TXT and CSV. Invalid extensions or mismatched signatures return 415. File size and multipart overhead limits apply separately. Oversized files return 413. Malformed contents may be accepted first and then fail in the worker.

Use a unique Idempotency-Key of 1–128 characters per logical upload, replacement or reprocess. Poll GET W/ingestions/{job} for queued, running, ready or failed. A ready job means extraction succeeded. The active_id in GET W/documents selects the published ingestion. requested_id tracks the latest request even if it failed. Follow next_cursor with cursor to page through 50 documents at a time.

GET W/documents/{doc}/versions returns numbered versions newest first. POST W/documents/{doc}/reprocess accepts a JSON version_id and reuses the saved file. Only a successful latest request replaces the active ingestion. PUT W/documents/{doc}/access replaces visibility (restricted or workspace) and reader_ids (active workspace user IDs). Restricted documents are visible to owners, admins and explicit readers. Owners with editor rights and workspace admins can edit or soft-delete. DELETE immediately hides the document and its jobs. Stored data remains for retention decisions.

## M4 implementation

All search, passage and conversation routes require OAuth. Use the same W prefix as for uploads.

- POST W/search accepts query (1–450 characters), mode (keyword, vector, hybrid or multilingual), limit (1–20), filters (document_id and/or format) and optional contextual, rewrite, multi_query and rerank booleans. Hybrid, title context, rewrite and reranking default to enabled. Multi-query defaults off. Only active versions participate. If embedding fails, hybrid returns keyword_fallback true. Vector and multilingual modes report 503 on embedding failure. Multilingual uses E5 cosine similarity on the original query, ignoring lexical options. GET W/documents exposes multilingual_count separately. Check embedded_count on the ingestion before running a vector comparison.
- GET W/chunks/{chunk_id} resolves a historical or current passage using current document access. Hidden passages return 404.
- POST W/threads accepts title. GET W/threads lists private conversations for the caller. POST W/threads/{thread_id}/messages accepts question, optional filters, provider (local or hosted), mode (quote by default or explain) and language (auto, en, fr or ar). Explanations use the local provider only. Auto uses script and common question words as language hints. Explicit language selection overrides detection. Quotes preserve the original language. GET the same URL for saved messages. A revoked source hides the entire dependent answer, including citations.
- SSE delta events contain an answer after access checks. The qwen-explain provider indicates generated text that may contain errors. A failed generation can return the original quote with provider qwen-quote. Citation events include the document, version, passage, title and location. The done event includes outcome, message_id and provider. A vector response uses a high-confidence MiniLM match without generation. An exact-match response indicates the model could not select a passage and the query terms were all found in one quote. A missing match gives insufficient_evidence. Revalidation failure returns 409 before the stream starts.

For a single selected PDF, local chat can use the document's abstract (`overview-quote`) or numbered contents (`outline`). These responses can cite multiple passages. Counts describe listed subsections and may differ from the number of real-world activities.

Each API process can reuse up to 256 local writer results for 120 seconds. Concurrent requests with the same user, tenant, workspace, ordered source IDs, prompt and model settings share generation. Each request still retrieves accessible sources and checks active versions before returning the answer. Revoking access also hides earlier dependent messages.

For optional hosted passage selection configure HOSTED_URL (full HTTPS chat completions endpoint), HOSTED_MODEL, HOSTED_TOKEN and HOSTED_TENANTS (comma-separated tenant UUIDs) in .env and recreate only the API. Explicitly selecting hosted sends the question and up to three authorized passages to that endpoint. Leave settings empty for local operation. Embeddings always run locally.

## M5 research

Use a user token for both operations. Research runs belong to the thread owner and remain private even from other workspace administrators.

- POST W/threads/{tid}/research requires Idempotency-Key and a task of 1–450 characters. Optionally select up to four accessible documents with document_ids. Omitting the list searches across the workspace. A matching replay returns the same run_id with 202. Reusing the key for different input in that thread returns 409.
- GET W/research/{run_id} returns the thread_id, status, stage, steps, result_message_id and error_code. The stage names the next action. Status moves from queued to running and then ready or failed. A ready run may report gaps when evidence is insufficient. Read the report from GET W/threads/{tid}/messages. Bracketed source numbers correspond to the one-based order of its citations.
- An access_changed failure can indicate a permission change or a new active version. Other codes include deadline, step_limit, review_failed and stage_failed. Start a new run with a fresh key after resolving a failure. Interrupted runs resume automatically while their deadline is valid.

## M6 implementation

GET W/documents also returns status, chunk_count and embedded_count for the most recently requested ingestion. An earlier active version may remain searchable while a replacement is running or after it fails. GET W/threads/{tid}/research returns the caller’s 20 most recent runs in that thread, newest first. The web client uses this list to resume status polling when a conversation is reopened.

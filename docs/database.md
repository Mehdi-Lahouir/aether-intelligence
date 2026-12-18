# Logical database schema

PostgreSQL with pgvector. UUID identifiers and UTC timestamps throughout. Each workspace table includes tenant_id and workspace_id. Use composite foreign keys including both fields on every workspace relationship. Each entity has an id unless a natural key is listed.

~~~mermaid
erDiagram
  TENANT ||--o{ WORKSPACE : contains
  USER ||--o{ MEMBERSHIP : holds
  WORKSPACE ||--o{ MEMBERSHIP : grants
  WORKSPACE ||--o{ DOCUMENT : stores
  DOCUMENT ||--o{ VERSION : tracks
  VERSION ||--o{ INGESTION : processes
  INGESTION ||--o{ CHUNK : produces
  WORKSPACE ||--o{ THREAD : contains
  THREAD ||--o{ MESSAGE : stores
  MESSAGE ||--o{ EVIDENCE : uses
  CHUNK ||--o{ EVIDENCE : supports
~~~

## Tables and constraints

| Table | Fields and rules beyond scope and identifiers |
| --- | --- |
| users | issuer, subject, display_name. Unique issuer and subject |
| tenants | name, hosted_model_allowed default false |
| tenant_members | tenant_id, user_id, role, status. Key on tenant and user |
| workspaces | tenant_id, name. Unique name within tenant |
| memberships | user_id, role, status. Unique user per workspace. Reference tenant_members |
| api_keys | issuer_user_id, digest unique, scopes, expires_at, revoked_at. Return secret once |
| documents | owner_id, title, visibility, active_ingestion_id nullable, requested_ingestion_id nullable, deleted_at |
| grants | document_id, user_id. Unique pair within workspace. Reference membership |
| versions | document_id, number, object_key unique, sha256, media_type, size_bytes, metadata. Unique number per document |
| ingestions | document_id, version_id, pipeline_revision, embedding_model, status, lease_until, attempt, error_code. Enforce version belongs to document |
| chunks | ingestion_id, ordinal, text, locator JSONB, search_vector tsvector, embedding vector. Unique ordinal per ingestion |
| threads | owner_id, title. Private to owner |
| messages | thread_id, role, body, status, created_at |
| evidence | message_id, chunk_id, cited. Unique pair. Include inherited context dependencies |
| research_runs | thread_id, status, checkpoint JSONB, result_message_id, deadline, step_count |
| outbox | event_type, aggregate_id, payload, published_at |
| idempotency | actor_id, operation, key, request_hash, resource_id. Unique actor, operation and key per workspace |
| audit_events | actor_id, action, target_id, outcome, occurred_at. Append only. Tenant events may omit workspace |
| usage_events | actor_id, request_id, model, input_tokens, output_tokens, cost nullable, latency_ms, occurred_at |

## Invariants

- Enable and force row-level security for scoped tables. Use transaction-local tenant, workspace and actor context, deny missing scope and run the API without bypass privileges. Bootstrap membership listing through a caller-scoped query. Restrict relay access to outbox and workers to assigned jobs.
- Keep deactivated memberships for history. Remove grants on deactivation and transfer ownership before removal. Lock membership changes to preserve a final admin.
- Both ingestion pointers must reference the same document. Lock the document when assigning version numbers and switching the active ingestion. Only ready, active chunks from undeleted, readable documents enter search. Historical citations require current permission.
- Jobs transition from queued to running to ready or failed. Recover expired leases by incrementing attempt. Require the current attempt for publication. Duplicate messages for completed jobs are acknowledged without rewriting data.
- Use B-tree indexes on scope plus document, membership and job status keys, a partial index for unpublished events and GIN for full-text search. Start with exact vector search. Select embedding dimension with the model before migration and evaluate HNSW against the baseline. Never mix embedding spaces.
- Locators use page and offsets for PDF, paragraph and offsets for text or DOCX, and row range plus optional sheet for tables. Preserve source text separately from contextual retrieval prefixes.

## M2.2 implementation

The local deployment trusts a single Keycloak realm. Its UUID subject is the users primary key. Adding another issuer requires a separate identity mapping. Every request sets app.actor inside a transaction. Row policies derive visible tenants and workspaces from current membership and composite keys. Creator triggers grant the first administrator role atomically. Fixed-path role lookups run as the migration owner to avoid recursive membership queries. Keep this privileged role out of the API.

The current schema supports adding tenant members and deactivating workspace memberships. Tenant offboarding and document ownership transfer remain future work.

## M2.3 implementation

Each key contains 32 random bytes encoded for HTTP. PostgreSQL stores its SHA-256 digest and binds its issuer to the workspace through a composite membership foreign key. A fixed-path function resolves only unexpired, unrevoked keys with active issuers. The API checks scope and current role separately.

Membership and key triggers write audit rows in the same transaction. The runtime role cannot write audit events or update or delete usage history. Forced row policies limit event reads to administrators of the relevant scope. Workspace requests append usage rows after successful handlers. Model accounting fields are deferred until inference is available.

## M3 implementation

See migrations 0004 and 0005 for the actual columns. The bounded readers UUID array replaces a separate grant table for this iteration. Membership deactivation clears explicit grants. Row policies extend document visibility to versions, jobs and chunks. The API can hide documents through a checked function. The worker can update active_id, but only the latest requested ingestion publishes. Chunks contain body and locator JSONB. Vector and full-text columns are deferred to M4.

## M4 implementation

Migration 0006 stores embeddings and English full-text data on chunks. The indexer uses the ingestion worker login and locks one pending chunk at a time. Private threads reference workspace memberships. Messages store evidence and citation UUID arrays, with citations constrained to a subset of evidence. On every history read the service resolves the entire evidence set through the current chunk row policies. Revoked sources result in a redacted message. Search uses only active ingestions, while authorized historical citations remain resolvable.

## M5 implementation

Migration 0007 adds research_runs with a composite reference to the thread and the result message. A scoped uniqueness constraint protects request replays. The next_research function returns only a pending run identifier and its principal under a row lock. After the claim the application role sets the transaction-local actor. All content reads use the same row policies as interactive search. The worker rechecks active versions, membership and evidence at every stage. History checks all supporting passages on subsequent reads.

## M9 multilingual search

Migration 0008 adds chunks.multilingual vector(384) and a partial index for rows awaiting E5 embeddings. The existing embedding column retains MiniLM vectors. Each search compares vectors from the same model. Separate indexing loops claim active chunks with SKIP LOCKED. The document list reports both embedded_count and multilingual_count. Rolling back 0008 removes only the E5 vectors and their index. Stop the new indexer and restore the preceding application revision before downgrading.

Migration 0009 adds `chunks.e5_embedding vector(384)` and the partial index `e5_pending`. The current E5 encoder uses its matching XLM-R tokenizer. Its vectors are incompatible with the earlier vectors in `chunks.multilingual`, which remain available for rollback. The indexer fills the new column for active passages automatically. Multilingual search and `multilingual_count` use only that column. To roll back, stop the new indexer, restore the previous application and encoder, then downgrade to 0008. This drops the new column and its index.

Generated explanations use the existing private messages table. The provider value qwen-explain distinguishes generated answers from direct quotes. The candidate and citation IDs follow the same access checks on generation and redaction on history reads.

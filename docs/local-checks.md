# Local API and browser checks

Follow the [setup guide](../SETUP.md) and start the Compose stack before running these examples from the repository root. Use test accounts and synthetic data. The live checks create persistent records.

## Local development

Open [Aether](http://localhost:4200) using `localhost` so Keycloak can match the redirect. In the profile menu you can copy your user ID. Administrators can add members by ID under **Members**. To change versions or sharing, open the document in **Documents**. Replacing sharing settings resets earlier reader grants.

On older installations, check the `aether-web` client in the `aether` realm. Preserve the Swagger settings and add `http://localhost:4200/` as an exact redirect URI and `http://localhost:4200` as a web origin if missing.

Compose runs Alembic before the API starts. The Angular server proxies `/api/v1` to the backend. Check [liveness](http://localhost:8000/api/v1/health/live) and [readiness](http://localhost:8000/api/v1/health/ready) after restarting. For changes to Python source or the web app, run the corresponding command below.

```sh
docker compose restart api
docker compose up -d --build --no-deps web
```

## Swagger sign-in

1. Open [Swagger UI](http://localhost:8000/docs) using localhost. Select **Authorize**, keep the public client ID aether-web, leave the secret blank and include openid and email.
2. Select **Register** in Keycloak. Use a fictional email address and a unique test password. Open [Mailpit](http://localhost:8025) in the same browser and follow the verification link.
3. Call GET /api/v1/me to obtain your user ID. Create a tenant, then a workspace using the returned tenant ID.
4. To add another user, have them sign in and call /me first. Add their ID to the tenant, then grant a workspace role. Tenant membership alone grants no workspace access.

Keycloak runs in development mode with a persistent local database. Realm JSON is imported on first startup only. Mailpit captures test mail locally. Anyone with local inbox access can read verification links. Use synthetic data only. Production requires HTTPS, a protected email provider and deployment-specific issuer and callback settings.

After startup, run the optional live smoke test with `docker compose run --rm --no-deps tests python tests/smoke_keycloak.py`. Each run leaves one random local test account and verification message.

## Workspace keys

Use a signed-in workspace member to create a key in [Swagger UI](http://localhost:8000/docs). Choose workspace:read and a future UTC expiration. Copy the secret immediately. Sign out of OAuth in Swagger, authorize using X-API-Key and try GET on that workspace. Sign back in with OAuth alone to revoke the key. See [API contracts](api.md) for scopes and quota settings.

## Document ingestion

Log in through Swagger and create a workspace. As an editor or admin, open POST documents. Enter a unique Idempotency-Key, a title and a TXT, CSV, PDF, DOCX or XLSX file up to 10 MiB. Copy the ingestion_id into GET ingestions and check for ready and a positive chunk_count. Documents start restricted. See [the document endpoints](api.md) for grants, versions and reprocessing.

The relay publishes committed jobs to RabbitMQ. A worker reads private MinIO objects, extracts text and stores passages with source locations in PostgreSQL. The indexer embeds active passages in the background. For full coverage, wait for both embedded_count and multilingual_count to equal chunk_count on the document.

~~~powershell
docker compose logs --tail 30 relay worker
docker compose exec broker rabbitmqctl list_queues name messages
docker compose run --rm --no-deps tests python tests/smoke_ingestion.py
~~~

The optional smoke test needs the running stack. It creates a local test account, tenant, workspace, five documents and one deliberately invalid replacement. The failed job remains in aether.ingest.dead. Run with synthetic data. The pinned Bitnami Legacy MinIO image and shared storage credentials are for local development only.

## Search and chat

Compose fetches pinned MiniLM, SmolLM2 and Qwen2.5 1.5B Instruct GGUF files plus multilingual E5 small in ONNX format and its matching tokenizer into a Docker volume on first startup (about 1.4 GB total). A checksum mismatch prevents model startup. The three llama.cpp servers and the E5 encoder run internally. No hosted model credentials are needed. Start the entire stack with `docker compose up --build -d`.

When upgrading, allow the indexer to rebuild multilingual vectors for existing documents. You can ask questions once each document's `multilingual_count` reaches `chunk_count`. No new upload is needed. See [chat quality and timing measurements](evaluation/performance/README.md).

1. Upload a TXT file containing “Travel expenses above 300 euros require manager approval.”
2. In [Swagger](http://localhost:8000/docs), call POST search in the same workspace with `{"query":"travel expenses","mode":"hybrid"}`.
3. POST threads with `{"title":"Expenses"}`. Use the returned thread_id in POST messages with `{"question":"What are travel expenses?"}`.
4. Inspect the citation and call GET chunks with the returned chunk_id. GET messages returns your private history.

In Chat, **Source quote** returns a verbatim passage. For multilingual questions, select **Explain · Auto** or choose English, French or Arabic. This uses multilingual search and a local model to write a short answer grounded in one source. Check the original passage for mistakes. The **Multilingual** search option also works independently. See the [M9 evaluation](evaluation/m9/README.md). The answer streams after the permission and citation checks. Each question is retrieved independently. For a live check, run `docker compose run --rm --no-deps tests python -m tests.smoke_retrieval`. This creates synthetic records and uses test-only user IDs inside the test process.

## Research

1. Upload two TXT documents with the sentences “Annual leave is 20 days.” and “Annual leave is 25 days.” Wait for both to be indexed.
2. Create a private thread. In [Swagger](http://localhost:8000/docs), choose POST research and supply a unique Idempotency-Key. Use the example below, replacing both document IDs.
3. Poll GET research with the returned run_id. When status is ready, open GET messages and find the result_message_id. The report includes numbered excerpts linked to their source passages.

~~~json
{"task":"Compare annual leave","document_ids":["first-document-uuid","second-document-uuid"]}
~~~

The research container runs LangGraph with PostgreSQL checkpoints. Reports use quoted passages and conservative comparisons. To run a live check, use `docker compose run --rm --no-deps tests python -m tests.smoke_research`. It creates a synthetic workspace with two documents and checks access revocation.

## Browser checks

The isolated test stack reuses the built images and verified model weights. It has separate databases, object storage, Keycloak and Mailpit. Build the main stack first with the default Compose project name. The test account uses a random password and the test does not send external email.

~~~powershell
$check = @('-p','aether-ui-check','-f','compose.yaml','-f','compose.browser.yaml')
docker compose @check build web browser-tests
docker compose @check up -d --no-build browser worker relay indexer research writer
docker compose @check run --rm --no-deps -T browser-tests
docker compose @check down
~~~

Wait for Keycloak to finish starting before the browser run on a fresh instance. Screenshots are saved under frontend and excluded from Git. The tests cover account creation, email confirmation, sign-in, workspace switching, ingestion, cited chat, search, report history, mobile navigation and logout.

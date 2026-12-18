# Aether Intelligence

Aether lets a team ask questions about private documents in English, French or Arabic. Each answer comes with a clickable citation so readers can check the original passage. You can also search the documents directly or compare up to four of them in a research report.

**[Set up with Docker](SETUP.md)** · [How it works](#how-it-works) · [Evaluation results](#evaluation-results) · [API guide](docs/api.md)

## A question in French, a source in English

Suppose a travel guide contains this line in English.

> The last harbour ferry departs at 21:30.

In **Chat**, choose **Explain · Auto** and ask *À quelle heure part le dernier ferry ?*

> Le dernier ferry part à 21h30.

Click the citation to open the English line. This example comes from the [multilingual test run](docs/evaluation/performance/after.json). If you ask for the captain's name, the guide has no answer. Aether should tell you it couldn't find enough evidence.

## What you can do

| Task | Where to start |
| --- | --- |
| Organize a collection | Create a workspace, invite members by user ID and decide who can read each document. New uploads start restricted. |
| Find a passage | **Search** supports keywords, semantic similarity, a hybrid of both and multilingual matching. |
| Check the exact wording | Select **Source quote** in **Chat** to see a passage in its original language. |
| Understand a document | Use **Explain** for a short answer in your chosen language. For a selected PDF, Aether can also use its abstract or numbered table of contents. |
| Compare sources | In **Research**, select up to four documents and ask a question such as *How do the annual leave policies differ?* Follow the numbered references back to each document. |
| Return to prior work | **History** holds private chats and reports. If you lose access to a source, Aether hides earlier answers that relied on it. |

## Run locally

Docker Compose runs the web app, API, workers, databases and AI models. The default configuration uses local inference. You don't need a paid API key or a host installation of Python or Node.js.

1. Clone the repository and [create your local service passwords](SETUP.md#3-create-local-passwords). The setup guide covers Windows, macOS and Linux.
2. Run these commands from the repository root. The first build needs internet access and stores about 1.4 GB of model files in a Docker volume.

   ```sh
   docker compose up --build -d
   docker compose ps -a
   ```

3. Open [Aether](http://localhost:4200), choose **Create account** and verify your test email in [Mailpit](http://localhost:8025) in the same browser.
4. Create an organization and workspace. Save the ferry sentence above as `Transport.txt`, upload it and wait for **Ready**. Open **New chat** and try the French question.

Aether accepts **PDF, DOCX, TXT, CSV and XLSX** files up to **10 MiB** each. For an existing installation, the indexer rebuilds multilingual vectors automatically. Wait for `multilingual_count` to match `chunk_count` before testing cross-language questions. You can keep your existing uploads.

Run `docker compose stop` to pause the stack and `docker compose start` to resume it. Keep your `.env` file with your local volumes and out of Git.

## How it works

Aether uses **retrieval-augmented generation (RAG)**. For each question, it looks up relevant passages the signed-in user can read. A local model uses those passages to write a short answer. The application links the answer to stored source locations.

```mermaid
flowchart LR
    UI[Angular] -->|Sign in| KC[Keycloak]
    UI --> API[FastAPI]
    API -->|Store files| Files[(MinIO)]
    API -->|Record uploads and search| DB[(PostgreSQL + pgvector)]
    DB --> Relay[Outbox relay] --> Queue[RabbitMQ]
    Queue --> Worker[Extraction worker]
    Worker -->|Read files| Files
    Worker -->|Save passages| DB
    DB --> Indexer[Background indexer]
    Indexer -->|Save embeddings| DB
    API -->|Select evidence and explain| AI[Local models]
    API -->|Rate limits| Redis[(Redis)]
```

- **Upload and indexing.** A worker extracts text and records the page, line or sheet each passage came from. The indexer turns passages into searchable vectors using MiniLM and multilingual E5. The E5 service runs ONNX Runtime with the model's matching XLM-R tokenizer.
- **Questions and citations.** PostgreSQL filters passages by workspace, access rights and active document version. In Explain mode, Qwen2.5 selects evidence and writes an answer. The API checks access again before returning the answer and citations.
- **Repeated questions.** Each API process can reuse local model results for up to two minutes when the user, workspace, source passages, prompt and model settings match. Every request still checks permissions.
- **Research.** A separate LangGraph worker compares quoted passages and saves progress in PostgreSQL. You can leave the page and reopen the report from History.

## Evaluation results

A local test used three synthetic manuals and one restricted archive. Nine questions had answers, two asked about missing details and one asked about a private fact.

| Measure | Previous version | Current version |
| --- | ---: | ---: |
| Answer with the expected number and citation | 2/9 | 9/9 |
| Correctly declined missing or private questions | 3/3 | 3/3 |
| Median time for a first question | 2.31 s | 2.73 s |
| Median time for a repeated question | 1.79 s | 59 ms |

The first response took longer at the median as the model answered more questions. The repeat measurement covers three questions within the cache window. These results come from a small development set and don't establish performance under heavy traffic. Generated answers can still mix languages or misinterpret a passage, so check the citation.

[See the questions, results and reproduction commands](docs/evaluation/performance/README.md), including a 120-passage document and an access revocation test.

## Development and documentation

Run the backend tests with `docker compose run --rm --build tests`. Once the stack is running, open [Swagger UI](http://localhost:8000/docs) or check [API readiness](http://localhost:8000/api/v1/health/ready).

| Guide | Contents |
| --- | --- |
| [Setup and troubleshooting](SETUP.md) | First launch, credentials, ports and common errors |
| [Local API and browser checks](docs/local-checks.md) | Swagger sign-in, workspace keys, upload, chat, research and browser tests |
| [API contracts](docs/api.md) · [Database](docs/database.md) | Endpoints, access rules, schema and migrations |
| [Product plan](docs/product.md) · [Architecture decisions](docs/architecture.md) | Project goals and design rationale |
| [Retrieval evaluation](docs/evaluation/README.md) · [Multilingual evaluation](docs/evaluation/m9/README.md) | Earlier benchmarks and isolation checks |
| [Operations](docs/deployment.md) | Optional local Kubernetes staging, monitoring, backups and recovery |

The default stack is for local development. Keycloak runs in development mode and anyone with access to Mailpit can read verification links. Use test accounts and sample documents. Review authentication, storage credentials, HTTPS and email delivery before exposing a deployment to others.

## Rights and reuse

Anyone may use, modify and distribute Aether, including commercially, under the [MIT License](LICENSE). Keep the copyright and permission notices with copies or substantial portions. Third-party models, libraries, fonts and container images retain their own licenses.

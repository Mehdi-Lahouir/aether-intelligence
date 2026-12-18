# Product requirements

An employee can ask which expenses require approval, see the supporting policy passage and open the exact version used. If the accessible documents do not answer the question, Aether says so. A researcher can compare policies across documents and save a reviewed report.

## Scope

A tenant represents one organization. Workspaces group documents and conversations within it. Users may belong to multiple organizations. Access never carries across workspaces.

| Role | Capabilities |
| --- | --- |
| Reader | Search permitted documents, ask questions, run research and revisit own history |
| Editor | Reader rights plus upload documents and maintain versions of documents they own |
| Workspace admin | Manage membership, document permissions and lifecycle, view workspace audit and usage |
| Tenant admin | Create workspaces and manage tenant membership. Content access requires workspace membership |

Documents default to restricted. Owners and workspace admins can read them. Owners or admins may grant access to specific members or the whole workspace. API keys inherit the issuer's current rights within one workspace and can only narrow them.

## First working scenario

1. An admin creates a workspace and adds an editor and a reader.
2. The editor uploads a TXT policy and grants the reader access. Processing continues after the browser closes.
3. The reader asks a question and follows a citation to the exact passage.
4. A different tenant sees no matching result. Revoking the grant also blocks access through history and citations.
5. The editor uploads a replacement. Search switches versions only after successful processing.

## Delivery backlog

Each row defines a milestone and its acceptance test. Start with the scenario above, then extend coverage.

| ID | Deliverable | Acceptance |
| --- | --- | --- |
| M2.1 | Compose foundation | From a clean checkout, containerized migrations and tests pass. Liveness stays healthy when PostgreSQL fails and readiness reports unavailable |
| M2.2 | Keycloak registration, login and membership | A verified user can create a tenant and workspace. Expired tokens fail. Cross-tenant reads and writes fail in integration tests |
| M2.3 | API keys, quotas and audit | Revoked keys fail immediately on subsequent requests. Exceeding quota returns 429. Membership changes record actor and target |
| M3.1 | Upload and versioning | TXT first, then PDF, DOCX, CSV and XLSX. Invalid types fail. Replaying a request creates one version |
| M3.2 | Ingestion workers | Duplicate delivery produces one searchable index. Worker interruption recovers. Exhausted retries reach a dead-letter queue. Failed replacement preserves prior search results |
| M4.1 | Search and chat | Stream answers with verified passage links. Test empty evidence, access revocation and model timeout with hosted and local adapters |
| M4.2 | Retrieval experiments | Compare vector baseline with keyword fusion, metadata filters, reranking, contextual retrieval, rewriting and multiple queries on the same corpus |
| M5.1 | Research | Resume an interrupted multi-document comparison from a checkpoint. Return a reviewed report with citations or explicit gaps |
| M6.1 | Angular UI | Browser tests cover login, workspace switching, upload status, chat, source inspection and research history |
| M7.1 | Evaluation and security | Publish benchmark and load results. Test malicious documents, denied access, stale links, duplicate jobs and dependency outages |
| M8.1 | Deployment | Reproduce staging from Terraform and CI, verify traces and alerts, restore a backup and document rollback |

## Release evidence

Maintain at least 100 questions with expected answers, relevant passage IDs and caller permissions. Include unanswerable and restricted cases. Record corpus, model, prompt and retrieval configuration per run. Report precision and recall at 5, context relevance, supported claim fraction, answer correctness, citation accuracy, p50/p95 latency, token usage and cost per request. Report unavailable cost separately.

Release requires zero unauthorized passages in the isolation suite and all returned citation IDs resolving to authorized evidence at generation time. Establish quality and latency targets from the baseline before selecting advanced retrieval features. Record concurrency, document sizes, hardware and error rates with load results.

Scanned PDF OCR, external write actions and custom model training are outside the initial release.

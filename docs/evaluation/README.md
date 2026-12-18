# M7 evaluation, 18 December 2026 UTC

**91 of 110 answers correct (82.7%).** No unauthorized passages surfaced. All 79 citations resolved under the requesting identity and matched the quoted text, document, version and locator. Four quotes answered a different question.

## Evidence and answer quality

The [synthetic corpus](../../backend/evaluation/corpus.psv) contains 80 workspace facts, 10 owner-only facts, 10 reader questions about those private facts and 10 unknowns. Each nonempty answer becomes one line in a group TXT file. The stable passage ID combines group and one-based line number. The runner maps each ID to the indexed chunk UUID and checks the text before scoring. Blank answers require abstention.

| Search over 90 answerable cases | Precision@5 | Recall@5 | Relevant first | MRR@5 |
|---|---:|---:|---:|---:|
| Keyword | 19.78% | 98.89% | 97.78% | 0.9815 |
| Vector | 20.00% | 100% | 100% | 1.0000 |
| Default hybrid | 20.00% | 100% | 97.78% | 0.9889 |

Each question has one gold passage, so precision over five slots peaks at 20%. Context relevance uses first-place accuracy and mean reciprocal rank with misses scored zero. Vector ranked best here. This small, single-fact corpus gives little evidence about performance on longer documents.

Default chat returned 75 exact answers and abstained on 15 answerable questions. It abstained on all 10 denied questions and 6 of 10 unknowns. The four false positives concerned Dublin WiFi, pets in hotels, cafeteria ownership and Mandarin classes. The supported quote fraction was 79/79 (one verbatim claim per answer). Citation accuracy against the question's gold passage was 75/79 (94.9%). The main opportunity is deciding when to answer. Hybrid retrieval found all 90 gold passages within five results.

Chat p50 was 141.41 ms and p95 was 236.83 ms, from authenticated message submission through the complete stream, excluding thread creation and subsequent citation verification. Across 110 requests the providers reported 659 embedding, 8,192 prompt and 186 completion tokens, averaging 82.15 tokens per request. Local cost per request is unavailable. The test did not meter power or compute cost.

## Warm search load

| Concurrent requests | Requests | Requests/s | p50 ms | p95 ms | Errors or fallback |
|---:|---:|---:|---:|---:|---:|
| 1 | 48 | 34.56 | 26.98 | 40.51 | 0% |
| 4 | 48 | 58.25 | 62.38 | 118.08 | 0% |
| 8 | 48 | 50.16 | 150.45 | 197.25 | 0% |

Each batch replayed the same first 48 questions over loopback HTTP with one workspace reader and a single Uvicorn process. Percentiles use nearest rank. Docker exposed 12 logical CPUs on an Intel Core i7-9750H and 8,049,760 KiB RAM. Nine TXT documents ranged from 389 to 524 bytes. This short run excludes public networking, login, ingestion and sustained traffic.

For future retrieval changes on comparable hardware, target at least 99% recall@5, 97% first-place relevance, 83% overall correctness and 9/10 abstentions on unknowns. Target p95 below 300 ms for chat and 150 ms for search at four concurrent requests. The current run misses both answer-quality targets. Keep the release gates at zero unauthorized passages and 100% authorized citation resolution.

## Isolation and resilience

The runner uses fresh synthetic identities and a process-local signing key. It checks every returned search ID against the caller's allowed set, checks private links directly and tests an outsider. It repeats an upload, replaces a version, revokes a grant, checks history redaction and deletes a document. The original malicious note was quoted verbatim. Chat now abstains on that fixture. Chat and research skip explicit model directives while authorized search keeps the original text. This English pattern filter can miss paraphrases or reject legitimate text. Permissions and citation validation remain independent.

The backend suite additionally covers macro archives, malformed text, duplicate deliveries, lease expiry, retries and simulated storage, quota, embedding and selector outages.

## Reproduce in Docker

From the repository root with the local stack and tests image ready, run in PowerShell. The runner raises quotas only for its private API process and uses Redis database 14. It leaves a synthetic tenant, documents and messages in the local development services. Each successful run replaces the two evidence files. Update the narrative after rerunning. Timings and tied ranks can vary.

~~~powershell
docker compose run --rm --no-deps -T tests
docker compose run --rm --no-deps -T -e USER_RPM=20000 -e TENANT_RPM=30000 -e REDIS_URL=redis://cache:6379/14 -v "${PWD}/docs/evaluation:/results" tests python -u -m evaluation.run
docker compose run --rm --no-deps -T -v "${PWD}/docs/evaluation:/results:ro" tests python -m evaluation.summary
~~~

[Run configuration and load samples](run.json) include model pins, prompt, source hashes and document sizes. [Per-question records](cases.jsonl) include permissions, expected answers, rankings, actual answers, citations, latency and usage. Run the final command alone to summarize the published samples.

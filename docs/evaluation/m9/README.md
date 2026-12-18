# M9 local chat evaluation

18 December 2026 on the same Docker host as the [M7 baseline](../README.md).

## English quotes

The same 110 cases improved from 91 to 109 correct (99.1%). This is a calibration result. I inspected similarity scores on these questions when choosing thresholds. It does not measure accuracy on unseen customer data.

| Measure | M7 | M9 |
|---|---:|---:|
| Exact answers on 90 answerable questions | 75 | 89 |
| Abstentions on 10 unknowns | 6 | 10 |
| Abstentions on 10 denied requests | 10 | 10 |
| Correct citations | 75/79 | 89/89 |
| Resolved, authorized citations | 79/79 | 89/89 |
| Unauthorized passages | 0 | 0 |
| Chat p50 / p95 in ms | 141 / 237 | 33 / 558 |
| Four concurrent searches p95 in ms | 118 | 100 |

Hybrid retrieval still reached 100% recall@5. The chat path sorts the five hits by MiniLM cosine similarity and retains up to three safe candidates scoring at least 0.50 or containing every significant query term. A score of 0.65 with a lead of at least 0.08 over other retained hits permits a direct quote. Qwen checks less decisive matches. The bicycle parking paraphrase fell below the threshold. Strong topical similarity can still produce irrelevant quotes.

The slower p95 misses the M7 target of 300 ms. The run used 659 embedding tokens, 617 prompt tokens and 14 completion tokens. Local compute cost was unmetered. See [measurements](run.json) and [per-question results](cases.jsonl).

## Explanations

The [separate 15-case check](multilingual.json) asked about an English library rule, a French depot and an Arabic course in each of the three languages. All nine generated answers cited the expected passage and retained the correct number. All six missing-detail and private-account questions received abstentions. Revoking the cited document hid the saved answer. Median request time was 2.47 seconds and p95 was 4.56 seconds, including abstentions.

The automated checks cover source identity, digits and abstention. They do not grade grammar or general factual correctness. The sample is small and single-fact. Explanations are generated from one passage and may contain errors. The three language choices apply to answers, not the application interface.

## Reproduce

Run from the root after the stack is ready. These commands create synthetic tenants and overwrite the samples in this directory.

~~~powershell
docker compose run --rm --no-deps -T -e USER_RPM=20000 -e TENANT_RPM=30000 -e REDIS_URL=redis://cache:6379/14 -v "${PWD}/docs/evaluation/m9:/results" tests python -u -m evaluation.run
docker compose run --rm --no-deps -T -e USER_RPM=20000 -e TENANT_RPM=30000 -e REDIS_URL=redis://cache:6379/14 -v "${PWD}/docs/evaluation/m9:/results" tests python -u -m evaluation.multilingual
docker compose run --rm --no-deps -T -v "${PWD}/docs/evaluation/m9:/results:ro" tests python -m evaluation.summary
~~~

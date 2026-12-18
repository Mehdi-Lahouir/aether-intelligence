# Multilingual chat quality and latency

The previous E5 tokenizer mapped distinct words to the same unknown token. The new encoder pairs the ONNX model with its XLM-R tokenizer. Chat also considers close matches within a fixed prompt budget, retries split sentences when the selector rejects a passage, and reuses recent local model results after authorization.

## Local results

The test uses synthetic transport, gardening and studio manuals in English, French and Arabic, plus a restricted archive. A correct positive answer needs the expected cited line and matching numbers. Three other questions require the standard insufficient-evidence response with no citation. Two facts are missing and one is private.

| Measure | [Before](before.json) | [After](after.json) |
|---|---:|---:|
| Correct line ranked first | 1/9 | 8/9 |
| Correct figure and citation | 2/9 | 9/9 |
| Correct refusals | 3/3 | 3/3 |
| Median time for 12 first requests | 2.31 s | 2.73 s |
| Mean time for 12 first requests | 2.94 s | 2.81 s |
| Median time for three repeats | 1.79 s | 59 ms |

The first-request median rose as the model generated more answers. Times cover the chat message HTTP request, including retrieval and storage. Thread creation, a separate ranking check, upload and indexing are excluded. The repeats used the same reader and process with new threads. This small, sequential development set guided tuning. It cannot establish throughput under load or translation fluency. Some correct figures still had units in another language.

The [longer test](long.json) found the correct figures and cited lines 6, 63 and 114 of a 120-passage travel guide. First requests took 4.3–8.6 seconds. A repeat took 78 ms. Revoking access hid the saved answer and blocked the next request. The [M9 regression run](multilingual.json) also checked nine facts and six refusals during development.

## Reproduce in PowerShell

Start the local Compose stack first. The live checks create synthetic workspaces and documents in the configured database. The scoring command only reads saved results. Fresh results go to a separate directory.

```powershell
docker compose build tests
docker compose run --rm --no-deps -T -v "${PWD}/docs/evaluation/performance:/results:ro" tests python -m evaluation.performance --score
$out = New-Item -ItemType Directory -Force -Path "$env:TEMP/aether-evaluation"
$opts = @('compose','run','--rm','--no-deps','-T','-e','USER_RPM=20000','-e','TENANT_RPM=30000','-e','REDIS_URL=redis://cache:6379/14','-v',"$($out.FullName):/results",'tests','python','-u','-m')
docker @opts evaluation.performance current
docker @opts evaluation.long_document
docker @opts evaluation.multilingual
```

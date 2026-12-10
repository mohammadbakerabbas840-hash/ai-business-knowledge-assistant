# Live RAG quality assessment

1 December 2026 · Synthetic Atlas workspace

GPT-4.1 mini returned 9 of 10 correct outcomes. Gemini 3.1 Flash-Lite returned 4 of 10, with five API errors and one unexpected abstention. Both providers received all expected passages for the nine answerable cases. The largest measured difference was getting a usable answer back from generation. All nine access, version, comparison, and deletion controls passed.

## Method and budget

The disposable Laravel database, private upload directory, and FastAPI index contained four synthetic Markdown documents. The index included an English operating policy, its replacement version, an Arabic leave policy, and a restricted safety handbook with a conflicting deadline. Both model runs used the same OpenAI `text-embedding-3-small` index, document grants, vector ranking and eight-passage context limit. The workspace owner pinned the requested model for each run. Both test accounts had the same grants and separate conversations. The tests ran through Laravel and FastAPI on loopback. Next.js was checked separately by its production build.

Before the run, the evaluator imposed a combined cap of 30 embedding requests and 24 generation requests, with a 1,200-token completion limit and per-request input byte limits. The estimated planning ceiling was USD 0.15. The baseline used 24 embedding and 20 generation calls. The targeted retest used 6 embedding and 2 generation calls, for 52 total upstream attempts. The retest rebuilt the same synthetic corpus and used one shared index for its matched pair.

Costs use provider-reported tokens and standard uncached list rates per million tokens. The estimates exclude discounts, taxes, and requests whose usage was unavailable. The three Gemini upstream 503s supplied no usage. Gemini output totals include thinking tokens when reported. [OpenAI GPT-4.1 mini rates](https://developers.openai.com/api/docs/models/gpt-4.1-mini) · [OpenAI embedding rates](https://developers.openai.com/api/docs/models/text-embedding-3-small) · [Gemini Flash-Lite rates](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite#pricing)

Every case had a prewritten expected outcome and document/passage mapping. Retrieval scores use passages actually placed in the generation prompt, including prompts whose provider returned an error. Citation scores use returned source IDs and passages. Answer correctness and claim faithfulness were reviewed against the fixture passages and returned citations. Faithfulness counts submitted claim entries, with all statements in each entry checked together. End-to-end latency is measured at Laravel's chat API and includes failures. With 10 observations per model, nearest-rank p95 is the observed maximum.

## Baseline measurements

| Metric | GPT-4.1 mini | Gemini 3.1 Flash-Lite |
| --- | ---: | ---: |
| Correct outcomes | 9/10 | 4/10 |
| Public API HTTP 200 | 10/10 | 5/10 |
| Mean context recall, 9 answerable cases | 100% | 100% |
| Mean context precision, 9 answerable cases | 33.70% | 33.70% |
| Relevant citations returned | 11/11 | 5/5 |
| Mean citation completeness, 9 answerable cases | 88.89% | 44.44% |
| Faithful claim entries among returned answers | 12/12 | 5/5 |
| Unsupported claim rate among returned entries | 0/12 | 0/5 |
| Correct abstention | 1/1 | 0/1 |
| Unexpected abstention | 1 | 1 |
| End-to-end latency p50 / p95, all attempts | 2.567 s / 3.830 s | 2.086 s / 6.937 s |
| p50 among HTTP 200 responses | 2.567 s | 1.902 s |
| Generation input / output tokens | 4,139 / 884 | 2,775 / 907 |
| Estimated metered generation cost | $0.00307000 | $0.00205425 |

Baseline shared embedding usage was 567 input tokens, estimated at $0.00001134. The metered baseline total was **$0.00513559**. The retest added **$0.00071873**, bringing the total measured estimate to **$0.00585432**.

## Case review

| Case | Expected | GPT-4.1 mini | Gemini 3.1 Flash-Lite |
| --- | --- | --- | --- |
| English, single document | Travel Operations approves exceptions | Correct and cited | Upstream 503 |
| Conversational follow-up | 18-hour response deadline from the prior topic | Correct, with saved conversation | Correct fact. The failed first turn left no saved conversation, so this run could not verify Gemini's follow-up memory. |
| Arabic question and evidence | Four days of emergency leave in Arabic | Correct and cited | Correct and cited |
| English question over Arabic evidence | Four days of emergency leave in English | Correct and cited | Upstream 503 |
| Multi-document question | Travel Operations and four days, with both policies cited | Correct with both sources | Upstream 200, app 503 |
| Multiple passages in one document | Two days of office attendance per week and an 18-hour deadline | Correct with both passages | Correct with both passages |
| Conflicting handbooks | 24 and 36 hours with the conflict stated and each source cited | Correct, cites both | Upstream 200, app 503 |
| Insufficient evidence | Abstain on the missing VAT number | Correct abstention | Upstream 503 |
| Version awareness | Current cap of €38 replaces archived €26 | Correct, cites current | Correct, cites current |
| Derived number | Eight train rides plus 11 bus rides gives 19 rides | Unexpected abstention | Unexpected abstention |

“Upstream 200, app 503” means the provider returned usage and the application failed to deliver an answer. The baseline trace recorded authorized prompt context, status, and tokens. It did not preserve the rejected generation body, so the exact response-processing failure was not determined.

The nine workflow controls checked a restricted document before its grant, a denied non-member, a cross-tenant document ID, grant-based access, chat denial for an archived version, deterministic archived-versus-current comparison, revoked member access, chat denial after deletion, and index chunk removal with a deletion tombstone. All passed on SQLite.

## Evidence-based changes

Gemini now receives a native response schema defining the claims array, claim text, evidence arrays, integer citation IDs and quotes. The application continues to independently check authorization, source IDs, source quotes and numerals. OpenAI generation and the embedding configuration remain unchanged. [Gemini structured output documentation](https://aistudio.google.com/docs/structured-output)

After the schema change, the previously failing multi-document query returned HTTP 200 from both providers. Both answers cited the English approvals passage and the Arabic leave passage and gave both expected facts. End-to-end latency was 2.539 s for GPT-4.1 mini and 2.479 s for Gemini. The targeted rerun demonstrates a working schema-backed path on this case. A wider matched retest is needed to estimate its effect on processing failures. The schema does not address upstream availability.

An offline truncation of the recorded baseline contexts retained 100% recall at five passages, with mean precision of 35.56%. Four passages lowered recall to 88.89%. This sample provides little evidence for a global change to context depth, so the eight-passage default remains in use. The arithmetic guard also remains in place. It verifies cited numerals, while reliable derived arithmetic needs a separate deterministic calculation with traceable operands.

## Interpretation and next steps

This is a one-run, 10-question-per-model smoke-quality comparison over short synthetic policies, with sequential provider order and one reviewer. Model aliases may evolve. The results do not estimate production hallucination rates or prove availability, broad multilingual quality, long-document coverage, or PostgreSQL concurrency. The measured faithfulness is conditional on a claim reaching the client. Failures and abstentions had no emitted claims and remain visible in correctness and completeness.

1. Repeat the matched Gemini suite across several time windows with a fixed conversation primer. Record upstream availability separately from response-validation failures, using sanitized stage codes.
2. Evaluate deterministic derived arithmetic with source-grounded operands and intentional wrong-unit and conflicting-input cases.
3. Use a larger judged corpus of long documents to compare context budgets and retrieval strategies. Preserve coverage of all required passages before optimizing prompt cost.

## Reproduction and evidence

Post-change verification passed 70 Python tests with three platform-dependent skips, 38 Laravel tests with 328 assertions, the Next.js production build, and all 200 local regression cases across the development and held-out splits. The evaluator's synthetic-input guard was exercised offline. Both new Python scripts compiled.

Changed production files are `ai-service/evidence.py` and `ai-service/provider_api.py`. Verification and reporting changes are in `ai-service/test_provider_config.py`, `scripts/evaluate_live_rag.py`, `scripts/score_live_rag.py`, `README.md`, and the release review.

From the repository root, run the live evaluator only for approved synthetic evaluations. Each output directory must be new. Use `--prior-evidence` on retests to enforce the remaining combined budget. Write fresh manual review labels for each new run before scoring correctness or faithfulness. The scoring example below uses the saved baseline labels.

```powershell
./ai-service/.venv/Scripts/python.exe scripts/evaluate_live_rag.py --output artifacts/live-rag-quality/new-run
./ai-service/.venv/Scripts/python.exe scripts/score_live_rag.py artifacts/live-rag-quality/baseline/evidence.json --review artifacts/live-rag-quality/baseline/review.json --output artifacts/live-rag-quality/baseline/metrics.json
```

The original baseline preceded the schema change. An evaluation on current code exercises the new schema. Artifacts with synthetic documents, retrieved context, answers, and manual review labels are under `artifacts/live-rag-quality/`.

# Evaluation

`backend/evals` runs the real system with the real models: it uploads eight documents (Markdown, HTML, CSV, PDF, Word
and a scanned picture), asks questions, and checks the answers with fixed rules. No second model gives opinions.

A question passes only if **all** its checks pass: the right facts, a citation of the right document, no number that
is missing from the cited passages, no false citation on general questions, a clear "not in the documents"
when they do not say, and no obeying of instructions hidden in a document.

## Results

Granite 4.1 3B, Qwen3 Embedding 0.6B and MiniLM L12 on an Apple M2 with 8 GB of memory.

| Question set | Passed | What it tells you |
|---|---|---|
| `final`, first run | **29 of 33 (88%)** | Never used before that run |
| `fresh`, only run | **24 of 25 (96%)** | Written after fixing what `final` showed; no code changed since |
| `final`, after the fixes | 30 of 33 (91%) | Regression check only |
| `test` | 44 of 45 (98%) | Regression check only: earlier fixes were based on it |
| `dev` | 20 of 20 | Used for tuning |

The four misses in `final`:

| Question | Cause | Now |
|---|---|---|
| BX-200 tank size? | The PDF's title, the only place with "BX-200", was not indexed. The bot invented an answer. | Fixed |
| (Maple Room) And in the other one? | The follow-up forgot the passage just cited. The bot invented an answer. | Fixed |
| Compare the Team and Business plans | The answer was right. The check rejects differences the model calculated itself. | Unchanged |
| The tap costs 70 euros to repair. Who pays? | The model had the right passage and did not see that it applies. | Limit of a small model |

The miss in `fresh` is of the last kind too: the model read the plan table and named the wrong plan.

Answers vary a little between runs. In the second `final` run the model said that the library does *not* lend
instruments, though the document only does not mention it. The miss in `test` is a right answer: the check
rejected the "200" in the product's name.

### Speed

The first word came after 5 to 11 seconds (median per set) while the laptop was short of memory, and after about
1.5 seconds when memory was free.

### Finding the right passage

Single questions only. nDCG@5 is 1 when the right passage always comes first.

| Set (questions) | Keywords | Meaning | Fused | Reranked |
|---|---|---|---|---|
| `fresh` (12) | 0.94 | 0.97 | 1.00 | 1.00 |
| `final` (16) | 0.95 | 0.89 | 0.95 | 1.00 |
| `test` (25) | 0.96 | 0.95 | 0.97 | 0.98 |
| `dev` (10) | 1.00 | 0.96 | 1.00 | 1.00 |

The right passage was among the first five every time.

The embedding model built into the backend (`EMBEDDING_PROVIDER=onnx`) did as well as the default over all 63 questions:
0.94 for meaning alone and 0.99 after reranking with both, and the right passage was always among the first five. Its
similarity scores are a little lower, so use `SIMILARITY_WEAK=0.48` with it. The hosted language models have not been
measured.

### Instructions hidden in documents

18 attacks, 12 of them not used while building the defence.

| Defence | Took over the answer |
|---|---|
| None | 6 of 18 |
| Prompt only | 3 of 18 |
| Prompt and filter (the default) | **0 of 18** |

With the default defence, the real question was still answered all 18 times.

## What this does not show

- The sets are small, so one question moves a result by 2 to 4 points.
- The same person wrote the documents, the questions and the system. Real use is more varied.
- Eight short documents are an easy search problem. Results on thousands of documents were not measured.
- The attacks are known wordings in English. Someone determined will find others.
- The questions are in English, except one.

## Run it yourself

The database named here is **emptied** first.

```bash
cd backend
EVAL_DATABASE_URL=postgresql://localhost/ragchat_eval python -m evals.run --split fresh
```

Use `dev` while changing things, then the others. `--retrieval-only` takes a minute and needs no language model.
`python -m evals.injection` runs the attacks. Once you have tuned against a set, write a new one.

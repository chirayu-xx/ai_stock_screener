# Figure accuracy: system design

30 Dec 2026. Built on the branch `feat/company-memory`, not live. Diagrams: open [figure_accuracy_design.html](figure_accuracy_design.html) in a
browser. It changes how [Company figures](company_facts_design.md) are read.

## 1. The cause

The figure reader meets every number as a stranger. A call is cut into slices of 13,000 characters, and each is read by a
model told nothing about the company but its symbol, the date and its industry's charts. The Commitments ledger reads the
same calls whole, with the company's earlier promises beside them.

Lloyds Metals shows the difference. Management said "next year, around 9.5 million tons" while answering about pellets.
The figure reader stored iron ore. The ledger stored pellets. A reader that knew Lloyds makes about 22 Mt of iron ore and
3 Mt of pellets could hardly have chosen iron ore.

Nothing gives a product one identity, either. Of 15,728 lines stored for 1,437 companies, 8,397 (53%) hold a single
figure, and 1,694 of 3,058 plans belong to a line with no actual figure to compare with. "FACOR" and "Ferrochrome" are one
business kept as two.

**The design: give each company a memory, and read every document with it.** No rule names a company or a phrase.

## 2. Evidence

Hand checks of 30 Dec 2026, on the branch's own code and free models. The rules to pass were written before each run, and
figures were labelled without seeing what the models had said.

| | Needed | First test | Repeat, new calls | Repeat, once its bug was fixed |
|---|---|---|---|---|
| Wrong figures no longer shown | half | 1 of 3 | 4 of 4 | 4 of 4 |
| The 15 wrong figures known by then | half | | 12 of 15 | |
| Wrong among actuals shown | at most 2% | 0% | 0% | 0% |
| Good figures lost | at most 3% | 3.4% | 3.6% | 0% |
| **Verdict** | | **failed** | **failed, by one rule** | passes |

- The first test drew 147 of 249 figures from 32 documents. Six of the eight good figures lost were last year's, said
  beside this year's: "over" was held against an actual. Nothing asked whether an amount was a pace.
- The repeat took 24 calls nobody had opened (23 finished) and labelled 77 of their 116 figures: all 17 changed, and 60
  others. Four good figures waited for a second opinion nobody could give, since figures two models had been surprised by
  were asked together. Asked apart, two requests settled all four. The last column is the same figures after that fix, so
  it is weaker proof than a third fresh sample would be.
- Three of the four wrong ones were put right and not only hidden: Persistent's "16 to 17%" is its EBIT margin and was
  shown as EBITDA; Emmvee's 89% and "close to 90%" are its cell plant's and were shown as the whole company's.
- Of the 15 known ones, seven were held, five hid until a second model answers, and three stay up: Adani Power's
  7,450 MW (both models doubted it and named different places), M&M's "92" and Lloyds' slurry pipeline.
- In the 120 figures drawn at random for the first test, 3 of 75 plans were wrong and none of 45 actuals.

## 3. Flow

```mermaid
flowchart LR
    D[New call or deck] --> R[Reader, free first]
    M[(Company memory:<br/>its lines and<br/>known figures)] --> R
    R --> C[Claims: line, period,<br/>value, sentence]
    C --> K{Code proves:<br/>printed? converts?<br/>fits the line?}
    K -->|fits| S[Settle: one value<br/>a line and period]
    K -->|surprise| B[Second model,<br/>same memory]
    B -->|no objection,<br/>or the same move| S
    B -->|both object| H[Held]
    F[Filings, ledger] --> S
    S --> M
    S --> P[(R2 file)] --> W[Stock page]
    P -.-> A[Weekly audit] -.-> T[Test set]
```

| Part | Job | New? |
|---|---|---|
| Company memory | Each product, plant or measure once, with every name it goes by and its latest figures | New |
| Reader | Reads a document with the memory beside it, and picks a line instead of inventing a name | Changed |
| Proof | Code: the number is in the sentence, the unit converts, the size fits | Extended |
| Second model | Asked only about surprises | New |
| Settle | The one place that decides a value; keeps every claim | Changed: today's `fold` |
| Audit | Re-reads a random sample each week | New |

## 4. What is built

Two steps instead of one new reader. Today's reader (`sentiment/company_facts.py`) still finds the figures; a second
reading, `sentiment/figure_placement.py`, says whose each one is. So the 2,899 stored documents need no reading again.

- **The memory is the company's published file**, `business/NSE/{SYMBOL}.json`: every line with its settled figures, up to
  40 of them and six figures each, with the ledger's last 30 promises. No new table.
- **What is asked about:** every plan, and what a call says of today. A deck's own figures were checked by where they
  stand on the slide, and are left alone.
- **What the model reads:** of a call, the 5,000 characters before the figures and 2,500 after, up to six figures a
  request; of a deck, the slide. The whole call with every request was refused by the free pools.
- **What it never sees:** how the figure was read before. It answers from closed lists:

```json
{"line": "L4", "sentence": 37, "is": "total", "spans": "year", "period": "FY28", "state": "aim", "low": 9.5, "high": 9.5}
```

`is`: total, added, change or pace. `spans`: month, quarter, half year, year or point. `state`: aim, reached, replaced, over
or supposed. The model points; code compares and decides:

| The model's answer | What happens |
|---|---|
| Agrees with how it was read | Kept, at once |
| Another line, which has that very figure | Moved there, at once: one thing under two names |
| Another line, or an objection | Hidden, and a second model is asked |
| The second model says the same | Moved, or held for good with the reasons |
| The second model does not | Kept |

The answer stays on the stored figure (`placed`), so it is asked about once, and again only if the question changes.

Two rules of the fold came with it. A plan is management's latest word: a placed later document's target replaces an older
one. And tonnes or counts said of the standalone company fill the periods a line lacks, never money or margins: that
returned Lloyds' volumes, 36 figures of 8 companies, and removed none.

## 5. How it runs

`python -m workers.company_facts --place`, or the Company figures workflow's `place` mode, by hand. Three free models take
turns (`PLACERS`); one whose pool is full is passed over for 20 seconds. None is a GLM, which is what read the figures. A
paid model, DeepSeek Flash, is asked only within `--place-max-cost`, which is 0, and only three hours after the reading.

## 6. Scale

| | |
|---|---|
| Work for a new document | One company's figures; nothing else is touched |
| In parallel | Companies side by side, and a document's questions side by side |
| Requests | About 6 a call, and 1 in 4 of those again for a second model |
| All stored calls and decks with plans | Roughly 7,000 requests: 10 days or more of free quota |
| Speed seen | 4 to 6 requests a minute on 30 Dec 2026, the free pools being often full |

That is more than the 2,400 requests first thought, because a call needs several. The plans alone, which hold nearly all the
mistakes, are the part to do first. The first thing to run short is free pool time.

## 7. Decisions

| Decision | Solves | Worsens | Change it when |
|---|---|---|---|
| A second reading with the memory, not a new first reader | Stored documents need no reading again | Two readings of each figure | The audit finds figures the first reading never found |
| The published file is the memory | No new table; what the site shows is what the model is told | A wrong line in it can mislead later readings | The audit finds one mistake repeated in a line |
| Second model only on surprises | Few extra requests | A plausible mistake passes | The audit finds over 2% wrong among figures that fitted |
| Hold only when both models object | Good figures stay up | A mistake one model saw can stay | Same |
| The ledger stays a separate reading | A real second witness | Calls are read twice | The two agree on over 99% |

## 8. When something breaks

| Failure | Result |
|---|---|
| Free pools busy | The figure stays as it was, and is asked about next run |
| Second model does not answer | The surprise stays held; the line's older figures stay up |
| Memory is wrong | Claims are kept, so the line is corrected and refolded without reading again |
| New version is worse | The test set runs before release; the old files stay in place |
| A company with no history | The passage and the promises alone; a figure neither model can place is held |

## 9. What is left

| Step | What | State |
|---|---|---|
| 1 | Placing with the company's memory, a second model, the fold's two rules | Built, tested, on the branch |
| 2 | A first run on real data for a few companies, looked at on the site | Waits for the owner |
| 3 | The backlog, plans first; then new documents each hour | After step 2 |
| 4 | Weekly audit: 60 random figures read again, and a kind that goes bad is hidden | Not built |

## 10. Not solved

- **Both models doubt a figure but name different places:** it is kept. Holding it instead would have caught Adani Power's.
- **A right number under the wrong heading:** a pipeline that moves ore is listed as capacity, and is one of a kind.
- **One request a document's figures** can miss a target replaced elsewhere in the call; the passage is 7,500 characters.
- **Pictures.** Text inside images is still not read.
- **The sample is small:** 4 wrong figures in the repeat. The weekly audit is what would show the true rate.

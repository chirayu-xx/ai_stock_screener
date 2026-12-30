# Figure accuracy: system design

30 Dec 2026. Proposed, not built. Diagrams: open [figure_accuracy_design.html](figure_accuracy_design.html) in a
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

The same free model, Nvidia's, was asked about five known mistakes: without the company's lines it caught 2, with them 4.

| Free models, with the company's lines | Seen while designing | Never seen before |
|---|---|---|
| Wrong figures caught by the first model | 9 of 10 | 1 of 2 |
| Good figures left alone or merged correctly | 28 of 29 | 30 of 35 |
| Good figures hidden or moved wrongly | 1 of 29 at most | 3 of 35, and 2 not settled |
| Misleading or outdated figures caught | 1 of 10 | 2 of 3 |

- It put Lloyds' 9.5 Mt on pellets, read "high 40s" as 47-49, and saw that "another 1 lakh ton" is an addition.
- It joined "HRRL" to "Rajasthan refinery" and "FACOR" to "Ferrochrome", which comparing words cannot do.
- M&M's "92" was placed on the line that already says "FY28 plan: 92k", which shows the scale was lost.

**This is promising and not yet proof.** The unseen set held only two wrong figures. The rules for what each answer does
(section 4) were written after its answers were read. Section 9 sets the test that decides.

## 3. Flow

```mermaid
flowchart LR
    D[New call or deck] --> R[Reader, free first]
    M[(Company memory:<br/>its lines and<br/>known figures)] --> R
    R --> C[Claims: line, period,<br/>value, sentence]
    C --> K{Code proves:<br/>printed? converts?<br/>fits the line?}
    K -->|fits| S[Settle: one value<br/>a line and period]
    K -->|surprise| B[Second model,<br/>same memory]
    B -->|both say so| S
    B -->|they differ| H[Held]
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

## 4. How a figure is read

The model gets the memory (up to 40 lines, each with its last six figures), the ledger's open promises, and the document
in numbered sentences. It gives closed answers:

```json
{"line": "L4", "line_sentence": 37, "is": "total", "spans": "year",
 "period": "FY28", "state": "aim", "figure": "9.5 million tons"}
```

`is` is total, added or change. `spans` is month, quarter, half year, year or point. `state` is aim, reached, replaced or
over. The model points and copies; code converts, compares and decides:

| Answer | What code does |
|---|---|
| A line the company has | The figure goes there; a repeat of a figure already there drops out |
| No line fits | A new line, only when the cited sentence names it |
| "added" or "change" on a total's line | Not that line's level: held |
| A month or quarter offered as a longer period | Kept under the period it covers |
| "replaced" or "over" | The older target ends; the newer one stands |
| "reached" | Shown as what it is, not as a plan |

**Surprise.** How far plans usually stand from a line's latest figure is measured across all companies: today the middle
90% of volume and money plans are 0.25 to 3.2 times it, and of margins -6 to +10 points. A figure outside that range is
not wrong; it is asked about twice. The range is recalculated from the data, not typed in.

## 5. Data

| Store | Key | Holds |
|---|---|---|
| D1 `company_lines` (new) | market, symbol, line_id | Measure, name shown, other names, unit, whether standalone and consolidated differ |
| D1 `fact_readings` (exists) | document | Each claim gains `line_id`, the sentence numbers and the closed answers |
| R2 `business/NSE/{SYMBOL}.json` (exists) | symbol | What the page reads |

Claims are only added, never overwritten, so a better rule needs no new reading. A line id never changes; a merge records
the old id as another name. Standalone and consolidated apply to money lines alone: tonnes are tonnes, which is what hid
Lloyds' volumes.

## 6. Scale

| | |
|---|---|
| Work for a new document | One company's memory; nothing else is touched |
| In parallel | Companies side by side; one company's documents in date order |
| New documents | 1,735 in November; up to 180 in a day |
| Extra tokens for the memory | About 1,500 a request |
| Moving today's figures over | About 1,400 requests to settle lines, and 1,000 to place the plans |

Free models are asked first, for three hourly runs; then a paid one, under a limit of $0.05 a day that is off until the
owner sets it. The move takes about a week of free requests, as pools allow. The first thing to run short is free pool
time in results season. The signal is the age of the oldest unread document.

## 7. Decisions

| Decision | Solves | Worsens | Change it when |
|---|---|---|---|
| Memory given to the reader, not only a check afterwards | The cause; one reading does the work | A wrong line in the memory misleads later readings | The audit finds one mistake repeated in a line |
| Lines with fixed ids | Duplicates, renamed products, broken history | A settling pass for 1,437 companies | Over 2% of merges are wrong |
| Second model only on surprises | Few extra requests | A plausible mistake passes | The audit finds over 2% wrong among figures that fitted |
| Hold only when both models object | Good figures stay up | A mistake one model saw can stay | Same |
| The ledger stays a separate reading | A real second witness | Calls are read twice | The two agree on over 99% |

## 8. When something breaks

| Failure | Result |
|---|---|
| Free pools busy | The document waits, then the paid model reads it within the limit |
| Second model does not answer | The surprise stays held; the line's older figures stay up |
| Memory is wrong | Claims are kept, so the line is corrected and refolded without reading again |
| New version is worse | The test set runs before release; the old files stay in place |
| A company with no history | No memory yet: its first document is read twice |

## 9. Build order and the test that decides

| Step | What | Released |
|---|---|---|
| 1 | Company memory: settle today's 15,728 lines, and refold | After its merges are sampled |
| 2 | The reader with memory, on a branch beside the old one | No |
| 3 | **The test** | Decides |
| 4 | Move the plans, then the actuals; switch new documents over | Only if step 3 passes |
| 5 | Weekly audit | With step 4 |

**The test, fixed now:** 150 figures nobody has looked at, with 30 or more taken from those the old and new readers differ
on, labelled before the new answers are opened. It passes if the new reader has at most half the old one's wrong figures,
at most 2% wrong among actuals, and loses at most 3% of the good ones.

## 10. Not solved

- **Outdated targets.** Only 1 of 10 seen while designing was caught. A slide's 8,000-10,000 t of copper is replaced on
  the call, in another document: only settling across documents in date order can see it. That part is untested.
- **"What if" answers.** Kaynes' 17.5% margin was hypothetical, and both models took it as real.
- **One request a document.** The trial sent one figure a request. Whole documents may be read less well.
- **Pictures.** Text inside images is still not read.
- **A wrong move.** SG Mart's 7%, for profiles alone, was moved to the whole company.

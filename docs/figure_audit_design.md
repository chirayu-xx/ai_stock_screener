# Figure audit

How right the figures on the Drivers tab are, over every company at once. Built 30 December 2026.

## Why

1,437 companies show 35,349 figures and 3,058 plans, and nobody can look at each. A reading is right about 94 times in 100, so
some 2,300 are wrong, and until now a wrong one was found when someone opened its page. Fixing that one page changes nothing
for the rest. So every figure goes through one loop:

```mermaid
flowchart LR
  P[Every figure shown] --> C{Check, by code, daily}
  C -->|something else says the same| B[backed]
  C -->|nothing either way| A[alone]
  C -->|something speaks against it| D[doubted]
  A --> Q[One line for all companies,<br/>most misleading first]
  D --> Q
  Q --> L[Second look: free models<br/>with the company's memory]
  L -->|two agree| P
  P -.->|random sample, weekly| S[One score:<br/>share right, kinds of mistake]
  S -.->|says what to build next| C
```

## The checks (`screener/figure_checks.py`)

| | What | 30 Dec 2026 |
|---|---|---|
| Backed | another document gives the same value | with the sums, 20% of figures |
| Backed | its quarters or halves add up to it | 313 halves and years |
| Backed | the company's EBITDA margin is as filed | counted in production only |
| Doubted | one plan told with its date and without | 109 |
| Doubted | over four times the figure before it | 88 |
| Doubted | its quarters do not add up to it | 45 |
| Doubted | a plan far below what there is today | 15 |
| Doubted | a thousand or a lakh lost | 12 |

About half the doubts are right figures that look odd, so a doubt hides nothing: it moves the figure up the line. A figure
on one reading is not wrong for that either; hiding those would blank four fifths of the tab.

## The score (`workers/figure_audit.py`)

120 figures a week, drawn by lot from all, each as likely as another. A free model reads the passage with the company's
memory and is not told how the figure was read; where it disagrees, a second is asked, and only two together make a figure
wrong. The row says the share right, between what the truth lies 19 times in 20, and the same for backed, alone and doubted
figures apart, which tells whether the checks are worth anything. It is a model's judgement: check a week's by hand once a
quarter.

## What it does not do

Change or hide a figure, spend money, or name a company in code. Rows and scores are R2 objects the site does not serve.

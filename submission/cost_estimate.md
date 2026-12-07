# Cost estimate

| | Value |
| --- | --- |
| Model chosen | openai:gpt-6-luna (compared with openai:gpt-5.6-luna) |
| Date of run / questions in run log | 2026-12-07 / 14 (7 per model) |
| Price per 1M input tokens | USD 0.10 (source: <pricing page URL>, read <date>) |
| Price per 1M output tokens | USD 0.50 (same source) |
| Input tokens per question (run log) | 10,734 - 13,645, average **11,782** |
| Output tokens per question (run log) | gpt-6-luna 2,667 - 4,638, average **3,695**; gpt-5.6-luna average 2,906 |

> Confirm that USD 0.10 / 0.50 is the price of gpt-6-luna. If gpt-5.6-luna has a different price, use it in the second row of the table below.

## Cost per question (from the run log)
gpt-6-luna: 11,782 / 1,000,000 x 0.10 + 3,695 / 1,000,000 x 0.50 = 0.00118 + 0.00185 = **USD 0.0030** (about 1.3 sen)

| Model | Tokens in | Tokens out | Cost per question |
| --- | --- | --- | --- |
| gpt-6-luna | 11,782 | 3,695 | USD 0.0030 |
| gpt-5.6-luna (same price assumed) | 11,782 | 2,906 | USD 0.0026 |

## Per month
Volume: 12 finished products; questions come mostly after the year-end price round and mid-year changes.
Assume 3 procurement staff x 10 questions a working day x 22 days = **660 questions a month** (generous; covers re-asking).

Monthly cost = 660 x USD 0.0030 = **USD 2.00 a month (about RM 8.60 at 4.3)**.

## Check against the first estimate
Before the run I estimated 9,300 tokens in and 1,000 out = USD 0.00143 per question. The run log shows USD 0.0030,
**about twice as much - more than the 20 % tolerance**. Reasons:
1. Input +27 %: I estimated tokens as characters / 4; the facts JSON is full of numbers and ids, which use more tokens per character.
2. Output x3.7: these models "think" before answering, and the thinking tokens are billed as output. The visible JSON answer is about 1,000 tokens.

The estimate above now uses the run-log figures. Even at double the first estimate it is about RM 9 a month.

## How cost is kept down
- The comparison and the rule-based answer are free and always shown; the AI is only called when "Use AI summary" is on.
- Only changed items and their remarks are sent (no unchanged items, no file paths, no supplier addresses).
- Maximum 10 AI calls per minute per user.

## Failure and load
- If the AI is slow (timeout) or unavailable, the user still gets the full comparison, the drivers and the original
  remarks with their sources (tested: the first two evaluation runs failed and every answer fell back cleanly).
- The program runs on each user's own PC, so users do not compete for one server; computing one comparison takes
  under 1 s. The AI answer takes 16-30 s (average 22 s). The limit is the AI provider's rate limit on your plan:
  at about 15,500 tokens per question, a 200,000 tokens/minute limit allows about 12 questions a minute across the
  company - far above 660 a month.

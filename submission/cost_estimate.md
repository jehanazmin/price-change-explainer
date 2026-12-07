# Cost estimate

> Fill in the bracketed values after your evaluation run. The token figures below were measured from the prompt
> size; replace them with the averages from `logs/runs.jsonl` (the run log records real token counts).

| | Value |
| --- | --- |
| Model | <provider:model> |
| Date of run / questions in run log | <yyyy-mm-dd> / <n> |
| Price per 1M input tokens | USD <x> (source: <pricing page URL>, read <date>) |
| Price per 1M output tokens | USD <y> (same source) |
| Input tokens per question | measured from prompts: 7,900 - 11,000, average ~9,300 (12 products). Run log average: <n> |
| Output tokens per question | expected 600 - 1,500. Run log average: <n> |

**Cost per question** = input_tokens / 1,000,000 x input price + output_tokens / 1,000,000 x output price
= 9,300 / 1e6 x <x> + 1,000 / 1e6 x <y> = **USD <z>**

**Volume:** 12 finished products. Price questions come mostly after the year-end price round and mid-year changes:
assume 3 procurement staff x 10 questions a working day x 22 days = **660 questions a month** (generous; also covers re-asking).

**Monthly cost** = 660 x USD <z> = **USD <m>** (about RM <m x 4.3>).

Check: the run-log average cost per question must be within about 20 % of the estimate; if not, explain why
(e.g. products with more changed items send more remarks).

How to keep cost down: rule-based answer is free and always shown; the AI is only asked when "Use AI summary" is on;
only changed items and their remarks are sent; 10 AI calls per minute limit.

**Capacity:** the program runs on each user's own PC, so users do not compete for one server. One answer needs about
0.3 s of computation plus the AI time; the AI provider's rate limit (requests/tokens per minute on your plan) is the
real ceiling - at 9,300 tokens per question a 200,000 tokens/minute limit allows about 20 questions a minute across the company.

| When | Label | Settings | Per repo | Bugs caught | Findings on a planted bug | Time per MR |
|---|---|---|---|---|---|---|
| 2026-12-24 18:09 | stock | PR-Agent as shipped | sample-shop 4/6, sample-web 3/5 | 7/11 (64%) | 7/7 | 3 min |
| 2026-12-24 16:02 | phase0 | passes, checklist, verifier | sample-shop 4/6, sample-web 3/5 | 7/11 (64%) | 7/7 | 6–8 min |
| 2026-12-24 16:19 | phase123 | + rules, related code, investigator | sample-shop 5/6, sample-web 3/5 | 8/11 (73%) | 8/8 | 7.5–8.5 min |
| 2026-12-24 18:34 | exp-all | + evidence verifier, refute retries, 3 focus passes, static hints | sample-shop 5/6, sample-web 5/5 | 10/11 (91%) | 10/10 | 8–11.5 min |
| 2026-12-24 19:42 | exp-nohints-edges | + evidence verifier, refute retries, 1 combined focus pass, no static hints | sample-shop 5/6, sample-web 4/5 | 9/11 (82%) | 9/9 | 8.5 min* |

One run per setup on 11 bugs: a difference of 1 is noise. Scored one-to-one (a finding counts for at most one bug);
the first scorer double-counted and showed 11/11 for phase123, which was wrong. The static-hint patterns were
written knowing these planted bugs, so exp-all flatters itself; exp-nohints-edges is the fairer number.
\* sample-web took 60 min in that run because one Ollama request hung for ~54 min; review time without the hang ~8 min.
Remaining misses in the last two runs were found by the model but folded into another finding on the same lines
(coupon stacking inside "float division"; unencoded URL inside "missing dependency"), which the funnel log shows.

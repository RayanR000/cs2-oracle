# Tier-windowed conformal correction, h=3, forward test — preregistration (2026-12-20, before any scored date)

Origin: post-hoc observation in the 2026-12-20 replays (Oct 1..Dec 17, h=3): a 7-date windowed conformal multiplier per
price tier cut mean |tier coverage - 80| from 5.7pp (served) to 3.1pp. It was a CONTROL there, never a candidate, so that
number is a hypothesis, not a result. This preregistration tests it on dates it has not seen.

Candidate: per tier T1[1,5) T2[5,20) T3[20,100) T4[100,inf) by `current_price`, h=3 only. For forecast date d, from outcomes
with target_date < d: s = |actual-mid| / ((high-low)/2); m_d = max(0.8-quantile of s over the last 7 resolved forecast dates
in that tier, 0.25). Adjusted interval = mid +/- m_d * half-width. Covered iff s <= m_d. Served = stored `in_interval`.
Window: the FIRST 20 scoreable h=3 forecast dates >= 2026-12-18 (cohort current_price >= 1, in_interval present).
Refusal guard: fewer than 20 dates -> print the count, compute nothing. One run; later dates never enter.
Primary: mean over tiers of |pooled coverage - 80|, candidate vs served; moving-block bootstrap over dates
(block 3, 2000 draws, seed 1) of paired difference (served - candidate), 90% interval.
PASS: paired difference >= 1.5pp, interval excludes 0, NO tier's candidate coverage < 70%, median m_d <= 1.5 in every tier.
Else NOT PASS. A PASS earns a shadow-served prereg, not a ship. Amendments must be disclosed, not silent.
Known risks: one ~3-week regime; T4 rows are few (report n); a market-wide shock dominates the window.
Instrument: backend/scripts/tier_windowed_conformal_h3_read.py (reads origin/main of cs2-oracle-data via git show; never writes).

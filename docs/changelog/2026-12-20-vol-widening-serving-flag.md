# 2026-12-20: market-wide vol widening, serving layer behind a flag (off)

`models/vol_widening.py` + `ItemForecaster.VOL_WIDENING` (class constant, default `False`). When on, the served band's offsets are
multiplied by `clip(rel_t, 1.0, 1.6)` (the signal frozen in the 2026-12-17 preregistration), through the same per-row multiplier as the
tier factor, so it lands in `band_multiplier` and the feedback refit divides it out. Any failure serves 1.0.

Signal on fresh prices (universe-filtered): 1.0 on 11-20, **1.6 (the cap) from 12-01 through 12-20**. While the regime lasts this is a
constant 1.6x on top of #185.

Enabling it changes the band the preregistered shadow read scores (`forecast_outcomes` would then record the widened band). Before
flipping the flag, either amend the prereg openly (read on the unwidened band reconstructed via `band_multiplier`) or accept that the
read is superseded, as was done for the tier reads in #185.

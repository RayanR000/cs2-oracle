from datetime import date, timedelta

BASE = date(2026, 9, 1)


def _dates(n):
    return [BASE + timedelta(days=i) for i in range(n)]


def _rows(dates, items=5, err=1.0, covered=True, width=10.0):
    return [
        {
            "forecast_date": d,
            "item_id": i,
            "abs_error": err,
            "in_interval": covered,
            "width_pct": width,
        }
        for d in dates
        for i in range(items)
    ]


def _evaluate(last, gbm, **overrides):
    from backtest.promotion import evaluate_centre_promotion

    params = dict(
        horizon=7,
        rows_last=last,
        rows_gbm=gbm,
        candidate_versions={"v1"},
        candidate_fingerprints=None,
        artifact_versions={"art1"},
        expected_batches=20,
        observed_batches=20,
        resolution_ok=True,
    )
    params.update(overrides)
    if params["candidate_fingerprints"] is None:
        # One fingerprint per nightly batch, distinct across nights, as production writes them.
        dates = sorted({str(r["forecast_date"]) for r in last})
        params["candidate_fingerprints"] = {(d, f"{i:064d}") for i, d in enumerate(dates)}
    return evaluate_centre_promotion(**params)


def _passing():
    dates = _dates(20)
    return _rows(dates, err=1.0), _rows(dates, err=2.0)


def test_nineteen_dates_is_insufficient():
    dates = _dates(19)
    result = _evaluate(_rows(dates, err=1.0), _rows(dates, err=2.0), expected_batches=19, observed_batches=19)
    assert result.verdict == "INSUFFICIENT_EVIDENCE"


def test_clear_win_with_neutral_coverage_passes():
    last, gbm = _passing()
    result = _evaluate(last, gbm)
    assert result.verdict == "PASS_FOR_MANUAL_PROMOTION"


def test_win_crossing_zero_is_unresolved():
    dates = _dates(20)
    last = _rows(dates[:10], err=0.0) + _rows(dates[10:], err=4.0)
    gbm = _rows(dates, err=2.0)
    result = _evaluate(last, gbm)
    assert result.verdict == "UNRESOLVED"


def test_coverage_regression_blocks_pass():
    dates = _dates(20)
    last = _rows(dates, err=1.0, covered=False)
    gbm = _rows(dates, err=2.0, covered=True)
    result = _evaluate(last, gbm)
    assert result.verdict == "UNRESOLVED"


def test_clear_loss_is_rejected():
    dates = _dates(20)
    result = _evaluate(_rows(dates, err=3.0), _rows(dates, err=1.0))
    assert result.verdict == "REJECTED"


def test_low_overlap_fails_eligibility():
    dates = _dates(20)
    last, gbm = _passing()
    dropped = [r for r in gbm if not (r["forecast_date"] == dates[0] and r["item_id"] < 2)]
    result = _evaluate(last, dropped)
    assert result.verdict == "DATA_INTEGRITY_FAILURE"


def test_low_completeness_fails_eligibility():
    last, gbm = _passing()
    result = _evaluate(last, gbm, observed_batches=15)
    assert result.verdict == "DATA_INTEGRITY_FAILURE"


def test_two_fingerprints_in_one_batch_fail_eligibility():
    last, gbm = _passing()
    fps = {(str(d), f"{i:064d}") for i, d in enumerate(_dates(20))} | {(str(BASE), "b" * 64)}
    result = _evaluate(last, gbm, candidate_fingerprints=fps)
    assert result.verdict == "DATA_INTEGRITY_FAILURE"
    assert any("within 1 date" in r for r in result.reasons)


def test_one_fingerprint_per_night_is_eligible():
    """Regression: the fingerprint hashes each run's feature_cutoff_at, so it differs every night.
    The old across-window check failed every real panel (80 distinct over 80 dates, 2026-12-09)."""
    last, gbm = _passing()
    assert _evaluate(last, gbm).verdict == "PASS_FOR_MANUAL_PROMOTION"


def test_mixed_artifacts_fail_eligibility():
    last, gbm = _passing()
    result = _evaluate(last, gbm, artifact_versions={"art1", "art2"})
    assert result.verdict == "DATA_INTEGRITY_FAILURE"


def test_resolution_mismatch_fails_eligibility():
    last, gbm = _passing()
    result = _evaluate(last, gbm, resolution_ok=False)
    assert result.verdict == "DATA_INTEGRITY_FAILURE"


def test_thousands_of_rows_still_fail_without_dates():
    dates = _dates(5)
    last = _rows(dates, items=2000, err=1.0)
    gbm = _rows(dates, items=2000, err=2.0)
    result = _evaluate(last, gbm, expected_batches=5, observed_batches=5)
    assert result.verdict == "INSUFFICIENT_EVIDENCE"


def test_narrower_band_that_covers_no_less_passes():
    dates = _dates(20)
    result = _evaluate(_rows(dates, err=1.0, width=9.9), _rows(dates, err=2.0, width=10.0))
    assert result.verdict == "PASS_FOR_MANUAL_PROMOTION"


def test_narrower_band_that_covers_less_is_unresolved():
    dates = _dates(20)
    last = [dict(r, in_interval=(r["item_id"] != 0)) for r in _rows(dates, err=1.0, width=9.9)]
    result = _evaluate(last, _rows(dates, err=2.0, width=10.0))
    assert result.verdict == "UNRESOLVED"


def test_wider_band_never_passes():
    dates = _dates(20)
    result = _evaluate(_rows(dates, err=1.0, width=10.1), _rows(dates, err=2.0, width=10.0))
    assert result.verdict == "UNRESOLVED"


def test_width_delta_is_the_median_paired_difference():
    # One pair in five differs by a rounding step; that pair is each arm's median row, so the
    # marginal medians differ by 0.005 pp while the median paired difference is 0. The gate must
    # read the paired figure, as it does for error and coverage (the 2026-12-22 h=30 case).
    dates = _dates(20)
    last, gbm = _rows(dates, err=1.0), _rows(dates, err=2.0)
    widths_gbm = [38.0, 39.99, 40.0, 40.01, 42.0]
    widths_last = [38.0, 39.99, 40.005, 40.01, 42.0]
    for rl, rg in zip(last, gbm):
        rl["width_pct"] = widths_last[rl["item_id"]]
        rg["width_pct"] = widths_gbm[rg["item_id"]]
    result = _evaluate(last, gbm)
    assert result.median_width_last_pp - result.median_width_gbm_pp > 0.001
    assert result.width_delta_pp == 0.0
    assert result.verdict == "PASS_FOR_MANUAL_PROMOTION"

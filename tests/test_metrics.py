import pytest

from dpc import metrics as M
from dpc.forecast import round_half_up


def test_wape_bias_mape_reference_example():
    A, F = [100, 0, 50], [90, 10, 60]
    assert M.wape(F, A) == pytest.approx(0.20)  # 30 / 150 = 20 percent
    assert M.bias(F, A) == pytest.approx(10 / 150)  # +6.67 percent, positive = over-forecast
    assert M.signed_pct(M.bias(F, A)) == "+6.7%"
    m, excluded = M.mape(F, A)
    assert m == pytest.approx(0.15) and excluded == 1  # (0.10 + 0.20) / 2 on two nonzero rows


def test_zero_actuals_make_wape_unavailable_and_mae_used():
    assert M.wape([1, 2], [0, 0]) is None
    assert M.bias([1, 2], [0, 0]) is None
    assert M.mae([1, 2], [0, 0]) == pytest.approx(1.5)
    assert M.mape([1, 2], [0, 0]) == (None, 2)
    assert M.pct(None) == "n/a"


def test_metrics_reject_missing_pairs():
    with pytest.raises(ValueError):
        M.wape([1, float("nan")], [1, 2])


@pytest.mark.parametrize("x,expected", [(0.5, 1), (1.5, 2), (2.5, 3), (2.4999, 2), (0.49, 0), (-0.4, 0), (-3.0, 0), (204.0, 204),
                                        (162.5, 163), (0.1 + 0.2 + 2.2, 3)])
def test_round_half_up_deterministic_nonnegative(x, expected):
    assert round_half_up(x) == expected


def test_round_missing_raises():
    with pytest.raises(ValueError):
        round_half_up(float("nan"))

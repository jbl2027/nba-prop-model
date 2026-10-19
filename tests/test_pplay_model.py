"""M5 P(play) model pieces: reason types, days buckets, and the numpy logistic fit recovering known rates."""
import numpy as np
import pandas as pd

from scripts import pplay_model as m


def test_reason_types():
    assert m.reason_type("Injury/Illness - Left Knee; Injury Management") == "rest"
    assert m.reason_type("Rest") == "rest"
    assert m.reason_type("Injury/Illness - Right Ankle; Sprain") == "injury"
    assert m.reason_type("G League - Two-Way") == "other" and m.reason_type(float("nan")) == "other"


def test_days_bucket():
    assert [m.days_bucket(x) for x in (0, 2, 3, 30)] == ["0", "1-2", "3-6", "7+"]


def test_logistic_recovers_status_rates():
    rng = np.random.default_rng(0)
    rates = {"Probable": 0.95, "Questionable": 0.5, "Doubtful": 0.05}
    d = pd.DataFrame({"status": np.repeat(list(rates), 4000), "mpg20": 0, "rtype": "injury", "dbucket": "0"})
    d["appeared"] = rng.random(len(d)) < d["status"].map(rates)
    X, names = m.design(d)
    p = m.predict(X, m.fit(X, d["appeared"].to_numpy(float), names))
    for s, r in rates.items():
        assert abs(p[(d["status"] == s).to_numpy()].mean() - r) < 0.02

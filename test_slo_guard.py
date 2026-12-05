import json

import pytest

from load_guardrails import SLO, LoadProfile, SLOGuard, Stage, percentile


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def guard(**slo):
    clock = Clock()
    g = SLOGuard(SLO(**{"min_requests": 10, "breaches_to_stop": 2, **slo}), clock=clock)
    return g, clock


def test_percentile():
    values = sorted(range(1, 101))
    assert percentile(values, 95) == 95
    assert percentile(values, 99) == 99
    assert percentile([], 95) == 0.0


def test_healthy_traffic_never_stops():
    g, _ = guard()
    for _ in range(100):
        g.record(100, ok=True)
    for _ in range(5):
        assert g.check().stop is False
    assert g.stopped_reason is None


def test_too_few_requests_is_not_a_breach():
    g, _ = guard()
    for _ in range(5):
        g.record(5000, ok=False)
    assert g.check().reason is None


def test_single_blip_does_not_stop_but_sustained_breach_does():
    g, _ = guard(max_error_rate=0.01)
    for _ in range(50):
        g.record(100, ok=False)
    first = g.check()
    assert first.reason and not first.stop  # one bad check is tolerated
    second = g.check()
    assert second.stop
    assert "error rate" in g.stopped_reason


def test_latency_breach_on_p95():
    g, _ = guard(max_p95_ms=500)
    for _ in range(50):
        g.record(900, ok=True)
    g.check()
    assert g.check().stop
    assert "p95" in g.stopped_reason


def test_recovery_resets_consecutive_count():
    g, clock = guard(max_error_rate=0.01, window_s=10)
    for _ in range(50):
        g.record(100, ok=False)
    assert g.check().reason
    clock.t = 20  # old errors age out of the window
    for _ in range(50):
        g.record(100, ok=True)
    assert g.check().reason is None
    for _ in range(50):
        g.record(100, ok=False)
    assert g.check().stop is False  # counter restarted


def test_report(tmp_path):
    g, _ = guard()
    for _ in range(50):
        g.record(100, ok=True)
    g.check()
    for _ in range(200):
        g.record(2000, ok=True)
    g.check(); g.check()
    report = g.write_report(tmp_path / "r.json", users_at_stop=150)
    assert report["result"] == "stopped_on_slo_breach"
    assert report["users_at_stop"] == 150
    assert json.loads((tmp_path / "r.json").read_text())["stop_reason"].startswith("p95")


def test_profile_loads_and_validates(tmp_path):
    profile = LoadProfile.from_yaml("profiles/checkout_ramp.yaml")
    assert profile.stage_at(0).users == 25
    assert profile.stage_at(130).users == 100
    assert profile.stage_at(profile.total_s + 1) is None
    assert profile.slo.max_p95_ms == 500


@pytest.mark.parametrize("change, message", [
    ({"target_host": "https://payments.prod.example.com"}, "not allow-listed"),
    ({"max_users": 10}, "exceeds"),
    ({"stages": [Stage(50, 5, 10), Stage(25, 5, 10)]}, "ramp up"),
])
def test_profile_rejects_unsafe_settings(change, message):
    params = dict(name="x", target_host="http://localhost:8080", stages=[Stage(25, 5, 10), Stage(50, 5, 10)],
                  max_users=100, allowed_hosts=["http://localhost:8080"])
    params.update(change)
    with pytest.raises(ValueError, match=message):
        LoadProfile(**params).validate()

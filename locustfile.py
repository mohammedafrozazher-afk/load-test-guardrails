"""Guarded Locust load test.

    locust -f locustfile.py --headless --host http://localhost:8080

Safety rails:
- the target host must be on the allow-list in the profile, or the test refuses to start
- load ramps up in stages (see profiles/*.yaml) instead of jumping to peak
- every request carries an X-Synthetic-Test header so services can isolate test traffic
- an SLO guard checks error rate and p95/p99 every few seconds and stops the test on breach
- a JSON report records why and at what load the test stopped
"""

import os

import gevent
from locust import HttpUser, LoadTestShape, between, events, task

from load_guardrails import LoadProfile, SLOGuard

PROFILE = LoadProfile.from_yaml(os.environ.get("LOAD_PROFILE", "profiles/checkout_ramp.yaml"))
GUARD = SLOGuard(PROFILE.slo)
CHECK_EVERY_S = 5
SYNTHETIC_HEADERS = {"X-Synthetic-Test": "true", "X-Test-Run": PROFILE.name}


@events.init.add_listener
def on_init(environment, **_):
    host = environment.host or PROFILE.target_host
    if host not in PROFILE.allowed_hosts:
        raise SystemExit(f"Refusing to load test {host!r}: not in allowed_hosts")

    if environment.runner is not None:
        gevent.spawn(_watch, environment)


@events.request.add_listener
def on_request(response_time, exception, **_):
    GUARD.record(response_time, ok=exception is None)


def _watch(environment):
    while True:
        gevent.sleep(CHECK_EVERY_S)
        decision = GUARD.check()
        users = environment.runner.user_count
        print(f"[guard] users={users} reqs={decision.requests} err={decision.error_rate:.2%} "
              f"p95={decision.p95_ms:.0f}ms p99={decision.p99_ms:.0f}ms "
              f"{'BREACH: ' + decision.reason if decision.reason else 'ok'}")
        if decision.stop:
            print(f"[guard] STOPPING: {GUARD.stopped_reason}")
            GUARD.write_report("load-report.json", users_at_stop=users)
            environment.process_exit_code = 2
            environment.runner.quit()
            return


@events.quitting.add_listener
def on_quit(environment, **_):
    if not GUARD.stopped_reason:
        GUARD.write_report("load-report.json", users_at_stop=environment.runner.user_count if environment.runner else None)


class CheckoutUser(HttpUser):
    wait_time = between(0.5, 1.5)

    @task(5)
    def browse(self):
        self.client.get("/api/products", headers=SYNTHETIC_HEADERS)

    @task(2)
    def checkout(self):
        self.client.post("/api/checkout", json={"amount": 120.00, "plan": "4-payments"},
                         headers=SYNTHETIC_HEADERS)

    @task(1)
    def health(self):
        self.client.get("/health", headers=SYNTHETIC_HEADERS)


class StepRamp(LoadTestShape):
    """Follows the stages in the profile, then stops."""

    def tick(self):
        stage = PROFILE.stage_at(self.get_run_time())
        if stage is None:
            return None
        return stage.users, stage.spawn_rate

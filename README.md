# load-test-guardrails

Load tests that are **safe to point at shared environments**. Built on [Locust](https://locust.io), with the guardrails you need before you run load against anything real:

| Guardrail | How |
| --- | --- |
| Host allow-list | The test refuses to start against a host not listed in the profile |
| Step ramp | Load rises in stages and holds each one; it never jumps straight to peak |
| User cap | No stage may exceed `max_users` |
| Synthetic traffic tagging | Every request carries `X-Synthetic-Test: true` so services can isolate, filter or drop test traffic |
| SLO auto-stop | A guard checks error rate, p95 and p99 every 5 s over a rolling window and stops the test after sustained breach |
| Report | `load-report.json` records why the test stopped, at how many users, and the last healthy reading |

The useful output of a load test is not "it passed": it is **the load level where the service stops meeting its SLO**, found without causing an outage.

## Quick start

```bash
pip install -e ".[locust,dev]"

# 1. start the demo checkout service (degrades as load grows)
python demo/app.py

# 2. run the guarded load test
locust -f locustfile.py --headless --host http://localhost:8080
```

Guard output while it runs:

```
[guard] users=25  reqs=312  err=0.00% p95=31ms  p99=40ms  ok
[guard] users=50  reqs=640  err=0.00% p95=88ms  p99=120ms ok
[guard] users=100 reqs=1190 err=3.10% p95=410ms p99=690ms BREACH: error rate 3.10% > 1.00%
[guard] STOPPING: error rate 3.10% > 1.00%
```

(Illustrative numbers; yours depend on the machine.)

## Profiles

```yaml
name: checkout-ramp
target_host: http://localhost:8080
allowed_hosts: [http://localhost:8080, https://checkout.staging.example.com]
max_users: 400
stages:
  - {users: 25,  spawn_rate: 5,  hold_s: 60}
  - {users: 100, spawn_rate: 10, hold_s: 90}
  - {users: 400, spawn_rate: 20, hold_s: 120}
slo:
  max_error_rate: 0.01
  max_p95_ms: 500
  max_p99_ms: 1200
  window_s: 30
  breaches_to_stop: 2   # ignore a single blip
```

Choose a profile with `LOAD_PROFILE=profiles/ci_smoke.yaml`.

## Tests

```bash
pytest -q
```

- `tests/test_slo_guard.py`: guard and profile logic with a fake clock
- `tests/test_integration.py`: ramps real HTTP load at the demo service (no Locust needed) and checks the guard stops before the heaviest stage

CI also runs a short real Locust test against the demo service and uploads `load-report.json` as a build artifact.

## Running against a real environment

Before pointing this at anything shared:

1. Add the host to `allowed_hosts` in a profile reviewed by the service owner.
2. Agree the SLO limits with the owning team; use their production SLO, not a guess.
3. Make sure services recognise `X-Synthetic-Test` (exclude from billing, analytics and fraud models; never touch real customer accounts).
4. Announce the window, watch dashboards during the run, and keep a way to stop it by hand (`Ctrl+C`).

## Layout

```
load_guardrails/   SLO guard and load profile (pure Python, tested)
locustfile.py      Locust users, step-ramp shape and guard wiring
profiles/          ramp + SLO definitions
demo/app.py        demo service that degrades under load
tests/             unit and integration tests
```

## License

MIT

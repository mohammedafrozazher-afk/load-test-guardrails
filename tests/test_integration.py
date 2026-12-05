"""End-to-end without Locust: ramp real HTTP load at the demo service and let the guard stop it."""

import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from demo.app import make_server
from load_guardrails import SLO, SLOGuard


def hit(url):
    start = time.perf_counter()
    try:
        req = urllib.request.Request(url, headers={"X-Synthetic-Test": "true"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            ok = resp.status == 200
    except (urllib.error.HTTPError, urllib.error.URLError):
        ok = False
    return (time.perf_counter() - start) * 1000, ok


def test_guard_stops_ramp_before_peak():
    server = make_server(port=0, host="127.0.0.1")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/api/checkout"

    guard = SLOGuard(SLO(max_error_rate=0.01, max_p95_ms=150, window_s=60, min_requests=30, breaches_to_stop=2))
    stopped_at = None
    try:
        for users in (2, 5, 10, 20, 40, 80):  # step ramp
            with ThreadPoolExecutor(max_workers=users) as pool:
                for latency, ok in pool.map(hit, [url] * users * 6):
                    guard.record(latency, ok)
            # the watcher checks on a timer; two checks per stage stand in for that here
            if any(guard.check().stop for _ in range(2)):
                stopped_at = users
                break
    finally:
        server.shutdown()

    assert stopped_at is not None, "guard should stop the test as the service degrades"
    assert stopped_at < 80, "guard should stop before the final, heaviest stage"
    assert guard.stopped_reason

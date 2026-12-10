"""Performance test (SDS 6.1): N concurrent clients scoring against a RUNNING server; reports end-to-end latency percentiles.
Usage: python tests/perf_load.py --url http://127.0.0.1:8000 --user officer1 --password '...' --concurrency 100 --requests 1000
Scoring uses ?save=false so no records are written. Server-side time is also reported (latency_ms in the response)."""
import argparse, json, statistics, time, concurrent.futures as cf
import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://127.0.0.1:8000"); ap.add_argument("--user", required=True); ap.add_argument("--password", required=True)
ap.add_argument("--concurrency", type=int, default=100); ap.add_argument("--requests", type=int, default=1000)
a = ap.parse_args()
B = {"person_age": 30, "person_income": 60000, "person_home_ownership": "RENT", "person_emp_length": 5, "loan_intent": "PERSONAL", "loan_grade": "B", "loan_amnt": 10000,
     "loan_int_rate": 11, "cb_person_default_on_file": "N", "cb_person_cred_hist_length": 4}
tok = httpx.post(a.url + "/api/login", json={"username": a.user, "password": a.password}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
client = httpx.Client(base_url=a.url, headers=H, timeout=60, limits=httpx.Limits(max_connections=a.concurrency))


def one(_):
    t = time.perf_counter()
    r = client.post("/api/predict?save=false", json=B)
    return r.status_code, (time.perf_counter() - t) * 1000, r.json().get("latency_ms") if r.status_code == 200 else None


for _ in range(20):
    one(0)
t0 = time.perf_counter()
with cf.ThreadPoolExecutor(a.concurrency) as ex:
    res = list(ex.map(one, range(a.requests)))
wall = time.perf_counter() - t0
ok = [r for r in res if r[0] == 200]
lat = sorted(r[1] for r in ok); srv = sorted(r[2] for r in ok)
pc = lambda v, p: v[min(len(v) - 1, int(len(v) * p))]
print(json.dumps({"concurrency": a.concurrency, "requests": a.requests, "ok": len(ok), "errors": len(res) - len(ok), "throughput_rps": round(len(ok) / wall, 1),
                  "end_to_end_ms": {"p50": round(pc(lat, .5), 1), "p95": round(pc(lat, .95), 1), "p99": round(pc(lat, .99), 1)},
                  "server_scoring_ms": {"p50": round(pc(srv, .5), 1), "p95": round(pc(srv, .95), 1)}, "meets_sds_p95_under_100ms": pc(lat, .95) < 100}, indent=2))

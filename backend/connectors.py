"""Data-provider connectors (SRS FR-02, SDS 3.2). No real credit-bureau or mobile-money access exists in this prototype
(Implementation Plan 1.2), so both providers are SIMULATED from a hash of the applicant reference and every response says so.
The values are NOT used by the model; they demonstrate the ingestion interface, the 'bureau unavailable, scoring with
available data' behaviour (FR-02) and the circuit breaker (SRS 3.3.5)."""
import hashlib, time, threading

UNAVAILABLE = "Credit bureau API unavailable — scoring with available data"


class Breaker:
    def __init__(self, threshold=3, reset_s=30):
        self.threshold, self.reset_s, self.fails, self.opened = threshold, reset_s, 0, 0.0
        self.lock = threading.Lock()

    def allow(self):
        with self.lock:
            if self.fails >= self.threshold and time.time() - self.opened < self.reset_s:
                return False
            if self.fails >= self.threshold:
                self.fails = self.threshold - 1      # half-open: allow one trial call
            return True

    def ok(self):
        with self.lock:
            self.fails = 0

    def fail(self):
        with self.lock:
            self.fails += 1
            if self.fails >= self.threshold:
                self.opened = time.time()


BREAKERS = {"credit_bureau": Breaker(), "mobile_money": Breaker()}


def _h(ref, salt):
    return int(hashlib.sha256(f"{salt}|{ref}".encode()).hexdigest()[:8], 16)


def _call(name, ref, down):
    if down:
        raise ConnectionError(f"{name} timeout")
    if name == "credit_bureau":
        n = _h(ref, "bureau")
        thin = n % 5 == 0
        return {"provider": "TransUnion Kenya (simulated)", "thin_file": thin, "bureau_score": None if thin else 450 + n % 400, "open_accounts": 0 if thin else n % 6}
    n = _h(ref, "mpesa")
    return {"provider": "M-Pesa (simulated)", "txn_per_month": 5 + n % 60, "avg_balance_ksh": 1000 + (n % 70) * 1000, "utility_streak_months": n % 36}


def fetch_sources(ref, bureau_outage=False):
    """Returns {'sources': [...], 'warnings': [...]} without ever failing the scoring request."""
    out = {"sources": [], "warnings": []}
    if not ref:
        return out
    for name in ("credit_bureau", "mobile_money"):
        br = BREAKERS[name]
        if not br.allow():
            out["warnings"].append(f"{UNAVAILABLE} (circuit open for {name.replace('_', ' ')})")
            continue
        try:
            d = _call(name, ref, bureau_outage and name == "credit_bureau")
            br.ok()
            out["sources"].append({"source": name, "simulated": True, "used_by_model": False, **d})
        except Exception:
            br.fail()
            out["warnings"].append(UNAVAILABLE if name == "credit_bureau" else "Mobile-money API unavailable — scoring with available data")
    return out

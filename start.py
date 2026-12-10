"""ACRIS one-command launcher. Works from any folder, including paths with spaces or brackets.

    python start.py            start the app (installs missing packages first)
    python start.py --demo     also create demo users and sample data (first run only)
    python start.py --quick    first run only: train a smaller model in under a minute (for trying the app out)
    python start.py --port 8080 --no-browser
"""
import argparse, importlib.util, os, socket, subprocess, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(ROOT, "backend")
REQ = os.path.join(ROOT, "requirements.txt")
CORE = {"fastapi": "fastapi", "uvicorn": "uvicorn", "jwt": "PyJWT", "pydantic": "pydantic", "pandas": "pandas", "numpy": "numpy", "scipy": "scipy",
        "sklearn": "scikit-learn", "imblearn": "imbalanced-learn", "xgboost": "xgboost", "lightgbm": "lightgbm", "shap": "shap",
        "cryptography": "cryptography", "reportlab": "reportlab"}


def say(msg=""):
    print(msg, flush=True)


def missing():
    return [pip for mod, pip in CORE.items() if importlib.util.find_spec(mod) is None]


def ensure_packages():
    miss = missing()
    if not miss:
        return
    say("Installing missing packages: " + ", ".join(miss) + "\n(this can take a few minutes the first time)")
    code = subprocess.call([sys.executable, "-m", "pip", "install", "-r", REQ])
    miss = missing()
    if code != 0 or miss:
        say("\nCould not install: " + ", ".join(miss or ["see the messages above"]))
        say("Try this in a terminal, then run start.py again:\n    " + sys.executable + " -m pip install -r \"" + REQ + "\"")
        sys.exit(1)


def free_port(start):
    for port in range(start, start + 20):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    say("No free port found between %d and %d. Close other programs or use --port." % (start, start + 19))
    sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description="Start ACRIS")
    ap.add_argument("--demo", action="store_true", help="create demo users and sample data before starting")
    ap.add_argument("--quick", action="store_true", help="train a smaller model (first run only)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    if sys.version_info < (3, 9):
        say("ACRIS needs Python 3.9 or newer. You have " + sys.version.split()[0])
        sys.exit(1)
    ensure_packages()

    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONWARNINGS="ignore", PYTHONUNBUFFERED="1")
    if a.quick:
        env["ACRIS_FAST"] = "1"
        env["ACRIS_MLFLOW"] = env.get("ACRIS_MLFLOW", "0")
    port = free_port(a.port)
    env["ACRIS_PORT"] = str(port)
    if a.no_browser:
        env["ACRIS_NO_BROWSER"] = "1"
    models = os.path.join(BACKEND, "models")
    first = not (os.path.isdir(models) and any(f.endswith(".pkl") for f in os.listdir(models)))

    say("=" * 60)
    say(" ACRIS - AI-Powered Credit Risk Intelligence System")
    say("=" * 60)
    if port != a.port:
        say(" Port %d is busy, using port %d instead." % (a.port, port))
    if first:
        say(" First start: training the models. " + ("Quick mode: about 1 minute." if a.quick else "This takes about 2 to 5 minutes."))
        say(" Please wait. Progress lines below show it is working.")
    say(" Open http://127.0.0.1:%d when it says the server is running." % port)
    say(" Login: admin / Admin@123 (you will choose a new password)")
    say(" Stop the app with Ctrl+C.")
    say("-" * 60)

    try:
        if a.demo:
            say("Creating demo users and sample data...")
            if subprocess.call([sys.executable, "seed_demo.py"], cwd=BACKEND, env=env) != 0:
                say("The demo data step failed (see the messages above). Starting without it.")
        subprocess.call([sys.executable, "main.py"], cwd=BACKEND, env=env)
    except KeyboardInterrupt:
        say("\nACRIS stopped.")


if __name__ == "__main__":
    main()

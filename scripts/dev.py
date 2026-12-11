"""Run the backend for a demo.

    python -m scripts.dev                # uses the database in .env
    python -m scripts.dev --private-db   # makes its own PostgreSQL in .devdb (needs requirements-dev.txt)

Add --demo for a presentation: a password-only sign-in button, simulated bedside readings,
simulated payments when there are no Razorpay test keys, and patient app sign-in codes shown on screen.
Add --lan to let a phone on the same Wi-Fi reach it (for the patient app in mobile/).
"""

import argparse
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PORT = 55433


def start_private_db() -> Path:
    import pgserver

    binaries = Path(pgserver.__file__).parent / "pginstall" / "bin"
    data = ROOT / ".devdb"
    if not (data / "PG_VERSION").exists():
        subprocess.run([binaries / "initdb", "-D", data, "-U", "postgres", "--auth=trust", "--encoding=utf8"],
                       check=True, stdout=subprocess.DEVNULL)
    if subprocess.run([binaries / "pg_ctl", "-D", data, "status"], stdout=subprocess.DEVNULL).returncode != 0:
        subprocess.run([binaries / "pg_ctl", "-D", data, "-o", f"-p {PORT} -h 127.0.0.1", "-l", data / "server.log",
                        "-w", "start"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return binaries


def use_private_db(name: str = "medilink") -> None:
    os.environ.update(MEDILINK_DB_NAME=name, MEDILINK_DB_HOST="127.0.0.1", MEDILINK_DB_PORT=str(PORT),
                      MEDILINK_DB_USER="postgres", MEDILINK_DB_PASSWORD="")
    import psycopg2

    conn = psycopg2.connect(dbname="postgres", host="127.0.0.1", port=PORT, user="postgres")
    conn.autocommit = True
    with conn.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
        if not cursor.fetchone():
            cursor.execute(f'CREATE DATABASE "{name}"')
    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--private-db", action="store_true")
    parser.add_argument("--demo", "--demo-login", dest="demo", action="store_true")
    parser.add_argument("--lan", action="store_true", help="listen on every network, not only this computer")
    args = parser.parse_args()
    with socket.socket() as probe:          # a second start must not stop the first one's database
        if probe.connect_ex(("127.0.0.1", 8000)) == 0:
            sys.exit("MediLink (or something else) already runs on port 8000. Stop it first.")
    binaries = None
    if args.private_db:
        binaries = start_private_db()
        use_private_db()
    if args.demo:
        os.environ["MEDILINK_DEMO_LOGIN"] = os.environ["MEDILINK_DEMO_PAYMENTS"] = "1"
    try:
        subprocess.run([sys.executable, "-m", "scripts.init_db"], cwd=ROOT, check=True)
        import uvicorn

        uvicorn.run("backend.main:app", host="0.0.0.0" if args.lan else "127.0.0.1", port=8000)
    finally:
        if binaries:
            subprocess.run([binaries / "pg_ctl", "-D", ROOT / ".devdb", "-m", "fast", "stop"], stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()

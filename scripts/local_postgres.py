"""Run a private PostgreSQL server for this project, without a service or Docker.

Everything it writes stays in .postgres/ inside the project. The server only accepts connections
from this computer.

    python scripts/local_postgres.py init --bin D:/tools/pgsql-18/bin
    python scripts/local_postgres.py start | stop | status
"""

import argparse
import os
import secrets
import subprocess
from pathlib import Path

HOME = Path(__file__).resolve().parents[1] / ".postgres"
DATA = HOME / "data"
PASSFILE = HOME / "pgpass.conf"
BIN_FILE = HOME / "bin.txt"
PORT = 54329
SETTINGS = f"""
listen_addresses = 'localhost'
port = {PORT}
max_connections = 20
shared_buffers = 128MB
work_mem = 16MB
maintenance_work_mem = 64MB
"""


def run(program: str, *args: str, check: bool = True) -> int:
    executable = Path(BIN_FILE.read_text(encoding="utf-8")) / program
    env = os.environ | {"PGPASSFILE": str(PASSFILE)}
    return subprocess.run([str(executable), *args], env=env, check=check).returncode


def init(bin_dir: Path) -> None:
    if DATA.exists():
        raise SystemExit(f"{DATA} already exists")
    HOME.mkdir(exist_ok=True)
    BIN_FILE.write_text(str(bin_dir.resolve()), encoding="utf-8")
    password = secrets.token_urlsafe(24)
    PASSFILE.touch(mode=0o600)
    PASSFILE.write_text(f"localhost:{PORT}:*:segmentiq:{password}\n", encoding="utf-8")
    password_file = HOME / "initdb-password.txt"
    password_file.touch(mode=0o600)
    try:
        password_file.write_text(password, encoding="utf-8")
        run(
            "initdb",
            f"--pgdata={DATA}",
            "--username=segmentiq",
            f"--pwfile={password_file}",
            "--auth=scram-sha-256",
            "--encoding=UTF8",
            "--locale=C",
        )
    finally:
        password_file.unlink()
    with (DATA / "postgresql.conf").open("a", encoding="utf-8") as file:
        file.write(SETTINGS)
    start()
    run("createdb", "--host=localhost", f"--port={PORT}", "--username=segmentiq", "segmentiq")
    print("Set this before using the database:")
    print(f"DATABASE_URL={database_url()}")


def database_url() -> str:
    return f"postgresql://segmentiq@localhost:{PORT}/segmentiq?passfile={PASSFILE.as_posix()}"


def start() -> None:
    run("pg_ctl", "start", "-w", f"--pgdata={DATA}", f"--log={HOME / 'server.log'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["init", "start", "stop", "status", "url"])
    parser.add_argument("--bin", type=Path, help="folder with initdb and pg_ctl (init only)")
    args = parser.parse_args()
    if args.action == "init":
        if not args.bin:
            parser.error("init needs --bin")
        init(args.bin)
    elif not DATA.exists():
        parser.error("run init first")
    elif args.action == "start":
        start()
    elif args.action == "stop":
        run("pg_ctl", "stop", "-w", "--mode=fast", f"--pgdata={DATA}")
    elif args.action == "status":
        raise SystemExit(run("pg_ctl", "status", f"--pgdata={DATA}", check=False))
    else:
        print(database_url())


if __name__ == "__main__":
    main()

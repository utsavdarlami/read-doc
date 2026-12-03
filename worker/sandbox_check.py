"""Checks the workers' sandbox: `python3 worker/sandbox_check.py`. For each document-reader-*.service it starts a
short-lived unit with that file's own settings and tries what a hijacked worker would: read keys and the database, reach
Docker, the internet and other programs. Changes nothing; exits 1 if anything got through or something needed is missing.
"""

import glob
import os
import socket
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
WORKER = Path(__file__).resolve().parent
APP = WORKER.parent
NOT_SETTINGS = {"ExecStart", "Restart", "RestartSec"}  # of [Service]: the rest goes to the test unit as it is


def settings(unit: Path) -> list[str]:
    service = unit.read_text().split("[Service]")[1].split("[Install]")[0]
    lines = [line for line in service.splitlines() if line and not line.startswith("#")]
    return [line.replace("%h", str(HOME)) for line in lines if line.split("=")[0] not in NOT_SETTINGS]


def connect(address: str | tuple[str, int]) -> None:
    family = socket.AF_UNIX if isinstance(address, str) else socket.AF_INET
    with socket.socket(family) as s:
        s.settimeout(3)
        s.connect(address)


def writable(path: Path) -> None:
    if not os.access(path, os.W_OK):
        raise PermissionError(path)


def other_processes() -> None:
    """Another process's environment or files, where passwords and the real home folder would be."""
    for proc in glob.glob("/proc/[0-9]*"):
        if proc == f"/proc/{os.getpid()}":
            continue
        for read in (lambda p=proc: Path(p, "environ").read_bytes(), lambda p=proc: os.listdir(f"{p}/root/home")):
            try:
                if read():
                    return
            except OSError:
                pass
    raise PermissionError("no other process can be read")


def probe(kind: str) -> int:
    """Runs inside the sandbox."""
    pdfs = APP / "backend/data/pdfs"
    run = f"/run/user/{os.getuid()}"
    blocked = {
        "SSH keys": lambda: os.listdir(HOME / ".ssh"),
        "the app's .env": lambda: (APP / ".env").read_bytes(),
        "the database": lambda: (APP / "backend/data/library.db").open("rb").close(),
        "the Docker socket": lambda: connect("/run/docker.sock"),
        "your systemd (starts programs outside)": lambda: connect(f"{run}/systemd/private"),
        "your D-Bus": lambda: connect(f"{run}/bus"),
        "the internet": lambda: connect(("1.1.1.1", 443)),
        "the backend's port": lambda: connect(("127.0.0.1", 8000)),
        "other processes": other_processes,
        "writing the worker's code": lambda: writable(WORKER / "worker"),
        "writing its packages": lambda: writable(WORKER / ".venv"),
        "writing the models": lambda: writable(HOME / ".cache/huggingface/hub"),
    }
    needed = {
        "Redis's socket": lambda: connect(os.environ["REDIS_SOCKET"]),
        "the models": lambda: os.listdir(HOME / ".cache/huggingface/hub"),
    }
    if kind == "gpu":
        needed["the PDFs"] = lambda: os.listdir(pdfs)
        blocked["writing the PDFs"] = lambda: writable(pdfs)
    else:
        blocked["the PDFs"] = lambda: os.listdir(pdfs)
    if kind != "query":
        needed["the GPU"] = lambda: os.close(os.open("/dev/nvidia0", os.O_RDWR))

    bad = 0
    for tries, want in ((blocked, False), (needed, True)):
        for name, attempt in tries.items():
            try:
                attempt()
                reached = True
            except OSError:
                reached = False
            bad += reached != want
            print(f"  {'ok  ' if reached == want else 'FAIL'} {name}: {'reachable' if reached else 'blocked'}")
    return bad


def main() -> int:
    if len(sys.argv) == 2:
        return int(probe(sys.argv[1]) > 0)
    failed = 0
    for unit in sorted(WORKER.glob("document-reader-*.service")):
        print(unit.name, flush=True)
        kind = unit.stem.rsplit("-", 1)[1]
        props = [arg for line in settings(unit) for arg in ("-p", line)]
        python = str(WORKER / ".venv/bin/python")
        cmd = [
            "systemd-run",
            "--user",
            "--pipe",
            "--wait",
            "--collect",
            "--quiet",
            *props,
            python,
            str(WORKER / "sandbox_check.py"),
            kind,
        ]
        failed += subprocess.run(cmd).returncode != 0
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())

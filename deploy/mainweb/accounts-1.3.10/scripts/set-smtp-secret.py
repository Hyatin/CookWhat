#!/usr/bin/env python3
"""Set the Hyatin production Brevo SMTP key without echoing or logging it.

The key is read interactively (hidden, no echo) or from stdin when --stdin is
passed (e.g. `read -rsp ... | python3 set-smtp-secret.py --stdin`), so it is
never stored in shell history, command arguments, git or logs.
"""
import argparse
import getpass
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ENV_FILE = Path("/opt/mainweb/cookwhat-1.3.0-752085c-562cb6aa4082/.env.local")
FIXED = {
    "SMTP_HOST": "smtp-relay.brevo.com",
    "SMTP_PORT": "587",
    "SMTP_USERNAME": "c95933001@smtp-brevo.com",
    "MAIL_FROM": "noreply@hyatin.com",
    "MAIL_FROM_NAME": "Hyatin",
    "SITE_AUTH_ALLOW_SIGNUP": "1",
}


def read_key(stdin: bool) -> str:
    if stdin:
        key = sys.stdin.read()
    else:
        key = getpass.getpass("Brevo SMTP Key (hidden): ")
    key = key.strip()
    if not (16 <= len(key) <= 200) or any(ord(c) < 33 or ord(c) > 126 for c in key):
        raise SystemExit("Invalid SMTP key format (expected printable non-space characters)")
    return key


def write_env(path: Path, key: str) -> None:
    if not path.is_file():
        raise SystemExit(f"Environment file not found: {path}")
    values: dict[str, str] = {}
    order: list[str] = []
    for raw in path.read_text().splitlines():
        if "=" in raw and not raw.lstrip().startswith("#"):
            k, v = raw.split("=", 1)
            values[k] = v
            order.append(k)
    values.update(FIXED)
    values["SMTP_PASSWORD"] = key
    for k in values:
        if k not in order:
            order.append(k)
    text = "\n".join(f"{k}={values[k]}" for k in order if k in values) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".env-", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stdin", action="store_true", help="read the key from stdin instead of a hidden prompt")
    parser.add_argument("--env-file", type=Path, default=ENV_FILE, help=argparse.SUPPRESS)
    parser.add_argument("--no-restart", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    key = read_key(args.stdin)
    write_env(args.env_file, key)
    print(f"SMTP_PASSWORD written ({len(key)} chars) to {args.env_file}; SITE_AUTH_ALLOW_SIGNUP=1")
    if args.no_restart or args.env_file != ENV_FILE:
        return
    probe = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "restart", "mainweb.service"],
                           capture_output=True, text=True)
    if probe.returncode != 0:
        print("Could not restart mainweb.service automatically; run: sudo systemctl restart mainweb.service")
        return
    try:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:8000/cook/api/v1/health", timeout=5) as response:
            print("mainweb.service restarted; /cook health:", response.status)
    except Exception:
        print("mainweb.service restarted; health check did not answer yet")


if __name__ == "__main__":
    main()

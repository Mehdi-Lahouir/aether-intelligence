"""Create first-run credentials in the working directory without printing secrets."""
import os
import secrets
from pathlib import Path

KEYS = ("POSTGRES_PASSWORD", "APP_PASSWORD", "WORKER_PASSWORD",
        "MINIO_ROOT_PASSWORD", "RABBITMQ_DEFAULT_PASS", "GRAFANA_PASSWORD")

if __name__ == "__main__":
    os.umask(0o077)
    try:
        with Path(".env").open("x", encoding="ascii") as output:
            for key in KEYS:
                output.write(f"{key}={secrets.token_hex(24)}\n")
    except FileExistsError:
        print("Existing .env left unchanged.")
    else:
        print("Created .env. Keep it private and retain it with your Docker volumes.")

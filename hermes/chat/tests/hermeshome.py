import json
import os
import signal
import sqlite3
import subprocess
import sys
import time

from support import plugin_dir

WAIT = 120


def settings(model, name, channels=("puppetroid-invented",)):
    return {
        "model": {
            "provider": "custom",
            "default": name,
            "base_url": f"{model.url}/v1",
            "api_key": "invented-key",
            "context_length": 131072,
        },
        "models_dev": {"url": f"{model.url}/models-dev"},
        "model_catalog": {"enabled": False},
        "plugins": {"enabled": list(channels), "auto_update_check_hours": 0},
    }


def profile(where, config, env, channels=("puppetroid-invented",)):
    for channel in channels:
        plugin_dir(channel, where / "plugins")
    (where / "config.yaml").write_text(json.dumps(config))
    (where / ".env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))


def handled(seq, last, generation):
    if not seq.exists():
        return False
    saved, saved_generation = seq.read_text().split()
    return saved_generation == generation and int(saved) >= last


def sessions(where):
    db = sqlite3.connect(where / "state.db")
    try:
        return [row[0] for row in db.execute("SELECT model FROM sessions")]
    finally:
        db.close()


def run_gateway(home, default, done, cleanup):
    # The proxy that nothing listens on keeps a gateway outside a sandbox off the network.
    env = os.environ | {
        "HOME": str(home),
        "HERMES_HOME": str(default),
        "HERMES_GATEWAY_NO_SUPERVISE": "1",
        "NO_PROXY": "127.0.0.1",
        "ALL_PROXY": "http://127.0.0.1:9",
    }
    command = [sys.executable, "-m", "hermes_cli.main", "gateway", "run"]
    with (home / "gateway.log").open("wb") as log:
        gateway = subprocess.Popen(command, env=env, stdout=log, stderr=log)
        cleanup(gateway.kill)
        try:
            deadline = time.monotonic() + WAIT
            while not done():
                if gateway.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError((home / "gateway.log").read_text()[-4000:])
                time.sleep(0.1)
        finally:
            gateway.send_signal(signal.SIGTERM)
            gateway.wait(WAIT)

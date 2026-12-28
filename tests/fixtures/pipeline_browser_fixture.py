"""Manual isolated desktop HTTP fixture for pipeline-tracking-runtime.mjs; never dispatches run_all.py."""
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from prii_desktop import DesktopConfig
from prii_desktop import launchpad
from prii_desktop.appserver import make_desktop_app
from desktop import config

mode, port, out = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3])
os.environ[config.DATA_ENV_VAR] = str(out / mode / "workspace")
os.environ.pop("SPIDERWEB_WRITE_TOKEN", None)
os.environ.pop("SPIDERWEB_VIZ_ENABLED", None)
spec = launchpad.launchpad_spec(DesktopConfig.from_module(config))
session = launchpad.build_session(spec, mode=mode, start_route="/", options={})
query = launchpad.apply_session(spec, session)
from server.backend import main
import subprocess

events = out / f"{mode}-dispatch.jsonl"

class Worker:
    def __init__(self, cmd, **kwargs):
        self.stdout = io.StringIO("authorized fixture worker\n")
        self.stderr = io.StringIO("")
        self.code = 0
        assert "SPIDERWEB_WRITE_TOKEN" not in kwargs.get("env", {})
        with events.open("a") as stream:
            stream.write(json.dumps({"fixture_dispatch": Path(cmd[1]).name}) + "\n")
    def wait(self, timeout=None):
        return self.code
    def poll(self):
        return self.code
    def terminate(self):
        self.code = -15

# Seed a completely synthetic known job to test Guest read admission.
class KnownWorker:
    stdout = io.StringIO("harmless fixture log\n")
    def poll(self): return 0
    def wait(self, timeout=None): return 0
    def terminate(self): pass

known = KnownWorker()
main._jobs["fixture-job"] = main.PipelineJob(known)
main.subprocess = SimpleNamespace(Popen=Worker, PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT, TimeoutExpired=subprocess.TimeoutExpired)
app = make_desktop_app(DesktopConfig.from_module(config))
url = launchpad.session_url(f"http://127.0.0.1:{port}", "/", query)
# Credential stays in private tmp file for local browser handoff, never in proof.
launch_file = out / f"{mode}-launch.txt"
fd = os.open(launch_file, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as f:
    f.write(url)
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)

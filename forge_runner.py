"""Run submitted Python in an isolated local Linux container."""
import json
import os
import shutil
import subprocess
from uuid import uuid4

from forge import Outcome, stdin_for

IMAGE = "python:3.12-slim"
# Only this wrapper and a JSON payload are passed to the container. No host files are mounted.
WRAPPER = """
import ctypes, json, resource, subprocess, sys, tempfile

if ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) != 0:  # PR_SET_DUMPABLE
    raise RuntimeError("Cannot protect runner process")

payload = json.load(sys.stdin)
limit = 16384
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
status, output = "runtime error", ""
with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
    stdin.write(payload["input"].encode())
    stdin.seek(0)
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    try:
        result = subprocess.run([sys.executable, "-I", "-B", "-c", payload["source"]],
                                stdin=stdin, stdout=stdout, stderr=stderr,
                                env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"}, timeout=2)
        if max(stdout.tell(), stderr.tell()) >= limit:
            status = "output limit"
        elif result.returncode != 0:
            stderr.seek(0)
            output = stderr.read(1024).decode(errors="replace")
        else:
            stdout.seek(0)
            status, output = "ok", stdout.read().decode(errors="replace")
    except subprocess.TimeoutExpired:
        status = "timeout"
print(json.dumps([status, output]))
"""


class DockerUnavailable(ValueError):
    pass


class DockerRunner:
    def __init__(self, programs):
        docker = shutil.which("docker")
        if not docker:
            raise DockerUnavailable("Custom Python requires a local Docker engine. The bundled example runs without Docker.")
        host = "npipe:////./pipe/dockerDesktopLinuxEngine" if os.name == "nt" else "unix:///var/run/docker.sock"
        self.base = [docker, "--host", host]
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DOCKER_")}
        self.options = {"env": self.env, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        self.programs = programs
        try:
            status = subprocess.run([*self.base, "image", "inspect", IMAGE], stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=5, **self.options)
        except (OSError, subprocess.TimeoutExpired):
            status = None
        if status is None or status.returncode != 0:
            raise DockerUnavailable(f"Start local Docker with Linux containers and run docker pull {IMAGE} once.")

    def __call__(self, name, values):
        return self.run_source(self.programs[name], stdin_for(values))

    def run_source(self, source, input_text):
        container = f"relay-forge-{uuid4().hex}"
        command = [*self.base, "run", "--rm", "--pull", "never", "-i", "--name", container,
                   "--network", "none", "--read-only", "--cap-drop", "ALL",
                   "--security-opt", "no-new-privileges", "--user", "65534:65534",
                   "--pids-limit", "16", "--memory", "128m", "--memory-swap", "128m", "--cpus", "1",
                   "--log-driver", "none", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=4m",
                   "--entrypoint", "/usr/local/bin/python", IMAGE, "-I", "-B", "-c", WRAPPER]
        payload = json.dumps({"source": source, "input": input_text}).encode()
        try:
            response = subprocess.run(command, input=payload, capture_output=True, timeout=12, **self.options)
            if response.returncode != 0:
                raise DockerUnavailable("The isolated Python container could not finish. Check the local Docker engine.")
            status, output = json.loads(response.stdout)
            if status not in {"ok", "runtime error", "timeout", "output limit"} or not isinstance(output, str):
                raise ValueError("Invalid runner result")
        except subprocess.TimeoutExpired:
            try:
                subprocess.run([*self.base, "rm", "-f", container], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=5, **self.options)
            except (OSError, subprocess.TimeoutExpired):
                pass
            raise DockerUnavailable("The Docker runner stopped responding before producing a verdict.") from None
        except DockerUnavailable:
            raise
        except (OSError, ValueError, TypeError):
            raise DockerUnavailable("The isolated Python runner returned no usable result.") from None
        return Outcome(status, output)

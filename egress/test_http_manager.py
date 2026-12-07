"""Actual manager HTTP lifecycle on disposable CI runner only."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
MANAGER = "/usr/local/sbin/alexa-egress-manager"
ENV = Path("/etc/alexa-egress-manager/.env")
NETWORK = "alexa-mcp-ingress"
GATEWAY = "alexa-ci-gateway"
PROJECT = "label=com.docker.compose.project=alexa-egress"

def run(args, check=True, timeout=90):
    return subprocess.run(args, text=True, capture_output=True,
                          check=check, timeout=timeout)

def clean():
    assert not run(DOCKER + ["ps", "-aq", "--filter", PROJECT]).stdout.strip()
    assert not run(DOCKER + ["network", "ls", "-q", "--filter", PROJECT]).stdout.strip()
    assert run(["nft", "list", "table", "inet", "alexa_guard"], check=False).returncode

def main():
    if os.geteuid() != 0 or len(sys.argv) != 2:
        raise SystemExit("Disposable root CI runner only")
    clean()
    assert run(DOCKER + ["network", "inspect", NETWORK], check=False).returncode
    assert run(DOCKER + ["container", "inspect", GATEWAY], check=False).returncode
    original = ENV.read_text()
    created_network = created_gateway = False
    proc = None
    try:
        run(DOCKER + ["network", "create", "--internal", "--ipv6=false",
            "--subnet", "172.31.240.32/28",
            "--opt", "com.docker.network.bridge.name=br-alexa-mcp",
            "--opt", "com.docker.network.bridge.gateway_mode_ipv4=isolated", NETWORK])
        created_network = True
        run(DOCKER + ["run", "-d", "--name", GATEWAY, "--network", NETWORK,
            "--ip", "172.31.240.35", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "1000:1000",
            "--entrypoint", "/bin/sleep", sys.argv[1], "infinity"])
        created_gateway = True
        ENV.write_text(original + "\nALEXA_HTTP_INGRESS_SUBNET=172.31.240.32/28\n"
            "ALEXA_HTTP_APP_IP=172.31.240.34\nALEXA_HTTP_GATEWAY_IP=172.31.240.35\n"
            "ALEXA_HTTP_GATEWAY_CONTAINER=" + GATEWAY + "\n"
            "ALEXA_HTTP_TOKEN_FILE=/not-used-in-synthetic-check\n")
        result = run([MANAGER, "check", "--http"], check=False, timeout=150)
        print(result.stderr, end="", flush=True)
        assert result.returncode == 0
        assert "HTTP_BACKEND_READY: PASS" in result.stderr
        assert "EGRESS_CLEANUP: PASS" in result.stderr
        clean()
        print("HTTP_MANAGER_CHECK: PASS", flush=True)
        with tempfile.TemporaryFile() as logs:
            proc = subprocess.Popen([MANAGER, "check", "--http", "--lifecycle", "http"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=logs)
            try:
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    data = os.pread(logs.fileno(), 65536, 0)
                    if b"Guarded HTTP session started" in data:
                        break
                    if proc.poll() is not None:
                        raise RuntimeError("HTTP manager exited during setup")
                    time.sleep(0.1)
                else:
                    raise RuntimeError("HTTP manager startup timeout")
                proxy = run(DOCKER + ["ps", "-q", "--filter", PROJECT,
                    "--filter", "label=com.docker.compose.service=AlexaEgress"]).stdout.strip()
                assert len(proxy.splitlines()) == 1
                run(DOCKER + ["stop", "--time", "2", proxy])
                assert proc.wait(timeout=65) == 1
                data = os.pread(logs.fileno(), 65536, 0)
                assert b"EGRESS_PROXY_EXITED" in data
                assert b"EGRESS_CLEANUP: PASS" in data
                clean()
                print("HTTP_MANAGER_PROXY_FAILURE: PASS", flush=True)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=65)
                print(os.pread(logs.fileno(), 65536, 0).decode(errors="replace"), end="")
        assert run(DOCKER + ["inspect", "--format", "{{.State.Running}}", GATEWAY]).stdout.strip() == "true"
        print("HTTP_MANAGER_GATEWAY_PRESERVED: PASS", flush=True)
    finally:
        ENV.write_text(original)
        if created_gateway:
            run(DOCKER + ["rm", "-f", GATEWAY])
        if created_network:
            run(DOCKER + ["network", "rm", NETWORK])
        clean()

if __name__ == "__main__":
    main()

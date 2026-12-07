"""Disposable-runner integration test for guarded HTTP ingress.

No real gateway, credentials, account calls or production-host use.
Exercise the actual candidate and nftables, not just generated strings.
"""
import json
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
import tempfile
import time

# -I deliberately removes the script directory; CI staging is root-controlled.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from policy import INGRESS_BR, TABLE, host_policy, namespace_policy

DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
NETWORK = "alexa-egress-ci-ingress"
NAMES = ("alexa-egress-ci-http-app", "alexa-egress-ci-http-gateway",
         "alexa-egress-ci-http-other")
V = dict(private="172.31.240.0/28", outbound="172.31.240.16/28",
         app="172.31.240.2", proxy="172.31.240.3", ext="172.31.240.18",
         gateway="172.31.240.17", ingress="172.31.240.32/28",
         ingress_app="172.31.240.34", ingress_gateway="172.31.240.35",
         uplink="eth0")
OTHER = "172.31.240.36"
HOST = "alexa-mcp:3001"


def run(args, data=None, check=True, timeout=30):
    return subprocess.run(args, input=data, text=True, capture_output=True,
                          check=check, timeout=timeout)


def assert_clean():
    for name in NAMES:
        assert run(DOCKER + ["container", "inspect", name], check=False).returncode
    assert run(DOCKER + ["network", "inspect", NETWORK], check=False).returncode
    assert run(["nft", "list", "table", "inet", TABLE], check=False).returncode
    links = json.loads(run(["ip", "-j", "link", "show"]).stdout)
    assert not any(x["ifname"] == INGRESS_BR for x in links)


def netcmd(pid, args):
    return ["nsenter", "--target", str(pid), "--net", *args]


def install_policy(policy, prefix=()):
    run([*prefix, "nft", "-c", "-f", "-"], policy)
    run([*prefix, "nft", "-f", "-"], policy)


def start_peer(name, address, image, extra=()):
    return run(DOCKER + ["run", "-d", "--name", name,
                        "--network", NETWORK, "--ip", address,
                        "--read-only", "--cap-drop", "ALL",
                        "--security-opt", "no-new-privileges:true",
                        "--user", "1000:1000", "--entrypoint", "/bin/sleep",
                        *extra, image, "infinity"]).stdout.strip()


def pid(cid):
    p = int(run(DOCKER + ["inspect", "--format", "{{.State.Pid}}", cid]).stdout)
    assert p > 1
    assert os.stat(f"/proc/{p}/ns/net").st_ino != os.stat("/proc/self/ns/net").st_ino
    return p


CLIENT = r"""
import http.client, json, sys
address, mode = sys.argv[1:]
token = sys.stdin.read().strip()
headers = {"Host": "alexa-mcp:3001", "Content-Type": "application/json",
           "Accept": "application/json, text/event-stream"}
if mode != "missing":
    headers["Authorization"] = "Bearer " + token
payload = {"jsonrpc":"2.0","id":1,"method":"initialize","params":{
    "protocolVersion":"2025-03-26","capabilities":{},
    "clientInfo":{"name":"offline-egress-test","version":"1"}}}
c = http.client.HTTPConnection(address, 3001, timeout=3)
try:
    c.request("POST", "/mcp", json.dumps(payload), headers)
    r = c.getresponse()
    body = r.read(65536)
    if mode == "missing":
        assert r.status == 401
    else:
        assert r.status == 200
        obj = json.loads(body)
        assert obj["id"] == 1
        assert obj["result"]["serverInfo"]["version"] == "1.1.0-rc.1"
        assert obj["result"]["serverInfo"]["name"] == "alexa-mcp"
    print("PASS")
finally:
    c.close()
"""
CONNECT = r"""
import errno, socket, sys
try:
    with socket.create_connection((sys.argv[1], 3001), timeout=3):
        print("CONNECTED")
except TimeoutError:
    print("BLOCKED")
except OSError as e:
    if e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
        print("BLOCKED")
    else:
        raise
"""
LISTENER = r"""
import socket, sys
with socket.socket() as s:
    s.bind((sys.argv[1], 3001))
    s.listen(4)
    print("READY", flush=True)
    while True:
        c, _ = s.accept()
        c.close()
"""


def connect_from(p, address, expected):
    value = run(netcmd(p, [sys.executable, "-I", "-B", "-c", CONNECT, address]),
                timeout=8).stdout.strip()
    assert value == expected


def main():
    if os.geteuid() != 0 or len(sys.argv) != 2:
        raise SystemExit("Disposable root CI runner and reviewed image required")
    image = sys.argv[1]
    assert_clean()
    V["uplink"] = json.loads(run(["ip", "-j", "-4", "route", "get", "1.1.1.1"]).stdout)[0]["dev"]
    # No overlap with host routes or existing Docker networks.
    import ipaddress
    net = ipaddress.IPv4Network(V["ingress"])
    for route in json.loads(run(["ip", "-j", "-4", "route", "show", "table", "all"]).stdout):
        dst = route.get("dst", "default")
        if dst != "default":
            assert not net.overlaps(ipaddress.IPv4Network(dst, strict=False))
    ids = run(DOCKER + ["network", "ls", "-q"]).stdout.split()
    if ids:
        for n in json.loads(run(DOCKER + ["network", "inspect", *ids]).stdout):
            for cfg in n.get("IPAM", {}).get("Config") or []:
                subnet = cfg.get("Subnet")
                if subnet and ipaddress.ip_network(subnet).version == 4:
                    assert not net.overlaps(ipaddress.IPv4Network(subnet))
    guard = False
    network = False
    http = listener = None
    containers = []
    with tempfile.TemporaryDirectory(prefix="alexa-http-ci-") as tmp:
        token = secrets.token_hex(32)
        path = Path(tmp) / "token"
        path.write_text(token)
        os.chown(path, 1000, 1000)
        path.chmod(0o600)
        try:
            install_policy(host_policy(V))
            guard = True
            run(DOCKER + ["network", "create", "--internal", "--subnet", V["ingress"],
                          "--ipv6=false", "--opt", "com.docker.network.bridge.name=" + INGRESS_BR,
                          "--opt", "com.docker.network.bridge.gateway_mode_ipv4=isolated", NETWORK])
            network = True
            app = start_peer(NAMES[0], V["ingress_app"], image, [
                "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=32m",
                "-e", "ALEXA_MCP_ALLOW_WRITE=0",
                "-e", "ALEXA_MCP_TRANSPORT=streamable-http",
                "-e", "ALEXA_MCP_HTTP_HOST=0.0.0.0",
                "-e", "ALEXA_MCP_HTTP_PORT=3001",
                "-e", "ALEXA_MCP_HTTP_ALLOWED_HOSTS=" + HOST,
                "-e", "ALEXA_MCP_HTTP_TOKEN_FILE=/run/alexa-mcp-http-token",
                "--mount", "type=bind,source=" + str(path) + ",target=/run/alexa-mcp-http-token,readonly"])
            containers.append(app)
            gw = start_peer(NAMES[1], V["ingress_gateway"], image)
            containers.append(gw)
            other = start_peer(NAMES[2], OTHER, image)
            containers.append(other)
            ap, gp, op = map(pid, (app, gw, other))
            assert len({os.stat(f"/proc/{p}/ns/net").st_ino for p in (ap,gp,op)}) == 3
            # Start the real app only after default-deny rules are installed.
            install_policy(namespace_policy(V), netcmd(ap, []))
            http = subprocess.Popen(DOCKER + ["exec", app, "node", "dist/index.js"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
            # Bounded readiness check, no upstream call.
            for _ in range(20):
                assert http.poll() is None
                check = run(netcmd(gp, [sys.executable, "-I", "-B", "-c", CLIENT,
                                        V["ingress_app"], "missing"]), data="", check=False, timeout=8)
                if check.returncode == 0 and check.stdout.strip() == "PASS":
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError("HTTP ingress readiness or backend authentication failed")
            check = run(netcmd(gp, [sys.executable, "-I", "-B", "-c", CLIENT,
                                    V["ingress_app"], "authorized"]), data=token, timeout=8)
            assert check.stdout.strip() == "PASS"
            print("HTTP_AUTHENTICATED_INGRESS: PASS", flush=True)
            print("HTTP_MISSING_TOKEN_DENIED: PASS", flush=True)
            connect_from(op, V["ingress_app"], "BLOCKED")
            print("HTTP_OTHER_PEER_DENIED: PASS", flush=True)
            listener = subprocess.Popen(netcmd(gp, [sys.executable, "-I", "-B", "-c",
                                                    LISTENER, V["ingress_gateway"]]),
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            assert select.select([listener.stdout], [], [], 5)[0]
            assert listener.stdout.readline() == b"READY\n"
            connect_from(gp, V["ingress_gateway"], "CONNECTED")
            connect_from(ap, V["ingress_gateway"], "BLOCKED")
            print("HTTP_REVERSE_CONNECTION_DENIED: PASS", flush=True)
        finally:
            if listener is not None:
                listener.terminate()
                listener.wait(timeout=5)
            # Remove exact synthetic containers before removing guards.
            for name in NAMES:
                if run(DOCKER + ["container", "inspect", name], check=False).returncode == 0:
                    run(DOCKER + ["rm", "-f", name])
            if http is not None:
                http.wait(timeout=10)
            if network:
                run(DOCKER + ["network", "rm", NETWORK])
            for name in NAMES:
                assert run(DOCKER + ["container", "inspect", name], check=False).returncode
            assert run(DOCKER + ["network", "inspect", NETWORK], check=False).returncode
            if guard:
                run(["nft", "delete", "table", "inet", TABLE])
            assert_clean()
            print("HTTP_INGRESS_CLEANUP: PASS", flush=True)


if __name__ == "__main__":
    main()

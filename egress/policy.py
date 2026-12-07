"""Pure policy generation for the guarded Linux deployment."""
import ipaddress
import re

TABLE = "alexa_guard"
PRIVATE_BR = "br-alexa-priv"
OUTBOUND_BR = "br-alexa-egress"
INGRESS_BR = "br-alexa-mcp"
DNS = ("1.1.1.1", "1.0.0.1")
# Deliberately conservative; public globally routed IPv4 only.
BLOCKED = (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24",
    "192.0.2.0/24", "192.88.99.0/24", "192.168.0.0/16",
    "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/4", "240.0.0.0/4",
)
DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z")
IFACE = re.compile(r"[a-zA-Z0-9_.-]{1,15}\Z")

def validate_networks(values):
    private = ipaddress.IPv4Network(values["private"])
    outbound = ipaddress.IPv4Network(values["outbound"])
    if private.overlaps(outbound) or any(
        not any(n.subnet_of(ipaddress.IPv4Network(r)) for r in
                ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
        for n in (private, outbound)
    ):
        raise ValueError("Networks must be disjoint RFC1918 IPv4 subnets")
    app, proxy, ext, gw = [ipaddress.IPv4Address(values[k])
                           for k in ("app", "proxy", "ext", "gateway")]
    if len({app, proxy, ext, gw}) != 4:
        raise ValueError("Duplicate address")
    for addr, net in ((app, private), (proxy, private), (ext, outbound), (gw, outbound)):
        if addr not in net or addr in (net.network_address, net.broadcast_address):
            raise ValueError("Invalid container address")
    if not IFACE.fullmatch(values["uplink"]) or values["uplink"] in (
        PRIVATE_BR, OUTBOUND_BR, INGRESS_BR, "lo"
    ):
        raise ValueError("Invalid uplink")
    result = {**values, "private": str(private), "outbound": str(outbound),
              "app": str(app), "proxy": str(proxy), "ext": str(ext), "gateway": str(gw)}
    ingress_keys = {"ingress", "ingress_app", "ingress_gateway"}
    present = ingress_keys.intersection(values)
    if present:
        if present != ingress_keys:
            raise ValueError("Incomplete HTTP ingress settings")
        ingress = ipaddress.IPv4Network(values["ingress"])
        if ingress.overlaps(private) or ingress.overlaps(outbound) or not any(
            ingress.subnet_of(ipaddress.IPv4Network(r)) for r in
            ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        ):
            raise ValueError("Ingress must be a disjoint RFC1918 subnet")
        ia, ig = (ipaddress.IPv4Address(values[k]) for k in
                  ("ingress_app", "ingress_gateway"))
        if ia == ig or any(x not in ingress or x in
                           (ingress.network_address, ingress.broadcast_address)
                           for x in (ia, ig)):
            raise ValueError("Invalid ingress peer addresses")
        result.update(ingress=str(ingress), ingress_app=str(ia),
                      ingress_gateway=str(ig))
    return result

def validate_domains(text):
    domains = text.splitlines()
    if not domains or len(set(domains)) != len(domains):
        raise ValueError("Empty or duplicate domain allowlist")
    for domain in domains:
        if len(domain) > 253 or not DOMAIN.fullmatch(domain) or not any(
            domain.endswith(suffix) for suffix in (".amazon.es", ".amazon.com", ".amazonalexa.com")
        ):
            raise ValueError("Only exact approved Amazon hostnames are supported")
    return domains

def blocked_set(extra=()):
    nets = [ipaddress.IPv4Network(n) for n in (*BLOCKED, *extra)]
    return ", ".join(str(n) for n in ipaddress.collapse_addresses(nets))

def host_policy(v, extra=()):
    v = validate_networks(v)
    a, p, e, u = (v[k] for k in ("app", "proxy", "ext", "uplink"))
    blocked = blocked_set(extra)
    dns = ", ".join(DNS)
    ingress_input = ""
    ingress_forward = ""
    if "ingress" in v:
        ia, ig = v["ingress_app"], v["ingress_gateway"]
        ingress_input = f'add rule inet {TABLE} input iifname "{INGRESS_BR}" counter drop\n'
        ingress_forward = f"""add rule inet {TABLE} forward iifname "{INGRESS_BR}" oifname "{INGRESS_BR}" ip saddr {ig} ip daddr {ia} tcp dport 3001 ct state new,established return
add rule inet {TABLE} forward iifname "{INGRESS_BR}" oifname "{INGRESS_BR}" ip saddr {ia} ip daddr {ig} tcp sport 3001 ct state established return
add rule inet {TABLE} forward iifname "{INGRESS_BR}" counter drop
add rule inet {TABLE} forward oifname "{INGRESS_BR}" counter drop
"""
    return f"""create table inet {TABLE}
add set inet {TABLE} blocked4 {{ type ipv4_addr; flags interval; elements = {{ {blocked} }}; }}
add chain inet {TABLE} input {{ type filter hook input priority -10; policy accept; }}
add rule inet {TABLE} input iifname {{ "{PRIVATE_BR}", "{OUTBOUND_BR}" }} counter drop
{ingress_input}add chain inet {TABLE} forward {{ type filter hook forward priority -10; policy accept; }}
{ingress_forward}add rule inet {TABLE} forward iifname "{PRIVATE_BR}" oifname "{PRIVATE_BR}" ip saddr {a} ip daddr {p} tcp dport 3128 return
add rule inet {TABLE} forward iifname "{PRIVATE_BR}" oifname "{PRIVATE_BR}" ip saddr {p} ip daddr {a} tcp sport 3128 ct state established return
add rule inet {TABLE} forward iifname "{PRIVATE_BR}" counter drop
add rule inet {TABLE} forward oifname "{PRIVATE_BR}" counter drop
add rule inet {TABLE} forward iifname "{OUTBOUND_BR}" ip daddr @blocked4 counter drop
add rule inet {TABLE} forward iifname "{OUTBOUND_BR}" oifname "{u}" ip saddr {e} ip daddr {{ {dns} }} udp dport 53 return
add rule inet {TABLE} forward iifname "{OUTBOUND_BR}" oifname "{u}" ip saddr {e} ip daddr {{ {dns} }} tcp dport 53 return
add rule inet {TABLE} forward iifname "{OUTBOUND_BR}" oifname "{u}" ip saddr {e} tcp dport 443 return
add rule inet {TABLE} forward iifname "{OUTBOUND_BR}" counter drop
add rule inet {TABLE} forward iifname "{u}" oifname "{OUTBOUND_BR}" ip daddr {e} ct state established,related return
add rule inet {TABLE} forward oifname "{OUTBOUND_BR}" counter drop
"""

def namespace_policy(v, proxy=False, extra=()):
    v = validate_networks(v)
    a, p, e = (v[k] for k in ("app", "proxy", "ext"))
    # Before Docker's loopback DNS DNAT at -100; no loopback exception.
    lines = [
        f"create table inet {TABLE}",
        f"add chain inet {TABLE} output {{ type filter hook output priority -150; policy drop; }}",
        f"add chain inet {TABLE} input {{ type filter hook input priority -150; policy drop; }}",
        f"add chain inet {TABLE} forward {{ type filter hook forward priority -150; policy drop; }}",
    ]
    if not proxy:
        lines += [
            # Count explicit UDP denials before Docker's DNS DNAT.
            f"add counter inet {TABLE} dns_docker_udp",
            f"add counter inet {TABLE} dns_public_udp",
            f"add rule inet {TABLE} output ip daddr 127.0.0.11 udp dport 53 counter name dns_docker_udp drop",
            f"add rule inet {TABLE} output ip daddr {{ {', '.join(DNS)} }} udp dport 53 counter name dns_public_udp drop",
            f"add rule inet {TABLE} output ip saddr {a} ip daddr {p} tcp dport 3128 accept",
            f"add rule inet {TABLE} input ip saddr {p} ip daddr {a} tcp sport 3128 ct state established accept",
        ]
        if "ingress" in v:
            ia, ig = v["ingress_app"], v["ingress_gateway"]
            lines += [
                f"add rule inet {TABLE} input ip saddr {ig} ip daddr {ia} tcp dport 3001 ct state new,established accept",
                f"add rule inet {TABLE} output ip saddr {ia} ip daddr {ig} tcp sport 3001 ct state established accept",
            ]
    else:
        blocked = blocked_set(extra)
        dns = ", ".join(DNS)
        lines += [
            f"add set inet {TABLE} blocked4 {{ type ipv4_addr; flags interval; elements = {{ {blocked} }}; }}",
            f"add rule inet {TABLE} input ip saddr {a} ip daddr {p} tcp dport 3128 accept",
            f"add rule inet {TABLE} output ip saddr {p} ip daddr {a} tcp sport 3128 ct state established accept",
            f"add rule inet {TABLE} output ip daddr @blocked4 drop",
            f"add rule inet {TABLE} output ip saddr {e} ip daddr {{ {dns} }} udp dport 53 accept",
            f"add rule inet {TABLE} output ip saddr {e} ip daddr {{ {dns} }} tcp dport 53 accept",
            f"add rule inet {TABLE} output ip saddr {e} tcp dport 443 accept",
            f"add rule inet {TABLE} input ip daddr {e} ct state established,related accept",
        ]
    lines += [f"add rule inet {TABLE} output counter drop", f"add rule inet {TABLE} input counter drop"]
    return "\n".join(lines) + "\n"


def dns_denial_evidence(before, after, no_public_route):
    """Socket errors alone never establish an effective DNS guard."""
    return {
        "DNS_GUARD_DOCKER": after["dns_docker_udp"] > before["dns_docker_udp"],
        "DNS_GUARD_PUBLIC": (after["dns_public_udp"] > before["dns_public_udp"]
                             or no_public_route),
    }

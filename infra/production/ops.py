#!/usr/bin/python3
"""FareWander host operations. Run as root from a trusted checkout."""
import argparse
import fcntl
import ipaddress
import json
import os
import re
import secrets
import subprocess
import tempfile
import uuid
from pathlib import Path

CONFIG = Path("/etc/farewander")
TLS = CONFIG / "tls"
STATE = Path("/var/lib/farewander")
ENV = CONFIG / "production.env"
NGINX = "farewander-nginx.service"
FIREWALL = "farewander-firewall.service"
TIMER = "farewander-ranges.timer"
BRIDGE_ADDRESS = "172.30.247.2"
FILES = ("nginx.conf", "tls.conf")
UNITS = (NGINX, FIREWALL, "farewander-ranges.service", TIMER)


def run(*args, capture=False, data=None):
    return subprocess.run(args, input=data, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def active(unit):
    return subprocess.run(["systemctl", "is-active", "--quiet", unit], check=False).returncode == 0


def atomic(path, value, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staging = Path(tmp.name)
        try:
            os.fchmod(tmp.fileno(), mode)
            tmp.write(value)
            tmp.flush()
            os.fsync(tmp.fileno())
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def secure_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    require_private(path)


def require_private(path):
    info = path.stat()
    if info.st_uid != 0 or info.st_mode & 0o077:
        raise ValueError(f"{path} must be root-owned and inaccessible to group/others")


def download(url):
    return run("curl", "--fail", "--silent", "--show-error", "--proto", "=https",
               "--max-time", "20", "--max-filesize", "65536", url, capture=True)


def validate_ranges(values, version):
    if not isinstance(values, list) or not 3 <= len(values) <= 100:
        raise ValueError("Unexpected Cloudflare range count")
    if not all(isinstance(value, str) and "/" in value for value in values):
        raise ValueError("Expected CIDR strings")
    networks = [ipaddress.ip_network(value, strict=True) for value in values]
    min_prefix = 12 if version == 4 else 24
    if any(net.version != version or not net.is_global or net.prefixlen < min_prefix
           for net in networks):
        raise ValueError("Cloudflare response contains an invalid or overbroad range")
    if any(a.overlaps(b) for i, a in enumerate(networks) for b in networks[i + 1:]):
        raise ValueError("Cloudflare response contains overlapping ranges")
    return [str(net) for net in sorted(networks)]


def fetch_ranges():
    response = json.loads(download("https://api.cloudflare.com/client/v4/ips"))
    if response.get("success") is not True:
        raise ValueError("Cloudflare IP API reported failure")
    groups = []
    for version in (4, 6):
        api = validate_ranges(response["result"][f"ipv{version}_cidrs"], version)
        published = validate_ranges(download(f"https://www.cloudflare.com/ips-v{version}").split(), version)
        if api != published:
            raise ValueError("Cloudflare API and published ranges disagree")
        groups.append(api)
    return groups


def firewall_rules(v4, v6):
    return f"""add table inet farewander
delete table inet farewander
table inet farewander {{
    set cloudflare4 {{ type ipv4_addr; flags interval; elements = {{ {', '.join(v4)} }}; }}
    set cloudflare6 {{ type ipv6_addr; flags interval; elements = {{ {', '.join(v6)} }}; }}
    chain origin {{
        type filter hook input priority -10; policy accept;
        iifname "lo" return
        ct state established,related return
        tcp dport 80 drop
        tcp dport 443 ip saddr @cloudflare4 return
        tcp dport 443 ip6 saddr @cloudflare6 return
        tcp dport 443 counter drop
        udp dport {{ 80, 443 }} drop
    }}
    chain containers {{
        type filter hook forward priority -10; policy accept;
        ct state established,related return
        oifname "fw-prod-edge" iifname != "fw-prod-edge" counter drop
        oifname "fw-prod-private" iifname != "fw-prod-private" counter drop
    }}
}}
"""


def nft(rules, check=False):
    run("nft", *(("-c",) if check else ()), "-f", "-", data=rules)


def nginx_test():
    run("/usr/sbin/nginx", "-t", "-c", str(CONFIG / "nginx.conf"))


def reload_nginx():
    if active(NGINX):
        nginx_test()
        run("systemctl", "reload", NGINX)


def ranges(apply):
    v4, v6 = fetch_ranges()
    rules = firewall_rules(v4, v6)
    realip = "".join(f"set_real_ip_from {network};\n" for network in v4 + v6).encode()
    rules_path = CONFIG / "firewall.nft"
    trust_path = CONFIG / "cloudflare-realip.conf"
    nft(rules, check=True)
    old_rules = rules_path.read_bytes() if rules_path.exists() else None
    old_trust = trust_path.read_bytes() if trust_path.exists() else None
    # With Nginx running, apply the new firewall first so removed peers lose
    # access before the worker configuration reloads. Roll back on failure.
    if apply:
        nft(rules)
    try:
        atomic(trust_path, realip)
        reload_nginx()
        atomic(rules_path, rules.encode())
    except Exception:
        if old_trust is not None:
            atomic(trust_path, old_trust)
        else:
            trust_path.unlink(missing_ok=True)
        if apply and old_rules is not None:
            nft(old_rules.decode())
        reload_nginx()
        raise


def audit():
    run("ss", "-lntup")
    run("nft", "list", "ruleset")
    run("ip", "route")
    run("ip", "-6", "route")
    if active("docker.service"):
        run("docker", "ps", "--format", "{{.Names}} {{.Ports}}")
    if not active(NGINX):
        listeners = run("ss", "-H", "-lntu", "sport = :80 or sport = :443", capture=True)
        if listeners.strip():
            raise ValueError("Existing TCP/UDP port 80 or 443 listener. Review before deploying.")


def prepare(source):
    secure_dir(CONFIG)
    secure_dir(TLS)
    for name in FILES:
        target = CONFIG / name
        if target.exists() and target.read_bytes() != (source / name).read_bytes() and active(NGINX):
            raise ValueError(f"Active configuration differs at {target}. Review and install changes separately.")
        atomic(target, (source / name).read_bytes())
    if not (CONFIG / "aop.conf").exists():
        atomic(CONFIG / "aop.conf", b"# Authenticated Origin Pulls disabled pending Cloudflare setup.\n")
    if not (CONFIG / "firewall.nft").exists():
        ranges(apply=False)
    if not ENV.exists():
        values = {
            "POSTGRES_PASSWORD": secrets.token_hex(32),
            "POSTGRES_ADMIN_PASSWORD": secrets.token_hex(32),
            "ADMIN_TOKEN": secrets.token_hex(32),
            "PUBLIC_ORIGIN": "https://farewander.net",
            "COOKIE_SECURE": "true",
            "FARE_PROVIDER": "fixture",
        }
        atomic(ENV, "".join(f"{name}={value}\n" for name, value in values.items()).encode())
    print(f"Prepared {CONFIG}. No services or firewall rules activated.")


def verify_certificate(cert, key):
    require_private(key)
    names = run("openssl", "x509", "-in", str(cert), "-noout", "-ext", "subjectAltName", capture=True)
    if not {"farewander.net", "*.farewander.net"} <= set(re.findall(r"DNS:([^,\s]+)", names)):
        raise ValueError("Origin certificate needs apex and wildcard DNS SANs")
    roots = "".join(download(f"https://developers.cloudflare.com/ssl/static/origin_ca_{kind}_root.pem")
                    for kind in ("rsa", "ecc"))
    with tempfile.NamedTemporaryFile("w") as bundle:
        bundle.write(roots)
        bundle.flush()
        run("openssl", "verify", "-no-CApath", "-no-CAstore", "-CAfile", bundle.name,
            "-purpose", "sslserver", str(cert))
    cert_public = run("openssl", "x509", "-in", str(cert), "-noout", "-pubkey", capture=True)
    key_public = run("openssl", "pkey", "-in", str(key), "-passin", "pass:", "-pubout", capture=True)
    if cert_public != key_public:
        raise ValueError("Origin certificate does not match its private key")
    return roots


def install_certificate(cert, key):
    verify_certificate(cert, key)
    secure_dir(CONFIG)
    secure_dir(TLS)
    current = TLS / "current"
    old = os.readlink(current) if current.is_symlink() else None
    version = TLS / ("origin-" + uuid.uuid4().hex)
    secure_dir(version)
    atomic(version / "origin.pem", cert.read_bytes())
    atomic(version / "origin.key", key.read_bytes())

    def switch(name):
        link = version / "next"
        link.symlink_to(name)
        link.replace(current)

    switch(version.name)
    try:
        reload_nginx()
    except Exception:
        if old:
            switch(old)
        else:
            current.unlink()
        reload_nginx()
        raise


def compose(release, *args, capture=False):
    # Use a clean environment for interpolation. Inherited DB secrets, Docker
    # contexts and Compose overrides must not silently change the deployment.
    deployment_sha = run("git", "-C", str(release), "rev-parse", "--short=12", "HEAD", capture=True).strip()
    command = ["/usr/bin/env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "DOCKER_HOST=unix:///var/run/docker.sock",
               f"DEPLOYMENT_SHA={deployment_sha}",
               "docker", "compose", "--parallel", "1", "--project-name", "farewander-production",
               "--env-file", str(ENV), "-f", str(release / "compose.yaml"),
               "-f", str(release / "compose.production.yaml")]
    # Explicit opt-in marker owned by the operator; normal deployments keep
    # the worker on the internal network and do not mount Discord credentials.
    if (CONFIG / "discord.enabled").is_file():
        command.extend(["-f", str(release / "compose.discord.yaml")])
    return run(*command, *args, capture=capture)


def verify_compose(release):
    require_private(ENV)
    if not ENV.is_file():
        raise ValueError(f"{ENV} must be a regular file")
    config = json.loads(compose(release, "config", "--format", "json", capture=True))
    services = config["services"]
    if any(s.get("ports") or s.get("network_mode") for s in services.values()):
        raise ValueError("Production Compose must have zero published ports and no network-mode overrides")
    environment = services["api"]["environment"]
    if environment["PUBLIC_ORIGIN"] != "https://farewander.net" or environment["COOKIE_SECURE"] != "true":
        raise ValueError("Production environment requires the HTTPS origin and secure cookies")


def install_units(source):
    destination = Path("/usr/local/libexec/farewander")
    destination.mkdir(mode=0o755, parents=True, exist_ok=True)
    atomic(destination / "ops.py", (source / "ops.py").read_bytes(), 0o755)
    for unit in UNITS:
        atomic(Path("/etc/systemd/system") / unit, (source / unit).read_bytes(), 0o644)
    atomic(Path("/etc/logrotate.d/farewander"), (source / "logrotate.conf").read_bytes(), 0o644)
    run("systemctl", "daemon-reload")


def deploy(release):
    source = release / "infra/production"
    certificate = TLS / "current" / "origin.pem"
    key = TLS / "current" / "origin.key"
    if not certificate.is_file() or not key.is_file():
        raise ValueError("Install the Cloudflare Origin CA certificate and key with the certificate command")
    roots = verify_certificate(certificate, key)
    atomic(CONFIG / "origin-ca.pem", roots.encode())
    audit()
    route = run("ip", "route", "get", BRIDGE_ADDRESS, capture=True)
    if "via " not in route and "dev fw-prod-edge " not in route:
        raise ValueError(f"Route to {BRIDGE_ADDRESS} overlaps an existing network")
    if not active("docker.service"):
        raise ValueError("Start the production Docker service before deployment")
    prepare(source)
    verify_compose(release)
    ranges(apply=active(FIREWALL))
    Path("/var/log/farewander").mkdir(mode=0o750, exist_ok=True)
    nginx_test()
    compose(release, "build")
    install_units(source)
    run("systemctl", "enable", "--now", FIREWALL)
    compose(release, "up", "-d", "--wait", "--wait-timeout", "180")
    run("curl", "--fail", "--silent", "--show-error", "--max-time", "10",
        f"http://{BRIDGE_ADDRESS}:3180/api/ready")
    was_running = active(NGINX)
    try:
        if was_running:
            reload_nginx()
        else:
            run("systemctl", "enable", "--now", NGINX)
        if re.search(r"^\s*ssl_verify_client\s+on\s*;", (CONFIG / "aop.conf").read_text(), re.MULTILINE):
            run("curl", "--fail", "--silent", "--show-error", "--max-time", "15",
                "https://farewander.net/api/ready")
        else:
            run("curl", "--fail", "--silent", "--show-error", "--max-time", "10",
                "--cacert", str(CONFIG / "origin-ca.pem"), "--resolve", "farewander.net:443:127.0.0.1",
                "https://farewander.net/api/ready")
    except (OSError, subprocess.CalledProcessError):
        if not was_running:
            run("systemctl", "disable", "--now", NGINX)
        raise
    run("systemctl", "enable", "--now", TIMER)
    secure_dir(STATE)
    atomic(STATE / "release", (str(release) + "\n").encode())


def stop_origin(release):
    run("systemctl", "disable", "--now", TIMER, NGINX)
    compose(release, "stop")
    # Leave the ingress guard and all database volumes in place.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("audit", "prepare", "ranges", "firewall-load"):
        sub.add_parser(name)
    certificate = sub.add_parser("certificate")
    certificate.add_argument("cert", type=Path)
    certificate.add_argument("key", type=Path)
    for name in ("deploy", "rollback", "stop-origin"):
        sub.add_parser(name).add_argument("release", type=Path)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Run as root")
    if args.command == "audit":
        audit()
        return
    # Independent lock for boot-time firewall-load: deploy holds the operation
    # lock while systemd invokes this command.
    if args.command == "firewall-load":
        nft((CONFIG / "firewall.nft").read_text())
        return
    with open("/run/lock/farewander-ops.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.command == "prepare":
            prepare(Path(__file__).resolve().parent)
        elif args.command == "ranges":
            ranges(apply=active(FIREWALL))
        elif args.command == "certificate":
            install_certificate(args.cert, args.key)
        elif args.command in ("deploy", "rollback"):
            deploy(args.release.resolve())
        elif args.command == "stop-origin":
            stop_origin(args.release.resolve())


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"FareWander operation failed: {exc}") from None

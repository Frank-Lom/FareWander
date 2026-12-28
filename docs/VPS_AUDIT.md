# VPS audit — 2026-12-27 (Asia/Singapore)

Baseline before application changes: Debian 13.6, Linux 6.12, x86_64,
2 vCPU (EPYC virtual CPUs), 1.9 GiB RAM, about 822 MiB available,
no swap; 25 GiB root disk, 20 GiB free. Existing remote development processes
consume most RAM. Build sequentially and constrain Node workers.

Existing listeners: SSH public TCP 22 (IPv4/IPv6); SSH X11 loopback 6010;
VS Code/Codex loopback 10073, 34557, 44775. These dynamic development ports
may change. Running services: ssh, fail2ban, cron, dbus, qemu guest agent,
journald, logind, timesyncd, udev, getty, root user service. Existing cron:
e2scrub; standard OS apt/logrotate/fstrim/man-db timers. No application cron.
No existing projects under /opt, /srv, /home; /var/www absent.
No Nginx configuration, Docker runtime/containers, PostgreSQL or Redis installed.
No nftables rules returned; fail2ban remains active. Provider-side firewall
rules cannot be inferred locally. No firewall, SSH, DNS, proxy or existing
service configuration was modified. System resolvers: OVH, Cloudflare, Google;
github.com resolves. No application domain was supplied; no DNS records changed.

Installed development tooling: git, curl/CA certificate updates, Node/npm,
Python venv, ripgrep, Docker CLI/Compose only. Git was initially absent;
its installation preceded the supplementary timer/firewall/DNS audit. No
container daemon or public listener was installed by that tooling step.
Chromium and its required system libraries were installed for browser checks.
For container validation, Debian docker.io/containerd/runc/tini packages were
extracted under ignored .tools rather than installing system services. A
temporary daemon uses a dedicated Unix socket and data root; iptables, IPv6
iptables, IP forwarding and masquerading changes are explicitly disabled.
The iptables package was added for Docker DNS rules inside container namespaces;
host nftables rules remained unchanged. The test daemon is stopped afterward.
Repository: /srv/farewander, cloned from the requested GitHub repository.

Application processes used for validation bind loopback only and are stopped
after tests. Compose publishes only 127.0.0.1:3180 by default; databases are
private. Public HTTPS deployment requires owner authorization and a domain.
See ROUND1_REPORT.md for final verification and limitations.

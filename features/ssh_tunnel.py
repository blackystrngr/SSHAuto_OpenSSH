from __future__ import annotations

import time
from pathlib import Path

from core.config import (
    SSH_BACKEND_PORT_DEFAULT,
    SSH_TUNNEL_BANNER,
    SSH_TUNNEL_CONFIG,
    SSH_TUNNEL_DIR,
    SSH_TUNNEL_UNIT,
    state,
)
from core.logger import log
from core.shell import Shell
from features.base import BaseFeature

UNIT_PATH = Path(f"/etc/systemd/system/{SSH_TUNNEL_UNIT}.service")
HOST_KEYS = (("ed25519", ""), ("rsa", "-b 3072"), ("ecdsa", "-b 256"))

# Directives that only newer OpenSSH knows (sshd refuses to start on an unknown one), tried one by one.
OPTIONAL = ("PerSourcePenalties no",)


def render_config(port: int, optional: tuple[str, ...] = OPTIONAL, legacy: bool = False) -> str:
    """sshd_config of the tunnel backend: loopback only, no PAM, and no practical limit on connections that are
    still logging in (MaxStartups start:rate:full; the default 10:30:100 refuses 30% beyond 10 and everything at 100)."""
    keys = "\n".join(f"HostKey {SSH_TUNNEL_DIR}/ssh_host_{t}_key" for t, _ in HOST_KEYS)
    lines = [
        "# managed by sshauto: OpenSSH tunnel backend (127.0.0.1 only, the relay is the only client)",
        f"Port {port}",
        "ListenAddress 127.0.0.1",
        keys,
        "PidFile none",
        "SyslogFacility AUTH",
        "LogLevel INFO",
        f"Banner {SSH_TUNNEL_BANNER}",
        "UsePAM no",
        "PasswordAuthentication yes",
        "ChallengeResponseAuthentication no" if legacy else "KbdInteractiveAuthentication no",
        "PubkeyAuthentication yes",
        "PermitRootLogin no",
        "PermitEmptyPasswords no",
        "MaxAuthTries 6",
        "LoginGraceTime 30",
        "MaxStartups 5000:30:10000",
        "MaxSessions 100",
        "UseDNS no",
        "Compression no",
        "AllowTcpForwarding yes",
        "GatewayPorts no",
        "PermitTunnel no",
        "X11Forwarding no",
        "AllowAgentForwarding no",
        "PrintMotd no",
        "TCPKeepAlive yes",
        "ClientAliveInterval 15",
        "ClientAliveCountMax 6",
        *optional,
    ]
    return "\n".join(lines) + "\n"


def render_unit() -> str:
    cfg = SSH_TUNNEL_CONFIG
    return f"""[Unit]
Description=OpenSSH tunnel backend (loopback only)
After=network-online.target
Wants=network-online.target

[Service]
ExecStartPre=/usr/bin/mkdir -p -m 0755 /run/sshd
ExecStartPre=/usr/sbin/sshd -t -f {cfg}
ExecStart=/usr/sbin/sshd -D -e -f {cfg}
ExecReload=/bin/kill -HUP $MAINPID
Restart=always
RestartSec=1
User=root
LimitNOFILE=65536
TasksMax=infinity
Nice=-10
IOSchedulingClass=best-effort
IOSchedulingPriority=0

[Install]
WantedBy=multi-user.target
"""


class SSHTunnelFeature(BaseFeature):
    name = "ssh_tunnel"
    description = "OpenSSH tunnel backend on loopback (replaces Dropbear: no 30-connection login limit)"
    depends_on = ["packages"]

    def is_installed(self) -> bool:
        return UNIT_PATH.exists()

    def install(self) -> None:
        data = state.ensure_defaults()
        port = int(data.get("ssh_backend_port", SSH_BACKEND_PORT_DEFAULT))
        self._retire_dropbear()

        SSH_TUNNEL_DIR.mkdir(parents=True, exist_ok=True)
        SSH_TUNNEL_DIR.chmod(0o755)
        for key_type, extra in HOST_KEYS:
            key = SSH_TUNNEL_DIR / f"ssh_host_{key_type}_key"
            if not key.exists():
                Shell.run(f"ssh-keygen -q -t {key_type} {extra} -N '' -f {key}", check=False, timeout=60)
        SSH_TUNNEL_BANNER.write_text("Authorized Tunnel Access Only.\n")

        self._write_valid_config(port)
        UNIT_PATH.write_text(render_unit())
        log.info("Created systemd unit (OpenSSH bound only to localhost).")
        Shell.run("systemctl daemon-reload", check=False, timeout=10)
        Shell.run(f"systemctl enable {SSH_TUNNEL_UNIT}", check=False, timeout=10)
        Shell.run(f"systemctl restart {SSH_TUNNEL_UNIT}", check=False, timeout=20)
        self._verify_binding(port)

    def remove(self) -> None:
        Shell.run(f"systemctl disable --now {SSH_TUNNEL_UNIT}", check=False, timeout=20)
        UNIT_PATH.unlink(missing_ok=True)
        for f in (SSH_TUNNEL_CONFIG, SSH_TUNNEL_BANNER):
            f.unlink(missing_ok=True)
        Shell.run("systemctl daemon-reload", check=False, timeout=10)
        log.info(f"OpenSSH tunnel backend removed (host keys kept in {SSH_TUNNEL_DIR})")

    def _write_valid_config(self, port: int) -> None:
        """Write the config, dropping optional directives this OpenSSH version does not know."""
        optional = list(OPTIONAL)
        legacy = False
        while True:
            SSH_TUNNEL_CONFIG.write_text(render_config(port, tuple(optional), legacy))
            res = Shell.run(f"/usr/sbin/sshd -t -f {SSH_TUNNEL_CONFIG}", check=False, timeout=15)
            if res.ok:
                return
            if not legacy and "KbdInteractiveAuthentication" in (res.stderr + res.stdout):
                log.info("OpenSSH here predates KbdInteractiveAuthentication; using ChallengeResponseAuthentication.")
                legacy = True
                continue
            bad = next((o for o in optional if o.split()[0] in (res.stderr + res.stdout)), None)
            if bad is None:
                log.error(f"sshd rejected the tunnel config: {(res.stderr or res.stdout).strip()}")
                return
            log.info(f"OpenSSH here does not know {bad.split()[0]}; leaving it out.")
            optional.remove(bad)

    def _retire_dropbear(self) -> None:
        """Move an install that used Dropbear over to OpenSSH: stop and remove its unit, unmask the distro service."""
        old = Path("/etc/systemd/system/dropbear-tunnel.service")
        if old.exists():
            Shell.run("systemctl disable --now dropbear-tunnel", check=False, timeout=20)
            old.unlink(missing_ok=True)
            Shell.run("rm -rf /etc/systemd/system/dropbear-tunnel.service.d", check=False)
            Shell.run("systemctl unmask dropbear", check=False, timeout=10)
            Shell.run("systemctl daemon-reload", check=False, timeout=10)
            log.info("Dropbear tunnel unit removed; the OpenSSH backend takes over its port.")

    def _verify_binding(self, port: int) -> None:
        for _ in range(8):
            if Shell.run(f"ss -lnt | grep -E '127.0.0.1:{port}\\b'", check=False).ok:
                log.success(f"OpenSSH tunnel backend listening on 127.0.0.1:{port}")
                return
            time.sleep(1)
        log.warning(f"Could not verify the OpenSSH tunnel backend on port {port}.")

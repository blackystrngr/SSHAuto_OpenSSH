"""
Single source of truth for every constant used across the project.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent

HTTP_PORTS = {80, 8080, 8880, 2052, 2082, 2086, 2095}
HTTPS_PORTS = {443, 8443, 2053, 2083, 2087, 2096}

SSH_PORT_DEFAULT = 22
SSH_BACKEND_PORT_DEFAULT = 110      # loopback OpenSSH instance the relay forwards tunnels to
PROXY_PORT_DEFAULT = 9955
SQUID_PORT_DEFAULT = 3128
SQUID_USER_DEFAULT = "didntgo"
SQUID_PASS_DEFAULT = "didntgo1#"
PUBLIC_SSH_PORT_DEFAULT = 2222 

USER_GROUP = "sshauto-users"

REQUIRED_PACKAGES = [
    "openssh-server", "fail2ban", "iptables", "curl", "git",
    "certbot"
]
REMOVE_PACKAGES = ["apache2", "firewalld"]
PIP_PACKAGES = []

SSHD_CONFIG = Path("/etc/ssh/sshd_config")
SSH_BANNER_PATH = Path("/etc/ssh/sshd_banner")
SSH_TUNNEL_UNIT = "ssh-tunnel"
SSH_TUNNEL_DIR = Path("/etc/sshauto/ssh-tunnel")          # own host keys, banner and sshd_config of the tunnel backend
SSH_TUNNEL_CONFIG = SSH_TUNNEL_DIR / "sshd_config"
SSH_TUNNEL_BANNER = SSH_TUNNEL_DIR / "banner"
SSHAUTO_CERT_DIR = Path("/var/lib/sshauto/certs")
LETSENCRYPT_LIVE = Path("/etc/letsencrypt/live")

LOG_DIR = Path("/var/log/sshauto")
USAGE_FILE = Path("/var/lib/sshauto/usage.json")     # written by the relay: bandwidth totals and per-account totals
SYSTEMD_DIR = Path("/etc/systemd/system")

FAIL2BAN_FILTER_DIR = Path("/etc/fail2ban/filter.d")
FAIL2BAN_JAIL_LOCAL = Path("/etc/fail2ban/jail.local")

SERVER_IP_DEFAULT = "your_server_ip"

class StateStore:
    def __init__(self, path: Path = Path("/var/lib/sshauto/state.json")):
        self.path = path
        self._lock = threading.Lock()

    def _read(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text() or "{}")
        except json.JSONDecodeError:
            return {}

    def load(self) -> dict:
        with self._lock:
            return self._read()

    def save(self, data: dict):
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
            tmp.chmod(0o600)
            tmp.replace(self.path)

    def get(self, key: str, default=None):
        return self.load().get(key, default)

    def set(self, key: str, value):
        data = self.load()
        data[key] = value
        self.save(data)

    def defaults(self) -> dict:
        return {
            "ssh_port": SSH_PORT_DEFAULT,
            "ssh_backend_port": SSH_BACKEND_PORT_DEFAULT,
            "proxy_port": PROXY_PORT_DEFAULT,
            "squid_port": SQUID_PORT_DEFAULT,
            "squid_user": SQUID_USER_DEFAULT,
            "squid_pass": SQUID_PASS_DEFAULT,
            "filter_categories": ["ads", "malware", "phishing", "cryptominers"],
            "filter_allow": [],
            "filter_private": False,
            "panel_port": None,
            "panel_path": None,
            "panel_user": None,
            "server_ip": SERVER_IP_DEFAULT,
            "custom_http_ports": [],
            "custom_https_ports": [],
            "cert_domain": None,
            "cert_fullchain_path": None,
            "cert_key_path": None,
            "installed_features": [],
            "public_ssh_port": PUBLIC_SSH_PORT_DEFAULT,
            "created_at": None,
        }

    def ensure_defaults(self):
        data = self.load()
        changed = False
        if "dropbear_port" in data:                      # installs from before the OpenSSH backend
            data.setdefault("ssh_backend_port", data["dropbear_port"])
            del data["dropbear_port"]
            changed = True
        feats = data.get("installed_features")
        if isinstance(feats, list) and "dropbear_service" in feats:
            data["installed_features"] = ["ssh_tunnel" if f == "dropbear_service" else f for f in feats]
            changed = True
        for k, v in self.defaults().items():
            if k not in data:
                data[k] = v
                changed = True
        if changed:
            self.save(data)
        return data

state = StateStore()

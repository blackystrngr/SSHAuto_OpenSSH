from __future__ import annotations

from core.config import FAIL2BAN_FILTER_DIR, FAIL2BAN_JAIL_LOCAL, SSH_PORT_DEFAULT, state
from core.logger import log
from core.shell import Shell
from features.base import BaseFeature


class Fail2banServiceFeature(BaseFeature):
    name = "fail2ban_service"
    description = "fail2ban jail for the admin sshd (optional, off by default)"
    depends_on = ["packages", "ssh_service"]
    optional = True

    def is_installed(self) -> bool:
        return FAIL2BAN_JAIL_LOCAL.exists() and "Managed by sshauto" in FAIL2BAN_JAIL_LOCAL.read_text()

    def install(self) -> None:
        FAIL2BAN_FILTER_DIR.mkdir(parents=True, exist_ok=True)
        data = state.ensure_defaults()
        ssh_port = data.get("ssh_port", SSH_PORT_DEFAULT)
        jail_conf = f"""# Managed by sshauto
[DEFAULT]
bantime  = 1h
findtime = 10m
maxretry = 5
banaction = iptables-multiport

[sshd]
enabled  = true
port     = {ssh_port}
filter   = sshd
logpath  = %(sshd_log)s
maxretry = 4

"""
        FAIL2BAN_JAIL_LOCAL.write_text(jail_conf)
        Shell.run("systemctl enable fail2ban", check=False)
        Shell.run("systemctl restart fail2ban")
        log.success("fail2ban active")

    def remove(self) -> None:
        if FAIL2BAN_JAIL_LOCAL.exists() and "Managed by sshauto" in FAIL2BAN_JAIL_LOCAL.read_text():
            FAIL2BAN_JAIL_LOCAL.unlink()
            (FAIL2BAN_FILTER_DIR / "sshauto-dropbear.conf").unlink(missing_ok=True)      # left by older versions
            # No restart/reload: that would tear down fail2ban's firewall state.
            log.info("fail2ban jail config removed (running jails stay until fail2ban restarts).")

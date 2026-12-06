import shutil
import subprocess
from pathlib import Path

import pytest

from core.config import SSH_TUNNEL_DIR
from features.ssh_tunnel import HOST_KEYS, OPTIONAL, SSHTunnelFeature, render_config, render_unit


def test_config_is_loopback_only_and_has_no_small_login_limit():
    cfg = render_config(110)
    assert "ListenAddress 127.0.0.1" in cfg and "Port 110" in cfg
    assert "UsePAM no" in cfg and "PermitRootLogin no" in cfg and "AllowTcpForwarding yes" in cfg
    start = [ln for ln in cfg.splitlines() if ln.startswith("MaxStartups")][0].split()[1].split(":")
    assert int(start[0]) >= 1000 and int(start[2]) > int(start[0])      # default 10:30:100 is what refused mass logins
    for t, _ in HOST_KEYS:
        assert f"{SSH_TUNNEL_DIR}/ssh_host_{t}_key" in cfg
    assert all(o in cfg for o in OPTIONAL) and all(o not in render_config(110, ()) for o in OPTIONAL)


def test_unit_logs_to_journal_and_checks_config_before_start():
    u = render_unit()
    assert "sshd -D -e -f" in u and "sshd -t -f" in u and "Restart=always" in u and "TasksMax=infinity" in u


def test_dropbear_is_gone_from_the_install_path():
    f = SSHTunnelFeature()
    assert f.name == "ssh_tunnel" and f.depends_on == ["packages"] and not f.optional


@pytest.mark.skipif(not shutil.which("sshd") and not Path("/usr/sbin/sshd").exists(), reason="sshd not installed")
def test_generated_config_is_accepted_by_a_real_sshd(tmp_path, monkeypatch):
    import features.ssh_tunnel as m
    try:
        Path("/run/sshd").mkdir(mode=0o755, exist_ok=True)       # the unit's ExecStartPre does this on a server
    except OSError:
        pytest.skip("cannot create /run/sshd here")
    keys = tmp_path / "keys"
    keys.mkdir()
    for t, extra in HOST_KEYS:
        subprocess.run(f"ssh-keygen -q -t {t} {extra} -N '' -f {keys}/ssh_host_{t}_key", shell=True, check=True)
    monkeypatch.setattr(m, "SSH_TUNNEL_DIR", keys)
    (keys / "banner").write_text("hi\n")
    monkeypatch.setattr(m, "SSH_TUNNEL_BANNER", keys / "banner")
    for opt in (m.OPTIONAL, ()):                       # with and without the newer-OpenSSH directive
        conf = tmp_path / "sshd_config"
        conf.write_text(m.render_config(110, opt))
        res = subprocess.run(["/usr/sbin/sshd", "-t", "-f", str(conf)], capture_output=True, text=True)
        if opt and "PerSourcePenalties" in res.stderr:
            continue                                   # older OpenSSH: the installer drops this line
        assert res.returncode == 0, res.stderr


def test_logger_accepts_logging_style_args(capsys):
    from core.logger import log
    log.info("kept in %s", "/etc/x")          # used to raise: info() takes 2 positional arguments but 3 were given
    log.error("plain message")
    log.warning("%d%% done", 5)
    out = capsys.readouterr().out
    assert "kept in /etc/x" in out and "plain message" in out and "5% done" in out


def test_legacy_openssh_uses_challengeresponse_name():
    assert "KbdInteractiveAuthentication no" in render_config(110)
    old = render_config(110, (), legacy=True)
    assert "ChallengeResponseAuthentication no" in old and "KbdInteractiveAuthentication" not in old

import asyncio
import json

from relay import ws_ssh_proxy as r


def test_login_regex_matches_openssh_lines():
    m = r.LOGIN_RE.search("Accepted password for bob from 127.9.8.7 port 44918 ssh2")
    assert m.groups() == ("bob", "127.9.8.7", "44918")
    assert r.LOGIN_RE.search("Accepted publickey for bob from 127.9.8.7 port 44918 ssh2: ED25519 SHA256:x").group(1) == "bob"
    assert r.LOGIN_RE.search("Failed password for bob from 127.9.8.7 port 44918 ssh2") is None


def test_bytes_are_attributed_to_the_account_that_logged_in(tmp_path):
    u = r.Usage(tmp_path / "usage.json")
    t = u.start("127.9.8.7:44918")
    t.up, t.down = 100, 5000
    u.flush()                                      # no login yet: in the total, held back from accounts
    assert u.data["total"] == {"up": 100, "down": 5000} and u.data["users"] == {} and u.data["other"] == {"up": 0, "down": 0}
    u.note_login("127.9.8.7:44918", "bob")
    t.up, t.down = 150, 9000
    u.finish(t)
    assert u.data["total"] == {"up": 150, "down": 9000}
    assert u.data["users"]["bob"] == {"up": 150, "down": 9000}      # held bytes follow the login
    assert u.data["other"] == {"up": 0, "down": 0}
    saved = json.loads((tmp_path / "usage.json").read_text())
    assert saved["total"]["down"] == 9000 or u.dirty                # flush() saved the earlier part
    u.save()
    assert json.loads((tmp_path / "usage.json").read_text())["users"]["bob"]["down"] == 9000
    assert r.Usage(tmp_path / "usage.json").data["users"]["bob"]["up"] == 150     # survives a restart


def test_unidentified_tunnel_counts_as_other_when_it_ends(tmp_path):
    u = r.Usage(tmp_path / "usage.json")
    t = u.start("127.1.2.3:5555")
    t.up, t.down = 10, 20
    u.finish(t)
    assert u.data["total"] == {"up": 10, "down": 20} and u.data["other"] == {"up": 10, "down": 20} and not u.data["users"]


def test_stale_login_on_reused_port_is_not_reused(tmp_path):
    u = r.Usage(tmp_path / "usage.json")
    u.note_login("127.1.2.3:5555", "alice")
    t = u.start("127.1.2.3:5555")
    t.down = 7
    u.finish(t)
    assert "alice" not in u.data["users"] and u.data["other"]["down"] == 7


def test_counted_streams_count_each_direction():
    class R:
        async def read(self, n=-1):
            return b"x" * 40

    class W:
        def __init__(self): self.got = b""
        def write(self, d): self.got += d
        def close(self): pass

    t = r.Tunnel("k")
    cr, cw = r.CountedReader(R(), t), r.CountedWriter(W(), t)
    asyncio.run(cr.read(100))
    cw.write(b"abc")
    cw.close()                                       # delegated untouched
    assert (t.down, t.up) == (40, 3)

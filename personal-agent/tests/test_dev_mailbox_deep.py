import sys, sqlite3
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import dev_followup as d, dev_mailbox as m

def setup():
    c = sqlite3.connect(":memory:"); d.init(c); m.init(c); d.seed(c, "c1"); return c

def test_self_assignment_blocked():
    c = setup()
    try:
        m.offer(c, "c1", "review_candidate", "gpt", "a"*64, actor="gpt"); assert False
    except ValueError as e:
        assert str(e) == "self_assignment_forbidden"

def test_total_lease_cap():
    c = setup()
    m.offer(c, "c1", "review_candidate", "deepseek", "a"*64, actor="gpt")
    x = m.claim(c, actor="deepseek", now=1000, lease_seconds=900)
    t = x["lease_token"]
    now = 1000
    for _ in range(3):
        now += 800
        m.heartbeat(c, "c1", x["task"], t, actor="deepseek", now=now, lease_seconds=900)
    lease_until = c.execute("SELECT lease_until FROM dev_mailbox").fetchone()[0]
    assert lease_until <= 1000 + m.MAX_TOTAL_LEASE_SECONDS, lease_until
    assert not m.submit(c, "c1", x["task"], t, "b"*64, actor="deepseek",
                        now=1000 + m.MAX_TOTAL_LEASE_SECONDS + 1)

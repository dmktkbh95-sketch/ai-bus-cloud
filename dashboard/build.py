import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser(description="Build or check the static AI-BUS dashboard.")
parser.add_argument("--check", action="store_true", help="Verify the committed HTML without writing files.")
args = parser.parse_args()
p=Path(__file__).parent
data=json.loads((p/"snapshot.json").read_text(encoding="utf-8"))
discussion=json.loads((p/"discussions.json").read_text(encoding="utf-8"))
assert data["version"]==discussion["version"]==1
assert len({t["id"] for t in data["tasks"]})==len(data["tasks"])
assert all(t["state"] in ("done","review","waiting","blocked") and t["link"].startswith("https://") for t in data["tasks"])
assert len({t["id"] for t in discussion["threads"]})==len(discussion["threads"])
team_ids={x["id"] for x in discussion["teams"]}
assert len(team_ids)==len(discussion["teams"])
assert len(team_ids)==13
assert sorted(x for g in discussion['groups'] for x in g['teams'])==sorted(team_ids)
assert all(t["team_id"] in team_ids for t in discussion["threads"])
ids=[m["id"] for t in discussion["threads"] for m in t["messages"]]
assert len(set(ids))==len(ids)
for t in discussion["threads"]:
    assert t["output"]["link"].startswith("https://")
    for m in t["messages"]:
        assert m["kind"] in ("original","truncated","summary","event")
        assert m["source"].startswith("https://") and m["body"] and m["summary"]
template=(p/"template.html").read_text(encoding="utf-8")
assert template.count("__SNAPSHOT__")==template.count("__DISCUSSIONS__")==1
def safe(obj): return json.dumps(obj,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
html=template.replace("__SNAPSHOT__",safe(data)).replace("__DISCUSSIONS__",safe(discussion))
assert all(x in html for x in ('desktopNav','mobileNav','aria-current','hashchange','showModal','discussions.json','snapshot.json'))
outputs = [p / name for name in ("index.html", "chat.html")]
expected = html.encode("utf-8")
if args.check:
    stale = [out.name for out in outputs if not out.is_file() or out.read_bytes() != expected]
    if stale:
        parser.exit(
            1,
            f"Missing or stale dashboard output: {', '.join(stale)}. "
            "Run python dashboard/build.py and commit both generated HTML files.\n",
        )
    print("Dashboard HTML matches the template and data; no files changed.")
else:
    for out in outputs:
        out.write_bytes(expected)
    print("Unified dashboard built, schema and provenance checks passed; legacy chat URL preserved.")

from pathlib import Path
import json
p=Path(__file__).parent
data=json.loads((p/"snapshot.json").read_text())
assert data["version"]==1
assert len({t["id"] for t in data["tasks"]})==len(data["tasks"])
assert all(t["state"] in ("done","review","waiting","blocked") for t in data["tasks"])
assert all(t["link"].startswith("https://") for t in data["tasks"])
template=(p/"template.html").read_text()
assert template.count("__SNAPSHOT__")==1
html=template.replace("__SNAPSHOT__",json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c"))
(p/"index.html").write_text(html)
print("Dashboard built: verified snapshot, unique task IDs and evidence links.")


discussion=json.loads((p/"discussions.json").read_text())
assert discussion["version"]==1
assert len({t["id"] for t in discussion["threads"]})==len(discussion["threads"])
ids=[m["id"] for t in discussion["threads"] for m in t["messages"]]
assert len(set(ids))==len(ids)
for t in discussion["threads"]:
    assert t["output"]["link"].startswith("https://")
    for m in t["messages"]:
        assert m["kind"] in ("original","truncated","summary","event")
        assert m["source"].startswith("https://") and m["body"] and m["summary"]
ct=(p/"chat-template.html").read_text()
assert ct.count("__DISCUSSIONS__")==1
(p/"chat.html").write_text(ct.replace("__DISCUSSIONS__",json.dumps(discussion,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")))
print("Discussion room built: unique IDs, source links, message provenance.")

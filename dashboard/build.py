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

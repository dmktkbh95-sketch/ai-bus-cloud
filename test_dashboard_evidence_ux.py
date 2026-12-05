"""Offline regression checks for the external dashboard; no deployment or API calls."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
DASH = ROOT / "dashboard"

@unittest.skipUnless(shutil.which("node"), "Node.js required for dashboard regression")
class DashboardEvidenceUX(unittest.TestCase):
    def test_template_build_and_js(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            for name in ("build.py", "template.html", "snapshot.json", "discussions.json"):
                shutil.copy2(DASH / name, p / name)
            subprocess.run([sys.executable, "-B", str(p / "build.py")], check=True, capture_output=True)
            index = (p / "index.html").read_text()
            self.assertEqual(index, (p / "chat.html").read_text())
            self.assertNotIn("__SNAPSHOT__", index)
            self.assertNotIn("__DISCUSSIONS__", index)
            js = p / "dashboard.js"
            js.write_text(index.split("<script>", 1)[1].split("</script>", 1)[0])
            subprocess.run(["node", "--check", str(js)], check=True, capture_output=True)

    def test_evidence_classifier_and_freshness(self):
        text = (DASH / "template.html").read_text()
        start, end = text.index("function activeRuns("), text.index("function tickerTitle(")
        fixture = r"""
const assert = require("node:assert/strict");
const now = Date.parse("2026-12-05T00:00:00Z");
const e = {id:"start", run_id:"r",kind:"started",time:"2026-12-04T23:59:00Z"};
const c = {...e,id:"complete",kind:"completed",time:"2026-12-04T23:59:30Z"};
assert.equal(activeRuns([e],true,now).length,1);
assert.equal(activeRuns([e],false,now).length,0);
assert.equal(activeRuns([e],true,now+120001).length,0);
assert.equal(activeRuns([c,e],true,now).length,0);
assert.equal(activeRuns([{...c,time:e.time},e],true,now).length,0);
assert.equal(activeRuns([{...e,time:"2026-12-05T00:01:00Z"}],true,now).length,0);
assert.equal(evidenceState(c,{},new Set()),"draft");
assert.equal(evidenceState(c,{state:"done",result:"ok"},new Set()),"draft");
assert.equal(evidenceState(c,{state:"done",result:"ok",source:"https://github.com/x/y"},new Set()),"done");
assert.equal(evidenceState({...c,kind:"response"},{state:"done"},new Set()),"other");
assert.equal(evidenceState({...c,kind:"blocked"},{state:"done"},new Set()),"blocked");
assert.equal(evidenceState(e,{},new Set(["start"])),"running");
assert.equal(evidenceProject({agent:"SYSTEM"},{}),"");
assert.equal(evidenceProject({}, {project:"SYSTEM"}),"SYSTEM");
assert.equal(evidenceRecent(e,now),true);
assert.equal(evidenceRecent({...e,time:"2026-12-03T00:00:00Z"},now),false);
assert.equal(evidenceTimeKey({time:"2026-12-04"}),null);
assert.equal(evidenceTimeKey({time:e.time}),Date.parse(e.time));
const rows=[{title:"unknown",time:null},{title:"old",time:1},{title:"new",time:2}];
assert.deepEqual(evidenceSort(rows,"newest",x=>x.time,x=>x.title).map(x=>x.title),["new","old","unknown"]);
assert.deepEqual(evidenceSort(rows,"oldest",x=>x.time,x=>x.title).map(x=>x.title),["old","new","unknown"]);
"""
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fixture.cjs"
            script.write_text(text[start:end] + "\n" + fixture)
            subprocess.run(["node", str(script)], check=True, capture_output=True)

    def test_light_catalog_layout_and_chip_interaction(self):
        text = (DASH / "template.html").read_text()
        self.assertIn('name="color-scheme" content="light"', text)
        self.assertIn('grid-template-areas:"header header" "sidebar content"', text)
        self.assertIn('grid-template-columns:repeat(3,minmax(0,1fr))', text)
        self.assertIn('catalogStrip(timelineTeam', text)
        self.assertIn('catalogStrip(workTeam', text)
        self.assertIn('work-catalog-grid', text)
        start, end = text.index("function catalogStrip("), text.index("function tickerPanel()")
        fixture = r"""
const assert = require("node:assert/strict");
const discussions={teams:[{id:"UX/UI",name:"UX/UI"},{id:"SYSTEM",name:"시스템"}]};
function el(tag,text,cls){return {tag,text,cls,dataset:{},children:[],attrs:{},append(x){this.children.push(x)},setAttribute(k,v){this.attrs[k]=v}}}
function btn(text,fn,cls){const b=el("button",text,cls);b.onclick=fn;return b}
let selection="UX/UI";
const strip=catalogStrip(selection,id=>selection=id);
assert.equal(strip.children.length,3);
assert.equal(strip.children[1].attrs["aria-pressed"],"true");
strip.children[2].onclick();
assert.equal(selection,"SYSTEM");
assert.equal(strip.children[2].attrs["aria-pressed"],"true");
assert.equal(strip.children[1].attrs["aria-pressed"],"false");
strip.children[0].onclick();
assert.equal(selection,"");
assert.equal(strip.children[0].attrs["aria-pressed"],"true");
"""
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "catalog.cjs"
            script.write_text(text[start:end] + "\n" + fixture)
            subprocess.run(["node", str(script)], check=True, capture_output=True)

    def test_existing_live_sanitizer(self):
        subprocess.run(["node", "--test", str(DASH / "api/live.test.cjs")], check=True, capture_output=True)

    def test_preserve_routes_and_auth_boundary(self):
        text = (DASH / "template.html").read_text()
        for literal in ('fetch("./api/live",{cache:"no-store",credentials:"same-origin"',
                        'fetch("./live-events.json",{cache:"no-store",credentials:"same-origin"',
                        '["snapshot.json","discussions.json"]', 'desktopNav','mobileNav','hashchange',
                        'liveAutoPaused=true', 'liveCurrentRecords=j.events.slice()',
                        'liveRequested&&!liveAutoPaused', '프로젝트 미기록', '발언 원문 아님'):
            self.assertIn(literal,text)
        self.assertNotIn("AIBUS_GITHUB_READ_TOKEN",text)
        self.assertEqual(text.count("__SNAPSHOT__"),1)
        self.assertEqual(text.count("__DISCUSSIONS__"),1)

if __name__ == "__main__":
    unittest.main()

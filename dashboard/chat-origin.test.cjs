const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");

const marker = 'function chatOrigin(';
function getFooterFactory(filename) {
  const html = readFileSync(new URL(filename, 'file://' + __dirname + '/'), "utf8");
  const start = html.indexOf(marker);
  assert.notEqual(start, -1, "chat must render a real origin footer");
  const end = html.indexOf("\nfunction ", start + 1);
  assert.ok(end > start);
  const el = (tag,text,cls) => ({
    tag,text,cls,children:[],append(...nodes){this.children.push(...nodes);}
  });
  assert.match(html, /room\.append\(m,chatOrigin\(t\)\)/);
  return runInNewContext(html.slice(start,end) + "\nchatOrigin", { el,
    link: (href,text) => ({tag:"a", href,text}) });
}

const base = "https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/";
const thread = (...sources) => ({messages:sources.map(source=>({source}))});
for (const filename of ["template.html","index.html","chat.html"]) {
  test(filename + ": verified run opens the exact original, read-only", () => {
    const footer = getFooterFactory(filename)(thread(base+"123",base+"123", ""));
    assert.match(footer.children[0].text,/GitHub Actions.*읽기 전용/);
    assert.equal(footer.children[2].href,base+"123");
    assert.equal(footer.children[2].text,"원본 작업 보기 ↗");
  });
  test(filename + ": mixed runs do not invent one origin", () => {
    const footer = getFooterFactory(filename)(thread(base+"123",base+"456"));
    assert.match(footer.children[0].text,/저장된 대화.*읽기 전용/);
    assert.equal(footer.children.length,2);
  });
  test(filename + ": unverified sources do not become original-work links", () => {
    for (const source of [null, "https://github.com/other/repo/actions/runs/12",
      "https://github.com@example.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/12",
      base+"12?token=ignored", base+"12#fragment", base+"12/jobs/34",
      "https://docs.google.com/document/d/123/edit"]) {
      assert.equal(getFooterFactory(filename)(thread(source)).children.length,2);
    }
  });
}

test("stored HARU chats show actual evidence or an honest fallback", () => {
  const archived = JSON.parse(readFileSync(__dirname + "/discussions.json", "utf8"));
  const footer = getFooterFactory("chat.html");
  const recorded = archived.threads.find(t => t.id === "PREVIEW-20261204-01");
  assert.equal(footer(recorded).children[2].href, base + "47314944502");
  const noRun = archived.threads.find(t => t.id === "EXP-20261204-01");
  assert.equal(footer(noRun).children.length, 2);
});

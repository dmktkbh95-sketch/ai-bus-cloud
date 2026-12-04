// Read-only, same-origin endpoint. Vercel all-deployment authentication must remain enabled.
const fixedUrl="https://api.github.com/repos/dmktkbh95-sketch/ai-bus-cloud/contents/dashboard/live-events.json?ref=live-feed";
const kinds=new Set(["started","response","completed","blocked","review","heartbeat"]);
function sanitize(doc){
 if(doc?.version!==1||!Array.isArray(doc.events)||doc.events.length>100)throw Error("bad schema");
 const seen=new Set();
 return doc.events.map(e=>{
  if(!e||typeof e.id!=="string"||!e.id||e.id.length>160||seen.has(e.id)||typeof e.run_id!=="string"||e.run_id.length>160||!kinds.has(e.kind)||typeof e.agent!=="string"||e.agent.length>60||typeof e.summary!=="string"||e.summary.length>1000||!Number.isFinite(Date.parse(e.time)))throw Error("bad event");
  seen.add(e.id);
  if(e.title!==undefined&&(typeof e.title!=="string"||e.title.length>100||/[\r\n]/.test(e.title)))throw Error("bad title");
  if(/(?:sk-|AIza|gsk_|ghp_|github_pat_|sk-or-)[A-Za-z0-9_-]{12,}/.test(e.summary+" "+(e.title||"")))throw Error("secret pattern");
  let source="";
  if(typeof e.source==="string"&&e.source){let u=new URL(e.source);if(u.protocol!=="https:"||!["github.com","docs.google.com","drive.google.com"].includes(u.hostname)||u.username||u.password||u.searchParams.has("token"))throw Error("bad source");source=u.href;}
  return {id:e.id,run_id:e.run_id,time:new Date(e.time).toISOString(),agent:e.agent,kind:e.kind,summary:e.summary,source,...(e.title?{title:e.title}:{})};
 }).sort((a,b)=>a.time.localeCompare(b.time));
}
async function handler(req,res){
 res.setHeader("Cache-Control","private, no-store");res.setHeader("X-Content-Type-Options","nosniff");
 if(req.method!=="GET"){res.setHeader("Allow","GET");return res.status(405).json({status:"method_not_allowed"});}
 const token=process.env.AIBUS_GITHUB_READ_TOKEN;
 const fail=(status,upstream_status)=>{console.info("AIBUS_LIVE "+status+(upstream_status?" "+upstream_status:""));return res.status(503).json({status,...(upstream_status?{upstream_status}:{})});};
 if(!token)return fail("not_configured");
 try{
  const response=await fetch(fixedUrl,{headers:{Authorization:"Bearer "+token,Accept:"application/vnd.github.raw+json","X-GitHub-Api-Version":"2022-11-28"},redirect:"error",signal:AbortSignal.timeout(5000)});
  if(!response.ok)return fail("github_read_failed",response.status);
  const text=await response.text();if(text.length>200000)return fail("source_too_large");
  let doc;try{doc=JSON.parse(text);if(doc?.encoding==="base64"&&typeof doc.content==="string"){doc=JSON.parse(Buffer.from(doc.content,"base64").toString("utf8"));}}catch{return fail("source_parse_failed");}
  let events;try{events=sanitize(doc);}catch{return fail("source_validation_failed");}
  console.info("AIBUS_LIVE connected "+events.length);
  return res.status(200).json({status:"connected",checked_at:new Date().toISOString(),events});
 }catch{return fail("source_network_failed");}
}
module.exports=handler;module.exports.sanitize=sanitize;

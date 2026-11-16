
"use strict";
const $=(s,el=document)=>el.querySelector(s);
const $$=(s,el=document)=>[...el.querySelectorAll(s)];
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pid=()=>localStorage.getItem("replica_project")||"";
const num=(v,d=0)=>Number.isFinite(Number(v))?Number(v):d;
const pct=v=>Math.max(0,Math.min(100,num(v)));
const time=s=>{s=num(s);return `${String(Math.floor(s/60)).padStart(2,"0")}:${String(Math.floor(s%60)).padStart(2,"0")}`;};
const TYPE={character:"人物",scene:"场景",prop:"道具"};
const STAGES=[{"key":"probe","name":"解封装与探测"},{"key":"shots","name":"镜头切分"},{"key":"asr","name":"语音转写与对齐"},{"key":"face","name":"人脸检测与嵌入"},{"key":"cluster","name":"实体聚类与参考图"},{"key":"merge","name":"镜头卡片合并"},{"key":"scene","name":"场景聚类与拉片骨架"},{"key":"props","name":"道具检测与参考图"},{"key":"vlm","name":"剧情描述与外观锚点"}];
const VIEWS=[{key:"analysis",no:"01",name:"上传解析"},{key:"entities",no:"02",name:"实体确认"},{key:"refgen",no:"03",name:"参考图生成"},{key:"story",no:"04",name:"剧情与镜头"},{key:"render",no:"05",name:"生成与成片"}];
let current="analysis",timer=null,routeToken=0,projects=[],CFG=null,lastAnalysisKey="";
let entityType="all",entityState="all",entityData=null,refData=null,storyData=null,renderData=null;
let dryRun=false,storyDryRun=false,selected=new Set(),refPolling=false,storyPolling=false,renderPolling=false;
const media=rel=>rel?"/media/"+String(rel).split("/").map(encodeURIComponent).join("/")+"?project="+encodeURIComponent(pid()):"";
async function api(path,opt={}){
  const r=await fetch(path,{method:opt.method||"GET",headers:{"Content-Type":"application/json","X-Project-Id":pid(),...(opt.headers||{})},body:opt.body!==undefined?JSON.stringify(opt.body):undefined});
  const raw=await r.text();let data=null;try{data=raw?JSON.parse(raw):{};}catch{data={raw};}
  const p=r.headers.get("X-Project-Id");if(p)localStorage.setItem("replica_project",p);
  if(!r.ok){const detail=data&&(data.error||data.detail);throw new Error(typeof detail==="string"?detail:detail?JSON.stringify(detail):`HTTP ${r.status}`);}
  return data||{};
}
function toast(message,bad=false){const el=document.createElement("div");el.className="toast"+(bad?" bad":"");el.textContent=message;$("#toasts").appendChild(el);setTimeout(()=>el.remove(),3200);}
function zoom(src,title){$("#zoom-img").src=media(src);$("#zoom-title").textContent=title||"素材预览";$("#zoom-dialog").showModal();}
window.zoom=zoom;
$("#zoom-dialog").addEventListener("click",e=>{const d=e.currentTarget,r=d.getBoundingClientRect();if(e.target===d&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))d.close();});
function stopTimer(){if(timer){clearInterval(timer);timer=null;}}
function go(view){if(current===view&&view!=="settings")return;stopTimer();lastAnalysisKey="";current=view;route();}
window.go=go;
function renderNav(){
  $("#nav").innerHTML='<div class="nav-label overline">Workflow / 创作流程</div>'+VIEWS.map(v=>`<button class="nav-item ${current===v.key?"on":""}" onclick="go('${v.key}')"><span class="n">${v.no}</span><span class="t">${v.name}</span><span class="tick"></span></button>`).join("");
  const name=current==="settings"?"系统设置":VIEWS.find(v=>v.key===current)?.name||"";
  $("#crumb-current").textContent=name;$("#settings-btn").classList.toggle("on",current==="settings");
}
function pageHead(no,title,desc,actions=""){return `<div class="page-head"><div><div class="page-index">${no}</div><h1 class="page-title">${title}</h1><p class="page-desc">${desc}</p></div><div class="head-actions">${actions}</div></div>`;}
function stats(items){return `<div class="stats">${items.map(x=>`<div class="stat"><div class="stat-label">${esc(x[0])}</div><div class="stat-value">${esc(x[1])}${x[2]?` <small>${esc(x[2])}</small>`:""}</div></div>`).join("")}</div>`;}
function empty(text){return `<div class="panel empty">${esc(text)}</div>`;}
async function loadProjects(){
  try{const r=await api("/api/projects");projects=r.projects||[];
    if(!pid()&&r.active)localStorage.setItem("replica_project",r.active);
    if(!pid()&&projects[0])localStorage.setItem("replica_project",projects[0].id);
    $("#project-select").innerHTML=projects.map(p=>`<option value="${esc(p.id)}" ${p.id===pid()?"selected":""}>${esc(p.name||p.id)}</option>`).join("");
    $("#conn-dot").classList.remove("bad");$("#conn-text").textContent="LOCAL / CONNECTED";
  }catch(e){$("#conn-dot").classList.add("bad");$("#conn-text").textContent="CONNECTION ERROR";toast(e.message,true);}
}
$("#project-select").addEventListener("change",e=>{localStorage.setItem("replica_project",e.target.value);selected.clear();stopTimer();route();});
$("#new-project").addEventListener("click",()=>{$("#project-name").value="";$("#project-dialog").showModal();setTimeout(()=>$("#project-name").focus(),30);});
$("#project-form").addEventListener("submit",async e=>{e.preventDefault();try{const r=await api("/api/projects",{method:"POST",body:{name:$("#project-name").value.trim()||undefined}});localStorage.setItem("replica_project",r.id);$("#project-dialog").close();selected.clear();await loadProjects();current="analysis";await route();toast("新项目已建立");}catch(err){toast(err.message,true);}});
$("#settings-btn").addEventListener("click",()=>go("settings"));
async function route(silent){
  const token=++routeToken;renderNav();
  /* silent=true 是轮询用的静默刷新：不清空主区。
     之前每次轮询都先把 #main 换成「读取项目数据」，再整块重绘，
     2.5 秒一次的白屏就是用户看到的「闪」。 */
  if(!silent)$("#main").innerHTML='<div class="empty loading">读取项目数据</div>';
  try{if(current==="analysis")await viewAnalysis(token);else if(current==="entities")await viewEntities(token);else if(current==="refgen")await viewRefgen(token);else if(current==="story")await viewStory(token);else if(current==="render")await viewRender(token);else await viewSettings(token);}
  catch(e){if(token===routeToken)$("#main").innerHTML=pageHead("ERROR","数据读取中断","请检查本地服务与当前项目状态。")+empty(e.message);}
}
function logText(l){return typeof l==="string"?l:(l.text||l.message||JSON.stringify(l));}
function logHtml(logs){return (logs||[]).map(l=>{const t=logText(l);const cls=/失败|错误|✗|error/i.test(t)?"err":/完成|成功|✓/.test(t)?"ok":"";return `<div class="log-line ${cls}">${esc(t)}</div>`;}).join("")||'<div class="log-line">等待流水线输出…</div>';}
function sourceProject(){return projects.find(p=>p.id===pid())||{};}
async function viewAnalysis(token){
  const a=await api("/api/analysis");if(token!==routeToken)return;
  /* 数据没变就不重绘。#main 整块 innerHTML 重建会让进度条回零、
     日志重排、按钮闪烁——轮询期间看起来就是「一闪一闪」。 */
  const akey=JSON.stringify([a.status,Math.round(num(a.progress)),a.counts,a.error,
    (a.stages||[]).map(s=>[s.status,s.message,num(s.progress)]),(a.logs||[]).length]);
  if(akey===lastAnalysisKey&&$("#analysis-logs")){
    if(!(a.running||a.status==="running"))stopTimer();
    return;
  }
  lastAnalysisKey=akey;
  const running=a.running||a.status==="running",stages=STAGES.map((base,i)=>({...base,...(a.stages||[]).find(s=>s.key===base.key)||a.stages?.[i]||{}}));
  const c=a.counts||{},p=sourceProject(),progress=pct(a.progress);
  const failed=a.status==="failed";
  $("#main").innerHTML=pageHead("01 / INGEST & DECONSTRUCT","上传解析","将原片拆解为可计算的叙事单元。九阶段流水线直接读取本地素材，日志与进度实时回传。",`<button class="btn" onclick="go('entities')">实体确认 →</button>${failed?'<button class="btn" id="analysis-reset">清除失败状态</button>':""}<button class="btn btn-primary" id="analyze-btn" ${running?"disabled":""}>${running?"解析进行中":a.status==="done"?"重新解析":"开始解析"}</button>`)+
    stats([["SOURCE FRAMES","VIDEO","输入"],["SHOTS",c.shots||0,"镜头"],["ENTITIES",c.entities||0,"实体"],["PIPELINE",`${Math.round(progress)}%`,a.status==="done"?"已完成":running?"运行中":"待执行"]])+
    `<section class="panel upload-layout"><div class="upload-zone" id="upload-zone"><div class="upload-glyph"></div><div class="upload-title">将原片置入解析队列</div><div class="upload-sub">拖放视频至此，或 <span class="upload-link" id="choose-file">浏览本地文件</span></div><div class="upload-sub">MP4 / MOV / MKV / WEBM / AVI / M4V</div><input type="file" id="video-file" accept="video/*" class="hidden"></div><div class="source-info"><div class="overline">Source manifest / 源文件</div><div class="source-name" id="source-name">${esc(p.name||p.id||"当前项目")}</div><div class="source-path" id="source-path">${esc(p.source_path||"尚未上传视频")}</div><div class="source-bottom"><span class="badge ${p.source_path?"ok":"warn"}" id="source-badge">${p.source_path?"素材已挂载":"等待素材"}</span><div class="faint" style="font-size:10px;margin-top:8px">文件保存在当前项目的独立空间</div></div></div></section>
    <section class="panel"><div class="panel-head"><div class="panel-title"><span class="section-no">A.01</span>九阶段解析矩阵</div><span class="badge ${a.error?"bad":running?"run":a.status==="done"?"ok":""}">${esc(a.error?"异常中断":running?"实时处理中":a.status==="done"?"全部完成":"等待启动")}</span></div><div class="progress-track"><i style="width:${progress}%"></i></div><div class="pipeline-layout"><div class="stages">${stages.map((s,i)=>{const st=s.status||"queued";return `<div class="stage ${esc(st)}"><div class="stage-top"><span class="stage-no">${String(i+1).padStart(2,"0")}</span><span class="stage-state"></span></div><div class="stage-name">${esc(s.name)}</div><div class="stage-detail" title="${esc(s.message||s.detail||s.tool||"")}">${esc(s.message||s.detail||(st==="done"?"阶段完成":st==="running"?"正在处理":"等待上游"))}</div><div class="progress-line"><i style="width:${pct(st==="done"?100:s.progress)}%"></i></div></div>`;}).join("")}</div><div class="log-panel"><div class="panel-head"><span class="panel-title">实时运行日志</span><span class="mono faint">${(a.logs||[]).length} LINES</span></div><div class="logs" id="analysis-logs">${logHtml(a.logs)}</div></div></div></div>${a.error?`<div class="note-strip" style="margin-top:16px">${esc(a.error)}</div>`:""}`;
  $("#analyze-btn").onclick=startAnalyze;bindUpload();
  if($("#analysis-reset"))$("#analysis-reset").onclick=resetAnalysisState;
  const logs=$("#analysis-logs");logs.scrollTop=logs.scrollHeight;
  /* 关键：只有真的在跑才轮询，跑完必须 stopTimer。
     之前失败/完成时定时器不停，每 2.5 秒重绘一次主区，
     页面持续「闪」，看起来就像卡在那儿不动。 */
  stopTimer();
  if(running)timer=setInterval(()=>{if(current==="analysis")route(true);},2500);
}
async function resetAnalysisState(){
  try{await api("/api/analysis/reset",{method:"POST",body:{}});lastAnalysisKey="";toast("已清除失败状态，可以重新解析");await route(true);}
  catch(e){toast(e.message,true);}
}
function bindUpload(){const zone=$("#upload-zone"),file=$("#video-file");zone.onclick=e=>{if(!e.target.closest("button"))file.click();};file.onchange=()=>{if(file.files[0])uploadVideo(file.files[0]);};zone.ondragover=e=>{e.preventDefault();zone.classList.add("drag");};zone.ondragleave=()=>zone.classList.remove("drag");zone.ondrop=e=>{e.preventDefault();zone.classList.remove("drag");if(e.dataTransfer.files[0])uploadVideo(e.dataTransfer.files[0]);};}
async function uploadVideo(file){
  const fd=new FormData();fd.append("file",file);$("#source-name").textContent=file.name;$("#source-path").textContent="正在写入项目存储…";$("#source-badge").className="badge run";$("#source-badge").textContent="上传中";
  try{const r=await fetch("/api/upload",{method:"POST",headers:{"X-Project-Id":pid()},body:fd});const d=await r.json();if(!r.ok)throw new Error(d.detail||d.error||"上传失败");toast(`已上传 ${d.name||file.name}，可开始解析`);await loadProjects();await route();}
  catch(e){toast(e.message,true);await route();}
}
async function startAnalyze(){try{await api("/api/analyze",{method:"POST",body:{}});toast("九阶段解析已启动");await route();}catch(e){toast(e.message,true);}}
function orderedRefs(e){const refs=[...(e.ref_images||[])];if(e.type==="character")refs.sort((a,b)=>{const an=a.split("/").pop().startsWith(e.id+"_")?0:1,bn=b.split("/").pop().startsWith(e.id+"_")?0:1;return an-bn;});return refs;}
function primaryRef(e){return orderedRefs(e)[0]||"";}
function entityCard(e){
  const refs=orderedRefs(e),state=e.discarded?"已丢弃":e.confirmed?"已确认":"待确认";
  return `<article class="entity-card ${e.discarded?"discarded":e.confirmed?"confirmed":""}"><div class="entity-head"><div><div class="entity-name">${esc(e.name||e.id)}</div><div class="entity-id">${esc(e.id)} / ${TYPE[e.type]||esc(e.type)}</div></div><span class="badge ${e.discarded?"bad":e.confirmed?"ok":"warn"}">${state}</span></div><div class="frames">${refs.length?refs.slice(0,3).map((r,i)=>`<div class="frame" onclick="zoom('${esc(r)}','${esc(e.name||e.id)} · 原片截帧')"><img src="${media(r)}" alt="${esc(e.name)} 原片截帧 ${i+1}" loading="lazy"><span class="frame-label">F${String(i+1).padStart(2,"0")}</span></div>`).join(""):'<div class="empty" style="grid-column:1/-1;padding:28px">无原片截帧</div>'}</div><div class="entity-meta">${(e.quality_flags||[]).length?esc(e.quality_flags.join(" · ")):`${(e.frame_refs||[]).length} 个关联镜头 · ${(e.candidate_pool||[]).length} 个候选帧`}</div><div class="entity-actions">${e.discarded?`<button class="btn btn-sm" data-action="undiscard" data-id="${esc(e.id)}">恢复实体</button>`:e.confirmed?`<button class="btn btn-sm" data-action="unconfirm" data-id="${esc(e.id)}">撤销确认</button><button class="btn btn-sm" data-action="discard" data-id="${esc(e.id)}">丢弃</button>`:`<button class="btn btn-sm btn-signal" data-action="confirm" data-id="${esc(e.id)}">确认实体</button><button class="btn btn-sm btn-danger" data-action="discard" data-id="${esc(e.id)}">丢弃</button>`}<span class="spacer"></span><span class="mono faint">${esc(e.type?.toUpperCase()||"")}</span></div></article>`;
}
function renderEntities(){
  const d=entityData||{},all=d.entities||[],pending=d.pending||all.filter(e=>!e.confirmed&&!e.discarded).map(e=>e.id),done=all.length-pending.length;
  $("#main").innerHTML=pageHead("02 / ENTITY REGISTRY","实体确认","核对人物、场景与道具的原片截帧。确认进入生成注册表；丢弃仅排除参与，不删除原始数据。",`<button class="btn" id="confirm-rest" ${!pending.length?"disabled":""}>确认其余 ${pending.length} 项</button><button class="btn btn-primary" onclick="go('refgen')" ${pending.length?"disabled":""}>参考图生成 →</button>`)+stats([["REGISTRY",all.length,"实体"],["CHARACTERS",(d.totals||{}).character||all.filter(e=>e.type==="character").length,"人物"],["SCENES",(d.totals||{}).scene||all.filter(e=>e.type==="scene").length,"场景"],["PROCESSED",`${done}/${all.length}`,"已处理"]])+`<div class="panel toolbar"><span class="overline">Type</span>${[["all","全部"],["character","人物"],["scene","场景"],["prop","道具"]].map(x=>`<button class="filter ${entityType===x[0]?"on":""}" data-type="${x[0]}">${x[1]}</button>`).join("")}<span style="width:1px;height:20px;background:var(--line)"></span>${[["all","全部状态"],["pending","待处理"],["confirmed","已确认"],["discarded","已丢弃"]].map(x=>`<button class="filter ${entityState===x[0]?"on":""}" data-state="${x[0]}">${x[1]}</button>`).join("")}<span class="spacer"></span><span class="mono faint">${done} / ${all.length} RESOLVED</span></div><div class="entity-grid" id="entity-grid"></div>`;
  const list=all.filter(e=>(entityType==="all"||e.type===entityType)&&(entityState==="all"||entityState==="pending"&&!e.confirmed&&!e.discarded||entityState==="confirmed"&&e.confirmed||entityState==="discarded"&&e.discarded));
  $("#entity-grid").innerHTML=list.length?list.map(entityCard).join(""):'<div class="panel empty" style="grid-column:1/-1">当前筛选下没有实体</div>';
  $$('[data-type]').forEach(b=>b.onclick=()=>{entityType=b.dataset.type;renderEntities();});$$('[data-state]').forEach(b=>b.onclick=()=>{entityState=b.dataset.state;renderEntities();});
  $$('[data-action]').forEach(b=>b.onclick=()=>entityAction(b.dataset.id,b.dataset.action,b));$("#confirm-rest").onclick=confirmRest;
}
async function viewEntities(token){entityData=await api("/api/entities");if(token!==routeToken)return;renderEntities();}
async function entityAction(id,action,button){button.disabled=true;try{await api(`/api/entities/${encodeURIComponent(id)}`,{method:"POST",body:{action}});toast(`${id} · ${action==="confirm"?"已确认":action==="discard"?"已丢弃":"状态已更新"}`);entityData=await api("/api/entities");renderEntities();}catch(e){toast(e.message,true);button.disabled=false;}}
async function confirmRest(){try{const r=await api("/api/entities/confirm-rest",{method:"POST",body:{}});toast(`已确认 ${(r.confirmed||[]).length} 个实体`);entityData=await api("/api/entities");renderEntities();}catch(e){toast(e.message,true);}}
function refItems(){const ents=(refData?.entities?.entities)||[],gen=refData?.refs?.items||[];const map=new Map(gen.map(x=>[x.id,x]));const idm=new Map(((refData?.identity?.entities)||[]).map(x=>[x.id,x]));return ents.filter(e=>!e.discarded&&e.confirmed).map(e=>({...e,generated:map.get(e.id)||e.generated||null,identity:idm.get(e.id)||null}));}
function renderRefgen(){
  const items=refItems(),status=refData?.status||{},running=status.running||status.status==="running",progress=pct(status.progress??(status.total?num(status.completed)/num(status.total)*100:0));
  const done=items.filter(e=>e.generated).length,badN=items.filter(e=>e.identity&&!e.identity.ok).length;
  $("#main").innerHTML=pageHead("03 / VISUAL ANCHORS","参考图生成","以确认后的实体为输入建立一致性锚点。人物生成正面、侧面、背面全身图与头肩特写；场景固定 16:9，同场景首图锚定后续生成。",`<label class="switch"><input type="checkbox" id="dry-run" ${dryRun?"checked":""} ${running?"disabled":""}><span class="switch-ui"></span>DRY-RUN 仅预览提示词</label><span class="badge ${dryRun?"warn":"ok"}" id="ref-mode">${dryRun?"预演模式 · 不出图":"真实生成 · 调用图片 API"}</span><button class="btn btn-primary" id="generate-btn" ${running?"disabled":""}>${running?"生成进行中":dryRun?"仅预演所选（不出图）":"真实生成所选"}</button>`)+stats([["ELIGIBLE",items.length,"实体"],["GENERATED",done,"已出图"],["PENDING",Math.max(0,items.length-done),"待生成"],["JOB PROGRESS",`${Math.round(progress)}%`,running?"运行中":"就绪"]])+`<div class="panel toolbar"><button class="filter" id="select-all">全选</button><button class="filter" id="select-none">清空选择</button>${badN?`<button class="filter" id="rebuild-bad" title="按人脸身份重选截帧，不调用 API、不产生费用">重选不符截帧 ${badN}</button>`:""}<span class="badge" id="ref-selected">${selected.size} 已选择</span><span class="spacer"></span><span class="mono faint">CHARACTER / 4 VIEWS</span><span class="mono faint">SCENE / 16:9 / FIRST-IMAGE ANCHOR</span></div>${(running||(status.status&&status.status!=="idle")||(status.logs||status.log_tail||[]).length)?`<div class="panel" id="ref-job" style="margin-bottom:16px"><div class="panel-head"><span class="panel-title">生成队列</span><span class="badge ${status.error?"bad":running?"run":"ok"}" id="ref-job-state">${esc(status.error||status.message||status.status||(running?"执行中":"已结束"))}</span></div><div class="progress-track"><i id="ref-progress-bar" style="width:${progress}%"></i></div><div class="logs" id="ref-logs" style="height:110px">${logHtml(status.logs||status.log_tail)}</div></div>`:""}<div class="ref-grid" id="ref-grid"></div>`;
  $("#ref-grid").innerHTML=items.length?items.map(refCard).join(""):'<div class="panel empty" style="grid-column:1/-1">没有可生成的已保留实体，请先完成实体确认</div>';
  $(".stats .stat:last-child .stat-value").id="ref-progress-text";
  $("#dry-run").onchange=e=>{dryRun=e.target.checked;$("#ref-mode").className=`badge ${dryRun?"warn":"ok"}`;$("#ref-mode").textContent=dryRun?"预演模式 · 不出图":"真实生成 · 调用图片 API";$("#generate-btn").textContent=dryRun?"仅预演所选（不出图）":"真实生成所选";};
  $("#generate-btn").onclick=generateRefs;$("#select-all").onclick=()=>{selected=new Set(items.map(e=>e.id));renderRefgen();};$("#select-none").onclick=()=>{selected.clear();renderRefgen();};
  $$('[data-ref-regen]').forEach(b=>b.onclick=()=>regenOne(b.dataset.refRegen,b));
  $$('[data-ref-rebuild]').forEach(b=>b.onclick=()=>rebuildRefs([b.dataset.refRebuild],b));
  if($("#rebuild-bad"))$("#rebuild-bad").onclick=()=>rebuildRefs(null,$("#rebuild-bad"));
  $$('[data-ref-select]').forEach(c=>c.onchange=()=>{c.checked?selected.add(c.dataset.refSelect):selected.delete(c.dataset.refSelect);$("#ref-selected").textContent=`${selected.size} 已选择`;c.closest(".entity-card").classList.toggle("confirmed",c.checked);});
  if(running)startRefPolling();
}
async function regenOne(id,btn){
  if(refData?.status?.running){toast("已有生成任务在运行",true);return;}
  if(btn)btn.disabled=true;
  try{const r=await api("/api/refgen/generate",{method:"POST",body:{entity_ids:[id],dry_run:dryRun}});if(r.started===false)throw new Error(r.message||"生成任务未启动");
    toast(dryRun?`${id} 预演已启动（不出图）`:`${id} 真实生成已启动`);
    refData.status={...refData.status,...r,running:true,status:"running",completed:0,failed:0,logs:[],dry_run:dryRun};renderRefgen();}
  catch(e){toast(e.message,true);if(btn)btn.disabled=false;}
}
async function rebuildRefs(ids,btn){
  if(refData?.status?.running){toast("生成进行中，稍后再重选截帧",true);return;}
  if(btn)btn.disabled=true;
  try{const r=await api("/api/entities/rebuild-refs",{method:"POST",body:ids?{entity_ids:ids,only_bad:false}:{only_bad:true}});
    const n=(r.rebuilt||[]).length,sk=(r.skipped||[]).length;
    toast(n?`已重选 ${n} 个实体的截帧${sk?`，${sk} 个跳过`:""}`:"没有需要重选的截帧，或全部跳过");
    if(sk)console.warn("rebuild skipped",r.skipped);
    const [entities,refs,identity]=await Promise.all([api("/api/entities"),api("/api/refgen"),api("/api/entities/identity").catch(()=>null)]);
    refData.entities=entities;refData.refs=refs;refData.identity=identity;renderRefgen();}
  catch(e){toast(e.message,true);if(btn)btn.disabled=false;}
}
function refFooter(e){
  const idt=e.identity,isChar=e.type==="character";
  const bad=isChar&&idt&&!idt.ok;
  const sims=(idt?.refs||[]).map(r=>r.sim).filter(v=>v!=null);
  const idBadge=isChar?`<span class="badge ${bad?"bad":"ok"}" title="${bad?esc((idt?.foreign_refs||[]).join("、")):"截帧与本人身份一致"}">${bad?"截帧不符":"身份一致"}</span>`:"";
  return `<div class="ref-footer"><input class="check" type="checkbox" data-ref-select="${esc(e.id)}" ${selected.has(e.id)?"checked":""} aria-label="选择 ${esc(e.id)}">${idBadge}<span class="spacer"></span>${isChar?`<button class="btn btn-sm" data-ref-rebuild="${esc(e.id)}" title="按人脸身份重选原片截帧，不产生费用">重选截帧</button>`:""}<button class="btn btn-sm ${bad?"btn-primary":""}" data-ref-regen="${esc(e.id)}" title="只重新生成这一个实体">重新生成</button></div>`;
}
function refCard(e){const refs=orderedRefs(e),g=e.generated,rel=g?.rel||g?.path||g?.image||g?.ref_image;return `<article class="entity-card ${selected.has(e.id)?"confirmed":""}"><div class="entity-head"><div><div class="entity-name">${esc(e.name||e.id)}</div><div class="entity-id">${esc(e.id)} / ${TYPE[e.type]||e.type}</div></div><span class="badge ${g?"ok":"warn"}">${g?"已生成":"待生成"}</span></div><div class="ref-compare"><div class="ref-side"><div class="ref-side-label"><span>BEFORE / 原片</span><span>${e.type==="character"?"CHAR":"16:9"}</span></div>${refs[0]?`<div class="ref-image ${e.type==="character"?"character":""}" onclick="zoom('${esc(refs[0])}','${esc(e.name)} · 生成前')"><img src="${media(refs[0])}" loading="lazy" alt="生成前"></div>`:'<div class="ref-image"><div class="ref-placeholder">NO SOURCE</div></div>'}</div><div class="ref-side"><div class="ref-side-label"><span>AFTER / 锚点</span><span>${e.type==="character"?"4 VIEWS":"16:9"}</span></div>${rel?`<div class="ref-image ${e.type==="character"?"character":""}" onclick="zoom('${esc(rel)}','${esc(e.name)} · 生成后')"><img src="${media(rel)}" loading="lazy" alt="生成后"></div>`:'<div class="ref-image"><div class="ref-placeholder">AWAITING OUTPUT</div></div>'}</div></div>${refFooter(e)}</article>`;}
async function viewRefgen(token){
  const [entities,refs,status,identity]=await Promise.all([api("/api/entities"),api("/api/refgen"),api("/api/refgen/status").catch(()=>({})),api("/api/entities/identity").catch(()=>null)]);if(token!==routeToken)return;
  refData={entities,refs,status,identity};const valid=new Set(refItems().map(e=>e.id));selected=new Set([...selected].filter(id=>valid.has(id)));if(!selected.size)refItems().filter(e=>e.confirmed).forEach(e=>selected.add(e.id));renderRefgen();
}
function startRefPolling(){
  stopTimer();const project=pid(),token=routeToken;
  timer=setInterval(()=>refreshRefStatus(project,token),2200);
}
async function refreshRefStatus(project,token){
  if(refPolling||current!=="refgen"||pid()!==project||token!==routeToken)return;
  refPolling=true;
  try{
    const status=await api("/api/refgen/status");if(current!=="refgen"||pid()!==project||token!==routeToken)return;
    refData.status=status;const running=status.running||status.status==="running",progress=pct(status.progress??(status.total?num(status.completed)/num(status.total)*100:0));
    if($("#ref-progress-text"))$("#ref-progress-text").textContent=`${Math.round(progress)}%`;
    if($("#ref-progress-bar"))$("#ref-progress-bar").style.width=`${progress}%`;
    if($("#ref-job-state")){$("#ref-job-state").className=`badge ${status.error?"bad":running?"run":num(status.failed)?"bad":"ok"}`;$("#ref-job-state").textContent=status.error||status.message||(running?`执行中 ${num(status.completed)}/${num(status.total)}`:status.status==="done"?`完成 ${num(status.completed)} · 失败 ${num(status.failed)}`:status.status||"已结束");}
    if($("#ref-logs")){$("#ref-logs").innerHTML=logHtml(status.logs||status.log_tail);$("#ref-logs").scrollTop=$("#ref-logs").scrollHeight;}
    if(!running){stopTimer();const refs=await api("/api/refgen");if(current!=="refgen"||pid()!==project||token!==routeToken)return;refData.refs=refs;renderRefgen();toast(num(status.failed)?`生成结束：${num(status.failed)} 项失败，请查看日志`:(status.dry_run?"预演完成：未调用图片 API，不产生图片":`真实生成完成：${num(status.completed)-num(status.failed)} 项成功`));}
  }catch(e){stopTimer();toast(`状态刷新中断：${e.message}`,true);const b=$("#generate-btn");if(b)b.disabled=false;}
  finally{refPolling=false;}
}
async function generateRefs(){
  const b=$("#generate-btn");if(!selected.size){toast("请至少选择一个实体",true);return;}if(b?.disabled||refData?.status?.running)return;
  b.disabled=true;const mode=dryRun;
  try{const r=await api("/api/refgen/generate",{method:"POST",body:{entity_ids:[...selected],dry_run:mode}});if(r.started===false)throw new Error(r.message||"生成任务未启动");toast(mode?"Dry-run 已启动：只检查提示词，不产生图片":"真实图片生成已启动，将调用图片 API");refData.status={...refData.status,...r,running:true,status:"running",completed:0,failed:0,logs:[],dry_run:mode};renderRefgen();}
  catch(e){toast(e.message,true);b.disabled=false;}
}
function renderValue(v){if(v==null||v==="")return '<span class="faint">暂无数据</span>';if(typeof v==="string"||typeof v==="number")return esc(v);return `<pre class="detail-pre">${esc(JSON.stringify(v,null,2))}</pre>`;}
function storySegments(story,shots){return story.segments||[];}
function speakerValue(s){const m=s.metadata?.speaker;return s.speaker||s.speaker_id||(m?.kind==="on_screen"?m.entity:m?.kind==="off_screen"?"画外":null)||(s.words_ts||[])[0]?.speaker||"未定";}
function shotCardLegacy(s,characters){const frames=(s.source_frames||[]).slice(0,3),speaker=speakerValue(s);const ids=[...new Set([...characters.map(e=>e.id),...(speaker.startsWith("CHAR_")?[speaker]:[])])];return `<article class="shot-card"><div class="shot-visual">${frames.length?frames.map((f,i)=>`<div class="frame" onclick="zoom('${esc(f)}','${esc(s.shot_id)} · ${["首帧","中间帧","尾帧"][i]}')"><img src="${media(f)}" alt="${esc(s.shot_id)} 关键帧" loading="lazy"><span class="frame-label">${["IN","MID","OUT"][i]}</span></div>`).join(""):'<div class="empty">无关键帧</div>'}</div><div class="shot-main"><div class="shot-title"><span class="shot-id">${esc(s.shot_id)}</span><span class="shot-time">${time(s.start_sec)} — ${time(s.end_sec)} / ${num(s.duration).toFixed(1)}s</span><span class="badge">${esc(s.shot_size_cn||s.shot_size||"未标景别")}</span><span class="badge">${esc(s.camera_move_cn||s.camera_move||"未标运镜")}</span></div><div class="shot-desc">${esc(s.frame_description||s.beat_cn||"暂无画面描述")}</div><div>${(s.entity_names||[]).map(e=>`<span class="chip">${esc(e.name||e.id)}</span>`).join("")}</div>${s.dialogue_text?`<div class="dialogue"><span class="mono signal">ASR / </span>${esc(s.dialogue_text)}</div>`:'<div class="faint" style="font-size:10px">本镜无音轨台词</div>'}</div><div class="speaker-box"><label>SPEAKER / 说话人</label><select data-speaker="${esc(s.shot_id)}">${ids.map(id=>{const en=characters.find(e=>e.id===id);return `<option value="${esc(id)}" ${speaker===id?"selected":""}>${esc(en?.name||id)} · ${esc(id)}</option>`;}).join("")}<option value="画外" ${speaker==="画外"?"selected":""}>画外</option><option value="未定" ${speaker==="未定"||!speaker?"selected":""}>未定</option></select><button class="btn btn-sm" data-save-speaker="${esc(s.shot_id)}">保存说话人</button><span class="speaker-status" id="speaker-${esc(s.shot_id)}">仅依据音轨与人物注册表指定</span></div></article>`;}
function renderStory(){
  const story=storyData?.story?.story||{},shots=storyData?.shots||{},characters=(storyData?.entities?.entities||[]).filter(e=>e.type==="character"&&!e.discarded),rows=shots.shots||[],segments=storySegments(story,shots);
  const macro=story.macroAnalysis??story.macro_analysis??story.story?.macroAnalysis;
  $("#main").innerHTML=pageHead("04 / NARRATIVE ASSEMBLY","剧情与镜头","先核对宏观剧情与段落节拍，再逐镜确认说话人。对白仅来自音轨 ASR，不读取、不生成画面字幕。",`<label class="switch"><input type="checkbox" id="story-dry" ${storyDryRun?"checked":""} ${storyData?.story?.status?.running?"disabled":""}><span class="switch-ui"></span>DRY-RUN 仅检查输入</label><span class="badge ${storyDryRun?"warn":"ok"}" id="story-mode">${storyDryRun?"预演模式 · 不写剧情":"真实生成 · 调用 VLM"}</span><button class="btn btn-primary" id="story-generate" ${storyData?.story?.status?.running?"disabled":""}>${storyData?.story?.status?.running?"剧情分析中":storyDryRun?"仅预演输入（不写剧情）":"真实生成详细剧情"}</button>`)+`${storyData?.story?.status?.status&&storyData.story.status.status!=="idle"?`<div class="note-strip" id="story-status"><span class="badge ${storyData.story.status.error?"bad":storyData.story.status.running?"run":storyData.story.status.dry_run?"warn":"ok"}" id="story-status-badge">${esc(storyData.story.status.error||(storyData.story.status.running?"正在分析全片镜头与对白，请等待":storyData.story.status.dry_run?"预演完成：未生成剧情":"详细剧情已生成"))}</span></div>`:""}<section class="panel story-banner"><div class="overline" style="margin-bottom:12px">Macro analysis / 宏观叙事</div><div class="story-macro">${renderValue(macro)}</div></section><div class="panel-head" style="padding-left:0;border-bottom:0"><div class="panel-title"><span class="section-no">B.01</span>剧情段落 / SEGMENTS</div><span class="mono faint">${segments.length} SEGMENTS</span></div><div class="segments">${segments.length?segments.map((s,i)=>`<section class="segment"><div class="segment-id">${esc(s.segment||s.id||`SEG_${String(i+1).padStart(2,"0")}`)}</div><div class="segment-title">${esc(s.title||s.name||s.summary||`剧情段落 ${i+1}`)}</div><div class="segment-text">${renderValue(s.screenplayDraft??s.detailed_plot??s.detailedPlot??s.description??s.plot??s.text??s.summary??s.keyBeats??s.beats)}</div><div class="segment-shots">${esc((s.shots||[]).join(" · ")||`${s.start_shot||""} ${s.end_shot?"— "+s.end_shot:""}`)}</div></section>`).join(""):'<div class="panel empty" style="grid-column:1/-1">尚未生成段落剧情，可使用上方按钮生成</div>'}</div><div class="note-strip">说话人选项来自已确认人物、画外与未定。禁止从画面字幕识别或推断对白。</div><div class="panel-head" style="padding-left:0"><div class="panel-title"><span class="section-no">B.02</span>镜头序列 / SHOT CARDS</div><span class="mono faint">${rows.length} SHOTS</span></div><div class="shot-list">${rows.length?rows.map(s=>shotCard(s,characters)).join(""):'<div class="panel empty">当前项目还没有镜头数据</div>'}</div>`;
  $("#story-dry").onchange=e=>{storyDryRun=e.target.checked;$("#story-mode").className=`badge ${storyDryRun?"warn":"ok"}`;$("#story-mode").textContent=storyDryRun?"预演模式 · 不写剧情":"真实生成 · 调用 VLM";$("#story-generate").textContent=storyDryRun?"仅预演输入（不写剧情）":"真实生成详细剧情";};$("#story-generate").onclick=generateStory;
  $$('[data-save-speaker]').forEach(b=>b.onclick=()=>saveSpeaker(b.dataset.saveSpeaker,b));
  if(storyData?.story?.status?.running)startStoryPolling();
}
function shotCard(s,characters,detail){
  const frames=(s.source_frames||[]).slice(0,3),speaker=speakerValue(s);
  const ids=[...new Set([...characters.map(e=>e.id),...(speaker.startsWith("CHAR_")?[speaker]:[])])];
  return `<article class="shot-card"><div class="shot-visual">${frames.length?frames.map((f,i)=>`<div class="frame" onclick="zoom('${esc(f)}','${esc(s.shot_id)} · ${["首帧","中间帧","尾帧"][i]}')"><img src="${media(f)}" alt="${esc(s.shot_id)} 关键帧" loading="lazy"><span class="frame-label">${["IN","MID","OUT"][i]}</span></div>`).join(""):'<div class="empty">无关键帧</div>'}</div><div class="shot-main"><div class="shot-title"><span class="shot-id">${esc(s.shot_id)}</span><span class="shot-time">${time(s.start_sec)} — ${time(s.end_sec)} / ${num(s.duration).toFixed(1)}s</span><span class="badge">${esc(s.shot_size_cn||s.shot_size||"未标景别")}</span><span class="badge">${esc(s.camera_move_cn||s.camera_move||"未标运镜")}</span></div><div class="shot-desc">${esc(detail?.detailedContent||s.frame_description||"尚未生成详细镜头内容")}</div>${detail?`<div class="shot-detail-meta"><b>动作</b> ${esc(detail.action||"—")}<br><b>衔接</b> ${esc(detail.transition||"—")}</div>`:""}<div>${(s.entity_names||[]).map(e=>`<span class="chip">${esc(e.name||e.id)}</span>`).join("")}</div>${s.dialogue_text?`<div class="dialogue"><span class="mono signal">ASR / </span>${esc(s.dialogue_text)}</div>`:'<div class="faint shot-no-dialogue">本镜无音轨台词</div>'}</div><div class="speaker-box"><label>说话人</label><select data-speaker="${esc(s.shot_id)}">${ids.map(id=>{const en=characters.find(e=>e.id===id);return `<option value="${esc(id)}" ${speaker===id?"selected":""}>${esc(en?.name||id)} · ${esc(id)}</option>`;}).join("")}<option value="画外" ${speaker==="画外"?"selected":""}>画外</option><option value="未定" ${speaker==="未定"||!speaker?"selected":""}>未定</option></select><button class="btn btn-sm" data-save-speaker="${esc(s.shot_id)}">保存</button><span class="speaker-status" id="speaker-${esc(s.shot_id)}">对白仅来自音轨 ASR</span></div></article>`;
}
function renderStory(){
  const story=storyData?.story?.story||{},shots=storyData?.shots||{},characters=(storyData?.entities?.entities||[]).filter(e=>e.type==="character"&&!e.discarded),rows=shots.shots||[];
  const details=new Map((story.shotDetails||[]).map(d=>[d.shotId,d]));
  $("#main").innerHTML=pageHead("04 / SHOT SEQUENCE","详细镜头序列","逐镜核对事件、人物动作、前后衔接与说话人。对白仅来自音轨 ASR，不读取画面字幕。",`<label class="switch"><input type="checkbox" id="story-dry" ${storyDryRun?"checked":""} ${storyData?.story?.status?.running?"disabled":""}><span class="switch-ui"></span>仅检查输入</label><button class="btn btn-primary" id="story-generate" ${storyData?.story?.status?.running?"disabled":""}>${storyData?.story?.status?.running?"逐镜分析中":"生成详细镜头内容"}</button>`)+`${storyData?.story?.status?.status&&storyData.story.status.status!=="idle"?`<div class="note-strip" id="story-status"><span class="badge ${storyData.story.status.error?"bad":storyData.story.status.running?"run":storyData.story.status.dry_run?"warn":"ok"}" id="story-status-badge">${esc(storyData.story.status.error||(storyData.story.status.running?"正在逐镜分析，请等待":storyData.story.status.dry_run?"预演完成：未生成内容":"详细镜头内容已生成"))}</span></div>`:""}<div class="shot-sequence-head"><b>镜头序列</b><span>${rows.length} 镜 · ${details.size} 镜已有详细内容</span></div><div class="shot-list">${rows.map(s=>shotCard(s,characters,details.get(s.shot_id))).join("")}</div>`;
  $("#story-dry").onchange=e=>{storyDryRun=e.target.checked;};
  $("#story-generate").onclick=generateStory;
  $$('[data-save-speaker]').forEach(b=>b.onclick=()=>saveSpeaker(b.dataset.saveSpeaker,b));
  if(storyData?.story?.status?.running)startStoryPolling();
}
async function viewStory(token){const [story,shots,entities]=await Promise.all([api("/api/story"),api("/api/shots"),api("/api/entities")]);if(token!==routeToken)return;storyData={story,shots,entities};renderStory();}
function startStoryPolling(){stopTimer();const project=pid(),token=routeToken;timer=setInterval(()=>refreshStoryStatus(project,token),2500);}
async function refreshStoryStatus(project,token){
  if(storyPolling||current!=="story"||pid()!==project||token!==routeToken)return;storyPolling=true;
  try{const latest=await api("/api/story");if(current!=="story"||pid()!==project||token!==routeToken)return;const st=latest.status||{};storyData.story={...storyData.story,status:st};
    if($("#story-status-badge")){$("#story-status-badge").className=`badge ${st.error?"bad":st.running?"run":st.dry_run?"warn":"ok"}`;$("#story-status-badge").textContent=st.error||(st.running?"正在逐镜分析，请等待":st.dry_run?"预演完成：未生成内容":"详细镜头内容已生成");}
    if(!st.running){stopTimer();storyData.story=latest;renderStory();toast(st.error?`逐镜分析失败：${st.error}`:st.dry_run?"预演完成：未调用 AI":`详细镜头内容已生成：${num(st.shot_details)} 镜`,!!st.error);}
  }catch(e){stopTimer();toast(`剧情状态刷新中断：${e.message}`,true);const b=$("#story-generate");if(b)b.disabled=false;}
  finally{storyPolling=false;}
}
async function generateStory(){const b=$("#story-generate");if(b?.disabled||storyData?.story?.status?.running)return;b.disabled=true;const mode=storyDryRun;try{const r=await api("/api/story/generate",{method:"POST",body:{dry_run:mode}});if(r.started===false)throw new Error(r.message||"逐镜分析未启动");toast(mode?"输入预演已启动：不会生成内容":"真实逐镜分析已启动");storyData.story={...storyData.story,status:{running:true,status:"running",dry_run:mode}};renderStory();}catch(e){toast(e.message,true);b.disabled=false;}}
async function saveSpeaker(id,button){const select=$(`[data-speaker="${CSS.escape(id)}"]`),status=$("#speaker-"+CSS.escape(id));button.disabled=true;status.textContent="正在保存…";try{await api(`/api/shots/${encodeURIComponent(id)}/speaker`,{method:"PATCH",body:{speaker:select.value}});status.textContent=`已保存：${select.value}`;status.className="speaker-status signal";toast(`${id} 说话人已保存`);}catch(e){status.textContent=e.message;status.className="speaker-status";toast(e.message,true);}finally{button.disabled=false;}}
/* ---------------- 05 生成与成片 ---------------- */
const RSTATUS={uncompiled:"未编译",pending:"待生成",running:"生成中",passed:"已生成",failed:"失败"};
function rstatusText(i){const st=i.status||"uncompiled";if(st==="passed"&&i.placeholder)return "离线占位";return st==="failed"?"失败"+(i.fail_type?" · "+i.fail_type:""):(RSTATUS[st]||st);}
function rstatusBadge(i){const st=i.status||"uncompiled";const cls=st==="passed"?(i.placeholder?"warn":"ok"):st==="failed"?"bad":st==="running"?"run":"warn";return `<span class="badge ${cls}" data-rstatus="${esc(i.shot_id)}">${esc(rstatusText(i))}</span>`;}
function qcBadge(i){
  const q=i.qc||{};
  if(i.qc_pass===true)return `<span class="badge ok">质检通过</span>`;
  if(i.qc_pass===false)return `<span class="badge bad">质检不合格${q.fail_type?" · "+esc(q.fail_type):""}</span>`;
  if(q.verdict==="unknown")return `<span class="badge warn">质检待人工</span>`;
  return `<span class="badge">未质检</span>`;
}
function renderShotRow(i){
  const video=i.video?`<video src="${esc(i.video)}?project=${encodeURIComponent(pid())}" controls preload="metadata" ${i.first_frame?`poster="${media(i.first_frame)}"`:""}></video>`
    :(i.first_frame?`<img src="${media(i.first_frame)}" alt="${esc(i.shot_id)} 原片首帧" loading="lazy">`:'<div class="ref-placeholder">NO FRAME</div>');
  const frames=[["IN",i.first_frame],["OUT",i.last_frame]].filter(x=>x[1]);
  const refs=i.video_mode==="references"
    ? ((i.refs||[]).map(r=>`<span class="chip" title="${esc(r.rel||"")}">${esc(r.name||r.entity_id)}${r.source==="original"?" · 原片":""}</span>`).join("")||'<span class="faint" style="font-size:10px">无绑定参考图</span>')
    : '<span class="chip" title="首尾帧模式：请求只带本镜首帧与尾帧，不发送任何其他参考图">首尾帧模式</span>';
  return `<article class="render-row"><div class="render-visual">${video}</div><div class="render-main"><div class="shot-title"><span class="shot-id">${esc(i.shot_id)}</span><span class="shot-time">${time(i.start)} — ${time(i.end)} / ${num(i.duration).toFixed(1)}s</span>${rstatusBadge(i)}${qcBadge(i)}</div><div class="render-frames">${frames.map(([k,f])=>`<div class="frame" onclick="zoom('${esc(f)}','${esc(i.shot_id)} · ${k==="IN"?"首帧":"尾帧"}')"><img src="${media(f)}" alt="${esc(i.shot_id)} ${k}" loading="lazy"><span class="frame-label">${k}</span></div>`).join("")}<span class="render-refs">${refs}</span></div>${i.dialogue?`<div class="dialogue"><span class="mono signal">ASR / </span>${esc(i.dialogue)}${i.speaker?` <span class="faint">· ${esc(i.speaker)}</span>`:""}</div>`:""}${i.gen_error?`<div class="note-strip" style="margin:8px 0 0">${esc(i.gen_error)}</div>`:""}${i.placeholder?`<div class="note-strip" style="margin:8px 0 0">离线占位：这一条不是 MiniMax-H3 生成的画面，仅用于跑通质检与拼接链路。</div>`:""}</div><div class="render-actions"><button class="btn btn-sm" data-rrun="${esc(i.shot_id)}" data-rtask="${esc(i.task_id||"")}">${i.status==="passed"&&!i.placeholder?"重新生成":"试生成此镜"}</button><button class="btn btn-sm" data-rqc="${esc(i.task_id||"")}" ${i.task_id?"":"disabled"}>单镜质检</button>${i.video?`<a class="btn btn-sm" href="${esc(i.video)}?project=${encodeURIComponent(pid())}" target="_blank" rel="noopener">打开产物</a>`:""}<span class="mono faint" style="font-size:10px">${esc(i.target_model||"未编译")}${i.version?" · v"+i.version:""}</span>${i.video_bytes?`<span class="mono faint" style="font-size:10px">${(num(i.video_bytes)/1024/1024).toFixed(2)} MB</span>`:""}</div></article>`;
}
function renderRender(){
  const d=renderData||{},items=d.items||[],st=d.stats||{},pg=d.progress||{},log=d.log||[],scan=d.scan||{},fin=d.final||{};
  const running=!!pg.running,progress=pg.total?pct(num(pg.done)/num(pg.total)*100):0;
  const readyAll=num(scan.ready)>=num(scan.shots)&&num(scan.shots)>0;
  const files=(fin.files||[]);
  $("#main").innerHTML=pageHead("05 / RENDER & ASSEMBLY","生成与成片","视频统一使用 MiniMax-H3 首尾帧模式生成：每镜只发本镜的首帧与尾帧，构图、机位、光线、人物形象由这两帧锁定，不发送其他参考图。可整批生成，也可单镜试生成、重生成与质检。",`<button class="btn" id="render-compile">编译任务</button><button class="btn btn-primary" id="render-run" ${running?"disabled":""}>${running?"生成中":items.length?"批量生成":"尚无镜头"}</button><button class="btn" id="render-qc" ${running||!num(st.passed)?"disabled":""}>质检全部</button><button class="btn" id="render-final" ${running||!readyAll?"disabled":""}>拼接成片</button>`)+
    stats([["SHOTS",st.shots||0,"镜头"],["REAL CLIPS",st.real||0,"真实生成"],["PLACEHOLDER",st.placeholders||0,"离线占位"],["FAILED",st.failed||0,"失败"],["READY",`${num(scan.ready)}/${num(scan.shots)}`,"可拼接"]])+
    (d.channel_error?`<div class="note-strip" style="margin-bottom:12px"><b>视频渠道不可用</b> · ${esc(d.channel_error)}<br>请在中转站为该模型开通可用通道，或换用同组内可调用的模型名；通道恢复后点「重新生成」即可，离线占位片不会计入真实出片。</div>`:"")+
    `<div class="panel toolbar"><span class="badge ${running?"run":"ok"}" id="render-state">${running?`生成中 ${num(pg.done)}/${num(pg.total)}`:"空闲"}</span><span class="mono faint">MODEL ${esc(d.model||"MiniMax-H3")}</span><span class="mono faint">首尾帧 · 每镜一组</span><span class="mono faint">参考图 · 不发送</span><span class="spacer"></span><span class="mono faint" id="render-scan">${num(scan.missing_count)?`缺 ${num(scan.missing_count)} 镜产物`:"全部镜头已有产物"} · ${num(scan.total_duration).toFixed(1)}s</span></div>`+
    (running||log.length?`<section class="panel" style="margin-bottom:12px"><div class="panel-head"><span class="panel-title">生成队列</span><span class="badge ${pg.last_error?"bad":running?"run":"ok"}">${esc(pg.last_error||(running?"执行中":"最近一批已结束"))}</span></div><div class="progress-track"><i id="render-bar" style="width:${progress}%"></i></div><div class="logs" id="render-log" style="height:104px">${logHtml(log)}</div></section>`:"")+
    (files.length?`<section class="panel" style="margin-bottom:12px"><div class="panel-head"><span class="panel-title">成片</span><span class="mono faint">${esc((fin.summary&&fin.summary.shots)||"")} SHOTS</span></div><div class="panel-body" style="display:flex;flex-wrap:wrap;gap:8px">${files.map(f=>`<a class="btn btn-sm" href="${esc(f.url)}?project=${encodeURIComponent(pid())}" target="_blank" rel="noopener">${esc(f.name)} · ${num(f.size_mb).toFixed(1)}MB</a>`).join("")}</div></section>`:"")+
    `<div class="render-list">${items.length?items.map(renderShotRow).join(""):empty("尚无镜头，请先完成上传解析")}</div>`;
  $("#render-compile").onclick=()=>renderAction("compile");
  $("#render-run").onclick=()=>renderAction("run");
  $("#render-qc").onclick=()=>renderAction("qc");
  $("#render-final").onclick=()=>renderAction("final");
  $$('[data-rrun]').forEach(b=>b.onclick=()=>renderOne(b.dataset.rrun,b.dataset.rtask,true,b));
  $$('[data-rqc]').forEach(b=>b.onclick=()=>renderQcOne(b.dataset.rqc,b));
  const el=$("#render-log");if(el)el.scrollTop=el.scrollHeight;
  if(running)startRenderPolling();
}
async function viewRender(token){const d=await api("/api/render");if(token!==routeToken)return;renderData=d;renderRender();}
function startRenderPolling(){stopTimer();const project=pid(),token=routeToken;timer=setInterval(()=>refreshRenderStatus(project,token),3000);}
async function refreshRenderStatus(project,token){
  if(renderPolling||current!=="render"||pid()!==project||token!==routeToken)return;renderPolling=true;
  try{const d=await api("/api/render");if(current!=="render"||pid()!==project||token!==routeToken)return;
    const pg=d.progress||{},running=!!pg.running,progress=pg.total?pct(num(pg.done)/num(pg.total)*100):0;
    if($("#render-state")){$("#render-state").className=`badge ${running?"run":"ok"}`;$("#render-state").textContent=running?`生成中 ${num(pg.done)}/${num(pg.total)}`:"空闲";}
    if($("#render-bar"))$("#render-bar").style.width=`${progress}%`;
    if($("#render-log")){$("#render-log").innerHTML=logHtml(d.log||[]);$("#render-log").scrollTop=$("#render-log").scrollHeight;}
    const by=new Map((d.items||[]).map(i=>[i.shot_id,i]));
    $$('[data-rstatus]').forEach(el=>{const i=by.get(el.dataset.rstatus);if(!i)return;const cls=i.status==="passed"?(i.placeholder?"warn":"ok"):i.status==="failed"?"bad":i.status==="running"?"run":"warn";el.className=`badge ${cls}`;el.textContent=rstatusText(i);});
    renderData.progress=pg;
    if(!running){stopTimer();renderData=d;renderRender();toast(pg.last_error?`生成结束，存在失败：${pg.last_error}`:"生成批次已结束");}
  }catch(e){stopTimer();toast(`生成状态刷新中断：${e.message}`,true);}
  finally{renderPolling=false;}
}
async function renderOne(shotId,taskId,force,button){
  button.disabled=true;
  try{
    if(!taskId){toast("该镜尚未编译，先编译任务");await api("/api/render/compile",{method:"POST"});}
    const tid=taskId||`TASK_${shotId}`;
    const r=await api("/api/render/run",{method:"POST",body:{task_ids:[tid],force:!!force}});
    if(r.started===false)throw new Error(r.reason||"生成未启动");
    toast(`${shotId} 已提交生成`);renderData.progress={...(renderData.progress||{}),running:true,done:0,total:1};renderRender();
  }catch(e){toast(e.message,true);button.disabled=false;}
}
async function renderQcOne(taskId,button){
  if(!taskId)return;button.disabled=true;button.textContent="质检中…";
  try{const r=await api(`/api/qc/${encodeURIComponent(taskId)}`,{method:"POST"});toast(`${taskId} 质检：${r.verdict||r.fail_type||"已完成"}`);const d=await api("/api/render");renderData=d;renderRender();}
  catch(e){toast(e.message,true);button.disabled=false;button.textContent="单镜质检";}
}
async function renderAction(kind){
  const b=kind==="compile"?$("#render-compile"):kind==="run"?$("#render-run"):kind==="qc"?$("#render-qc"):$("#render-final");
  if(b)b.disabled=true;
  try{
    if(kind==="compile"){const r=await api("/api/render/compile",{method:"POST"});toast(`已编译 ${num(r.compiled)} 条任务${num(r.with_problems)?`，${num(r.with_problems)} 条有提示`:""}`);}
    else if(kind==="run"){let r=await api("/api/render/run",{method:"POST",body:{}});
      if(r.started===false&&r.channel_down){if(!confirm(`${r.reason}\n\n仍要继续批量生成吗？`)){if(b)b.disabled=false;return;}r=await api("/api/render/run",{method:"POST",body:{confirm_offline:true}});}
      if(r.started===false)throw new Error(r.reason||"生成未启动");toast("批量生成已启动");}
    else if(kind==="qc"){const r=await api("/api/render/qc",{method:"POST",body:{retry:false}});toast(`质检完成：${r.summary?`通过 ${num(r.summary.passed)} · 不合格 ${num(r.summary.failed)}`:num(r.checked)+" 条已检"}`);}
    else{toast("正在拼接成片…");const r=await api("/api/render/finalize",{method:"POST",body:{use_source_audio:true,compile_first:false}});if(!r.ok)throw new Error((r.stages||[]).find(s=>s.status==="failed")?.error||`拼接中止于 ${r.stopped_at||"未知阶段"}`);toast(`成片已生成：${(r.final||{}).duration||""}s`);}
    const d=await api("/api/render");renderData=d;renderRender();
  }catch(e){toast(e.message,true);if(b)b.disabled=false;}
}
const KINDS=[{key:"vlm",name:"VLM 视觉语言模型",desc:"视觉理解与语义识别"},{key:"image",name:"图片生成 API",desc:"人物 / 场景 / 道具参考图"},{key:"video",name:"视频生成 API",desc:"镜头画面生成"}];
async function viewSettings(token){const r=await api("/api/config");if(token!==routeToken)return;CFG=r.config||{};renderSettings(r.path);}
function renderSettings(path){const prompts=CFG.prompts||{};$("#main").innerHTML=pageHead("SYSTEM / CONFIGURATION","设置","管理本地流水线使用的模型服务与通用提示词。配置保存后立即生效；连接测试仅查询模型列表。",`<button class="btn btn-primary" id="save-config">保存全部设置</button>`)+`<div class="settings-layout"><section class="panel"><div class="panel-head"><div class="panel-title"><span class="section-no">C.01</span>模型服务</div><span class="mono faint">${esc(path||"LOCAL CONFIG")}</span></div>${KINDS.map(k=>{const p=(CFG.providers||{})[k.key]||{};return `<div class="provider" data-kind="${k.key}"><div class="provider-head"><div><div class="provider-name">${k.name}</div><div class="faint" style="font-size:10px">${k.desc}</div></div><span class="provider-code">${k.key.toUpperCase()}</span></div><div class="form-grid"><label>Base URL</label><input data-f="base_url" value="${esc(p.base_url||"")}" placeholder="https://…"><label>API Key</label><input data-f="api_key" type="password" value="${esc(p.api_key||"")}" autocomplete="off"><label>Endpoint</label><input data-f="endpoint" value="${esc(p.endpoint||"")}"><label>模型白名单</label><input data-f="models" value="${esc((p.models||[]).join(", "))}" placeholder="model-a, model-b"><label>默认模型</label><input data-f="default_model" value="${esc(p.default_model||"")}"></div><div style="margin-top:12px"><button class="btn btn-sm" data-test="${k.key}">测试连接</button><span class="test-result" id="test-${k.key}"></span></div></div>`;}).join("")}</section><div class="form-stack"><section class="panel"><div class="panel-head"><div class="panel-title"><span class="section-no">C.02</span>通用实体提示词</div><span class="mono faint">PROMPTS</span></div>${[{key:"character",name:"人物",hint:"四视图 / 外观一致"},{key:"scene",name:"场景",hint:"16:9 / 首图锚定"},{key:"prop",name:"道具",hint:"材质与结构一致"}].map(x=>`<div class="prompt-block"><div class="prompt-title"><span>${x.name}提示词</span><span class="mono faint">${x.hint}</span></div><textarea data-prompt="${x.key}" placeholder="填写${x.name}通用生成提示词">${esc(prompts[x.key]||"")}</textarea></div>`).join("")}</section><div class="note-strip">API Key 仅保存在本地配置文件。Dry-run 不会调用付费图片或剧情生成。</div></div></div>`;
  $("#save-config").onclick=saveCfg;$$('[data-test]').forEach(b=>b.onclick=()=>testCfg(b.dataset.test,b));
}
function collectCfg(){CFG.providers=CFG.providers||{};for(const k of KINDS){const box=$(`[data-kind="${k.key}"]`),p=CFG.providers[k.key]=CFG.providers[k.key]||{};$$('[data-f]',box).forEach(el=>p[el.dataset.f]=el.dataset.f==="models"?el.value.split(/[,，\n]/).map(x=>x.trim()).filter(Boolean):el.value.trim());}CFG.prompts=CFG.prompts||{};$$('[data-prompt]').forEach(el=>CFG.prompts[el.dataset.prompt]=el.value);return CFG;}
async function saveCfg(){try{const r=await api("/api/config",{method:"POST",body:{config:collectCfg()}});if(r.saved===false)throw new Error((r.errors||[]).join("；")||"配置校验失败");toast("API 与提示词设置已保存");}catch(e){toast(e.message,true);}}
async function testCfg(kind,button){collectCfg();const out=$("#test-"+kind);button.disabled=true;out.textContent="测试中…";try{const r=await api("/api/config/test",{method:"POST",body:{kind,config:CFG}});out.textContent=r.ok?`连接正常 · ${r.ms}ms · ${r.n_models} 个模型`:`连接失败 · ${r.error||""} ${r.detail||""}`;out.style.color=r.ok?"var(--signal)":"var(--danger)";}catch(e){out.textContent=e.message;out.style.color="var(--danger)";}finally{button.disabled=false;}}
(async function init(){const sp=new URLSearchParams(location.search),q=sp.get("project");if(q)localStorage.setItem("replica_project",q);const v=sp.get("view");if(v&&VIEWS.some(x=>x.key===v))current=v;await loadProjects();await route();})();

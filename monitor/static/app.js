"use strict";

const $ = id => document.getElementById(id);
const glyphs = {
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  history: "M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5m4-1v5l3 2",
  book: "M12 6c-3-2-6-2-10-2v15q6-1 10 1 4-2 10-1V4c-4 0-7 0-10 2v14",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  play: "M6 4v16l14-8z", stop: "M5 5h14v14H5z",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0zm-2 5 6 6",
  left: "M15 5l-7 7 7 7", right: "M9 5l7 7-7 7", close: "M6 6l12 12M6 18 18 6",
  external: "M14 4h6v6M10 14 20 4M10 5H4v15h15v-6",
  all: "M2 6q0-4 10-4t10 4q0 4-10 4T2 6v12q0 4 10 4t10-4V6M2 12q0 4 10 4t10-4",
  duplicate: "M9 9h12v12H9z M5 15H3V3h12v2",
  stale: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0zm-9-5v5l4 2",
  malformed: "M12 3 2 21h20zM12 10v4m0 3v.2",
  passed: "M4 12l5 5L20 6", flask: "M9 3h6m-5 0v7L4 20h16l-6-10V3M8 14h8",
  signal: "M2 12h5l3-8 4 16 3-8h5",
  link: "M9 15l6-6m-4-2 3-3a4 4 0 0 1 6 6l-3 3m-4 4-3 3a4 4 0 0 1-6-6l3-3",
  calendar: "M3 6h18v15H3zM7 3v5m10-5v5M3 11h18",
};
const labels = {passed:"Passed", duplicate:"Duplicate", stale:"Outdated", malformed:"Malformed"};
const icon = (name, size=16) => '<svg aria-hidden="true" width="'+size+'" height="'+size+
  '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="'+glyphs[name]+'"/></svg>';
const esc = value => String(value ?? "").replace(/[&<>"']/g, c =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[c]);
const date = value => value ? new Date(value).toLocaleDateString("en-GB",
  {timeZone:"UTC",day:"numeric",month:"short",year:"numeric"}) : "—";
const time = value => value ? value.slice(11,19) : "—";
const stamp = value => value ? date(value)+" · "+time(value) : "—";
const badge = status => '<span class="tag '+status+'">'+icon(status,14)+labels[status]+'</span>';
const line = (symbol, label, value) => '<div><dt><i>'+icon(symbol)+'</i>'+label+'</dt><dd>'+value+'</dd></div>';
const empty = (message, columns) => '<tr><td class="empty" colspan="'+columns+'">'+message+'</td></tr>';

let data, fullReplay, timer, page = 1, liveServer = false, loading = false;
const pageSize = 8;
const historyView = () => location.hash === "#history";

function spark(values, id) {
  if (values.length < 2) return "";
  const max = Math.max(1,...values);
  const points = values.map((v,i) => [2 + i*102/(values.length-1), 34 - v/max*30]);
  const path = points.map(([x,y],i) => (i ? "L" : "M")+x+" "+y).join(" ");
  return '<svg class="spark" viewBox="0 0 106 40" aria-hidden="true"><defs><linearGradient id="'+id+
    '" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".22"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>'+
    '<path d="'+path+' L104 40H2Z" fill="url(#'+id+')"/><path d="'+path+'" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/></svg>';
}

function renderMetrics() {
  const names = {all:"Alerts checked",duplicate:"Duplicates",stale:"Outdated",malformed:"Malformed"};
  $("metrics").innerHTML = Object.entries(names).map(([key, title]) => {
    // Sparklines describe the same records as the cards, even when the window is full.
    const values = data.polls.slice(0,12).reverse().filter(p =>
      !data.records.length || p.id>=data.records[data.records.length-1].poll_id
    ).map(p => data.records.filter(r => r.poll_id===p.id && (key==="all" || key===r.status)).length);
    return '<button class="metric '+key+'" data-filter="'+key+'" aria-label="Filter by '+title+
      '"><span class="metric-label"><i>'+icon(key,18)+'</i>'+title+'</span><span class="line"><strong>'+
      (key==="all" ? data.total : data.counts[key])+'</strong>'+spark(values,"fill-"+key)+'</span></button>';
  }).join("");
}

function renderChart() {
  if (!data || historyView()) return;
  const polls = data.polls.slice(0,12).reverse();
  $("chartNote").textContent = polls.length ? "Last "+polls.length+" poll"+(polls.length===1?"":"s")+" · "+polls.reduce((n,p)=>n+p.flagged,0)+" flagged observations · UTC" : "";
  if (!polls.length) {
    $("chart").innerHTML = '<p class="empty">Waiting for the first poll.</p>';
    return;
  }
  const width = Math.max(240,$("chart").clientWidth);
  const step = Math.max(1,Math.ceil(Math.max(...polls.map(p=>p.checked))/3));
  const dx = (width-36)/polls.length, bar = Math.min(34,dx*.56);
  const scale = 132/(step*3);
  const stride = Math.max(1,Math.ceil(48/dx));
  let svg = '<svg viewBox="0 0 '+width+' 178" role="img" aria-label="Passed and flagged checks per poll. Full values in Poll history.">';
  for(let i=0;i<=3;i++){
    const y = 144-i*44;
    svg += '<text x="0" y="'+(y+4)+'">'+i*step+'</text><path d="M32 '+y+'H'+width+'" stroke="#dfe8eb" stroke-dasharray="4 4"/>';
  }
  polls.forEach((p,i)=>{
    const middle = 32+dx*(i+.5), x = middle-bar/2;
    const height = p.checked*scale, passed = (p.checked-p.flagged)*scale;
    const title = stamp(p.observed_at)+" · "+(p.error || (p.checked-p.flagged)+" passed, "+p.flagged+" flagged");
    svg += '<g><title>'+esc(title)+'</title>';
    if (p.error) svg += '<text x="'+middle+'" y="138" text-anchor="middle">×</text>';
    if (p.flagged) svg += '<rect x="'+x+'" y="'+(144-height)+'" width="'+bar+'" height="'+height+'" fill="#f3ae50" rx="4"/>';
    if (passed) svg += '<rect x="'+x+'" y="'+(144-passed)+'" width="'+bar+'" height="'+passed+'" fill="#12ad98" rx="3"/>';
    if (i%stride===0) svg += '<text x="'+Math.min(width-18,middle)+'" y="168" text-anchor="middle">'+time(p.observed_at).slice(0,5)+'</text>';
    svg += '</g>';
  });
  $("chart").innerHTML = svg+'</svg>';
}

function renderHealth() {
  const h = data.health;
  const states = {healthy:"Healthy",waiting:"Waiting",degraded:"Degraded",overdue:"Overdue",replay:timer?"Replaying":"Replay complete"};
  $("state").innerHTML = '<span class="tag '+h.status+'">'+states[h.status]+'</span>';
  const source = data.feed_url ? '<a href="'+esc(data.feed_url)+'" target="_blank" rel="noopener">'+esc(data.source)+icon("external",14)+'</a>' : esc(data.source);
  $("info").innerHTML = line("link","Source",source) +
    line("stale","Last check",h.last_attempt ? time(h.last_attempt)+" UTC" : "—") +
    line("passed","Last success",h.last_success ? stamp(h.last_success) : "—") +
    (data.mode==="live" ? line("calendar","Feed updated",stamp(h.source_updated)) :
      line("history","Batches processed",data.polls.length+" / "+(fullReplay || data).polls.length)) +
    line("all","Storage",esc(h.storage));
}

function filtered() {
  const query = $("search").value.toLowerCase().trim(), result = $("filter").value;
  return data.records.filter(r => (result==="all" || result===r.status || (result==="flagged" && r.status!=="passed")) &&
    [r.source_id,r.event,r.area,r.kind].join(" ").toLowerCase().includes(query));
}

function renderLog() {
  if (!data) return;
  const matches = filtered(), total = matches.length, pages = Math.max(1,Math.ceil(total/pageSize));
  page = Math.min(pages,Math.max(1,page));
  const offset = (page-1)*pageSize;
  $("rows").innerHTML = matches.slice(offset,offset+pageSize).map((r,idx) =>
    '<tr data-index="'+(offset+idx)+'"><td><button>'+esc(r.event)+'</button><small>'+esc(r.area || "Area unavailable")+
    '</small></td><td><code>'+esc(r.source_id || "—")+'</code></td><td>'+esc(r.kind || "—")+'</td><td title="'+esc(stamp(r.sent))+'">'+
    time(r.sent)+'</td><td>'+badge(r.status)+'</td><td><i>'+icon("right")+'</i></td></tr>'
  ).join("") || empty(data.total?"No matching observations. Try another filter.":"No observations recorded yet.",6);
  $("matchCount").textContent = total;
  $("range").textContent = total ? (offset+1)+"–"+Math.min(offset+pageSize,total)+" of "+total+" observations" : "0 observations";
  $("page").textContent = page+" / "+pages;
  $("previous").disabled = page===1;
  $("next").disabled = page===pages;
  for(const btn of document.querySelectorAll(".metric")) {
    btn.setAttribute("aria-pressed",btn.dataset.filter!=="all" && btn.dataset.filter===$("filter").value ? "true" : "false");
  }
}

function healthMessage(health) {
  const count = health.consecutive_failures;
  return health.error + (count ? " Consecutive poll failures: " + count + "." : "");
}

function render() {
  const isHistory = historyView(), isReplay = data.mode==="replay";
  $("overview").hidden = isHistory;
  $("history").hidden = !isHistory;
  for(const name of ["overview","history"]) {
    const link = $(name+"Link");
    if (isHistory===(name==="history")) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  $("mode").innerHTML = '<i>'+icon(isReplay?"flask":"signal")+'</i>'+(isReplay?"Synthetic replay":"NWS monitoring");
  $("title").textContent = isHistory ? "Poll history" : "Feed overview";
  $("subtitle").textContent = (isReplay ? "Synthetic data" : "NWS California · Latest 500 checks")+
    (data.health.last_attempt ? "  /  "+date(data.health.last_attempt) : "")+"  /  All times UTC";
  $("notice").hidden = !data.health.error;
  $("notice").textContent = data.health.error ? healthMessage(data.health)+" Displaying stored observations." : "";
  $("download").disabled = Boolean(timer);
  const back = liveServer && isReplay && !timer;
  $("run").disabled = false;
  $("run").innerHTML = '<i>'+icon(timer?"stop":back?"signal":"play")+'</i>'+(timer?"Finish replay":back?"Return to live":"Run replay");
  if (isHistory) {
    $("pollCount").textContent = data.polls.length+" most recent attempts";
    $("polls").innerHTML = data.polls.map(p => '<tr><td>'+esc(stamp(p.observed_at))+'</td><td>'+
      (p.error ? '<span class="tag degraded">Failed</span>' : '<span class="tag passed">Success</span>')+'</td><td>'+
      p.checked+'</td><td>'+p.flagged+'</td><td>'+esc(p.error || (isReplay?"Synthetic batch":"NWS snapshot"))+'</td></tr>').join("") || empty("No polls recorded.",5);
  } else {
    renderMetrics(); renderChart(); renderHealth(); renderLog();
  }
}

function message(title, html) {
  $("dialogTitle").textContent = title;
  $("content").innerHTML = html;
  $("details").showModal();
}
function inspectRow(r) {
  const findings = r.findings.length ? r.findings.map(f=>badge(f.category)+'<p>'+esc(f.message)+'</p>').join("") :
    badge("passed")+'<p>No configured rule was triggered. This result only describes message processing.</p>';
  const refs = r.references.map(ref=>line("link","References",esc(ref.id)+" · "+esc(stamp(ref.sent)))).join("");
  message("Observation details",'<h3>'+esc(r.event)+'</h3><p>'+esc(r.area)+'</p>'+findings+'<dl>'+
    line("all","Source ID",esc(r.source_id || "Unavailable"))+line("book","Message type",esc(r.kind || "Unknown"))+
    line("calendar","Updated",stamp(r.sent))+line("stale","Expires",stamp(r.expires))+
    line("history","Observed",stamp(r.observed_at))+refs+'</dl>'+
    (r.url ? '<a class="btn" target="_blank" rel="noopener" href="'+esc(r.url)+'">View NWS record '+icon("external")+'</a>' :
    '<p>'+(data.mode==="replay"?"Synthetic record · No official alert link":"Source identifier unavailable")+'</p>'));
}

async function fetchReport(path) {
  if (window.offlineReport) return window.offlineReport;
  const response = await fetch(path,{cache:"no-store"});
  if (!response.ok) {
    const error = new Error();
    if (response.status===503) error.health = await response.json();
    throw error;
  }
  return response.json();
}
function failure(error) {
  if (error?.health?.status==="degraded") {
    $("notice").hidden = false;
    $("notice").textContent = healthMessage(error.health)+" Displayed data may be out of date.";
    $("state").innerHTML = '<span class="tag degraded">Degraded</span>';
    return;
  }
  $("notice").hidden = false;
  $("notice").textContent = "Cannot reach the monitor. Displayed data may be out of date. Refresh to retry.";
  $("state").innerHTML = '<span class="tag degraded">Disconnected</span>';
}

async function refresh() {
  if (loading || timer) return;
  loading = true;
  try {
    data = await fetchReport("/api/report");
    liveServer = data.mode==="live";
    render();
  } catch (error) { failure(error); }
  finally { loading = false; }
}

function finish() {
  clearInterval(timer);
  timer = null;
  data = fullReplay;
  fullReplay = null;
  render();
}

async function run() {
  if (loading) return;
  if (timer) return finish();
  page = 1;
  $("filter").value = "all";
  $("search").value = "";
  if (liveServer && data.mode==="replay") return refresh();
  loading = true;
  try {
    fullReplay = await fetchReport("/api/replay");
    const batches = [...fullReplay.polls].reverse();
    let count = 0;
    function tick(){
      if (++count>=batches.length) return finish();
      const newest = batches[count-1];
      const records = fullReplay.records.filter(r=>r.poll_id<=newest.id);
      const counts = {passed:0,malformed:0,duplicate:0,stale:0};
      for(const r of records) counts[r.status]++;
      data = {...fullReplay, records, counts, total:records.length, polls:batches.slice(0,count).reverse(),
        health:{...fullReplay.health,last_attempt:newest.observed_at,last_success:newest.observed_at}};
      render();
    }
    timer = setInterval(tick,550);
    tick();
  } catch (error) { failure(error); }
  finally { loading = false; }
}

for (const el of document.querySelectorAll("[data-icon]")) el.innerHTML = icon(el.dataset.icon);
$("rules").onclick = () => message("Check rules",
  '<p>These checks assess feed processing. They cannot determine whether an emergency is real.</p>'+
  badge("duplicate")+'<p>Repeated revision in one snapshot or replay log. The same active item can appear in successive polls.</p>'+
  badge("stale")+'<p>Expired at observation time or superseded by a recorded update or cancellation.</p>'+
  badge("malformed")+'<p>Missing or inconsistent fields, timestamps, IDs or update references.</p>'+
  badge("passed")+'<p>No rule matched. Each row counts once. Malformed takes priority over outdated, then duplicate. Open a row to see every finding.</p>');
$("close").onclick = () => $("details").close();
$("metrics").onclick = e => {
  const button = e.target.closest("[data-filter]");
  if (button) { $("filter").value = button.dataset.filter; page = 1; renderLog(); }
};
$("rows").onclick = e => {
  const tr = e.target.closest("[data-index]");
  if(tr) inspectRow(filtered()[Number(tr.dataset.index)]);
};
$("search").oninput = $("filter").onchange = () => {page=1; renderLog();};
$("next").onclick = () => {page++; renderLog();};
$("previous").onclick = () => {page--; renderLog();};
$("run").onclick = run;
$("download").onclick = () => {
  const blob = new Blob([JSON.stringify(data,null,2)],{type:"application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "AlertIntegrity-"+data.mode+".json";
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
window.addEventListener("hashchange",()=>{ if(data) render(); });
window.addEventListener("resize",renderChart);
refresh();
if(!window.offlineReport) setInterval(()=>{if(!data || data.mode==="live") refresh();},30000);

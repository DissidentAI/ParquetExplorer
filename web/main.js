import * as duck from "@duckdb/duckdb-wasm";
import initSqlJs from "sql.js";
import {createIcons, Share2, Copy, Coffee, FolderOpen, CloudDownload, ListFilter, MonitorDown, Download,
        Table2, CodeXml, ListTree, Plus, ChevronLeft, ChevronRight} from "lucide";

createIcons({icons:{Share2, Copy, Coffee, FolderOpen, CloudDownload, ListFilter, MonitorDown, Download,
                   Table2, CodeXml, ListTree, Plus, ChevronLeft, ChevronRight}});

const $ = id => document.getElementById(id);
const el = (tag, text, cls) => {
  const item = document.createElement(tag);
  if (text != null) item.textContent = text;
  if (cls) item.className = cls;
  return item;
};
const ident = x => '"' + x.replaceAll('"','""') + '"';
const literal = x => "'" + x.replaceAll("'","''") + "'";
const fmt = n => Number(n).toLocaleString("en-US");
const size = n => n >= 1e9 ? (n/1e9).toFixed(1)+" GB" :
  n < 1e6 ? (n/1e3).toFixed(1)+" KB" : (n/1e6).toFixed(1)+" MB";
const BASE = "SELECT * FROM data", limit = 100;
let db, conn, source, visual, page, order, mode = "data", filters = [], files = [], busy = false;

async function task(message, run) {
  if (busy) return;
  busy = true;
  const start = performance.now();
  $("status").textContent = message;
  document.body.setAttribute("aria-busy","true");
  for (const elem of document.querySelectorAll("main,aside,#discover,#results")) elem.inert=true;
  try {
    const result = await run();
    $("status").textContent = result || "Ready   ·   "+fmt(Math.round(performance.now()-start))+" ms";
  } catch (e) {
    $("status").textContent = "Operation failed";
    $("error").querySelector("p").textContent = (e.message || String(e)).slice(0,1200);
    $("error").showModal();
  } finally {
    busy = false;
    document.body.removeAttribute("aria-busy");
    for (const elem of document.querySelectorAll("main,aside,#discover,#results")) elem.inert=false;
  }
}
function check(name, type, yes=true) {
  const label = el("label"), box = el("input");
  box.type="checkbox";
  box.checked=yes;
  box.value=name;
  label.title = name+" · "+type;
  label.append(box,el("span",name),el("small",type));
  return label;
}
function showMode(id) {
  mode = id;
  for (const k of ["data","schema","sql"]) $(k).setAttribute("aria-pressed",k===id);
  $("apply").disabled = id!=="data";
  $("query").hidden = id!=="sql";
  $("filters").hidden = $("rules").hidden = id!=="data";
  for (const k of ["prev","next","export","range"]) $(k).hidden = id==="schema";
  if (id==="schema") render(["Column","DuckDB type"],[],source.schema.map(c=>[c.column_name,c.column_type]),0);
  else draw();
}
function render(names,types,rows,offset) {
  const head = el("tr"), body = document.createDocumentFragment();
  head.append(el("th","#"));
  names.forEach((name,i)=>{
    const th = el("th");
    if (types.length) {
      const arrow = order?.i===i ? (order.desc?" ↓":" ↑") : "";
      const b = el("button", name+arrow);
      b.title=name+" · "+types[i]+" · Click to sort";
      b.append(el("small",types[i].toLowerCase().replace(/^decimal.*/,"decimal")));
      b.onclick=()=>task("Sorting…",()=>run(page.sql,0,{i,desc:order?.i===i && !order.desc}));
      th.append(b);
    } else th.textContent=name;
    head.append(th);
  });
  rows.forEach((record,r)=>{
    const tr=el("tr");
    tr.append(el("td",fmt(offset+r+1)));
    record.forEach((v,i)=>{
      const td=el("td",v??"NULL");
      if (v!=null) td.title=String(v);
      if (v!=null && /^(ticker|symbol)$/i.test(names[i]) && String(v).length<10) {
        td.className="center";
        td.replaceChildren(el("span",v,"symbol"));
      } else if (/(INT|DOUBLE|DECIMAL|FLOAT|REAL)/.test(types[i]||"")) td.className="num";
      tr.append(td);
    });
    body.append(tr);
  });
  document.querySelector("thead").replaceChildren(head);
  document.querySelector("tbody").replaceChildren(body);
  $("grid").querySelector(".empty")?.remove();
  if (!rows.length) $("grid").append(el("div","No matching rows","empty"));
  $("grid").scrollTop=0;
}
function draw() {
  render(page.names,page.types,page.rows,page.offset);
  $("prev").disabled=!page.offset;
  $("next").disabled=!page.more;
  $("range").textContent=page.rows.length ? "Rows "+fmt(page.offset+1)+" – "+fmt(page.offset+page.rows.length) : "0 rows";
}
async function read(sql,offset=0,sort=null) {
  sql=sql.trim().replace(/;\s*$/,"");
  if (!/^(select|with)\b/i.test(sql) || sql.includes(";"))
    throw Error("Enter one SELECT query using the table data.");
  const clause=sort?" ORDER BY "+(sort.i+1)+(sort.desc?" DESC":" ASC")+" NULLS LAST":"";
  const full="SELECT * FROM (\n"+sql+"\n) AS result"+clause;
  const schema=(await conn.query("DESCRIBE "+full)).toArray();
  const names=schema.map(c=>c.column_name);
  const types=schema.map(c=>c.column_type);
  const data=await conn.query("SELECT COLUMNS(*)::VARCHAR FROM ("+full+") q LIMIT "+(limit+1)+" OFFSET "+offset);
  const rows=data.toArray().slice(0,limit).map(r=>names.map(name=>r[name]));
  return {sql,full,names,types,rows,offset,more:data.numRows>limit};
}
async function run(sql,offset,sort=null) {
  const result=await read(sql,offset,sort);
  page=result;
  order=sort;
  draw();
}
function visualState(next,sql) {
  visual=sql;
  filters=next;
  $("editor").value=visual;
  $("value").value="";
  $("rules").replaceChildren(...filters.map((item,i)=>{
    const b=el("button",item.join(" ")+"   ×","mint");
    b.onclick=()=>apply(filters.filter((_,idx)=>idx!==i));
    return b;
  }));
  showMode("data");
}
function apply(next) {
  return task("Applying filters…",async()=>{
    const cols=[...$("columns").querySelectorAll(":checked")].map(b=>ident(b.value));
    if (!cols.length) throw Error("Select at least one column.");
    const select=cols.length===source.schema.length?"*":cols.join(", ");
    const where=next.map(([name,op,value])=>{
      const key=ident(name);
      if (op.endsWith("null")) return key+" "+op.toUpperCase();
      if (op==="contains"||op==="starts with")
        return (op==="contains"?"contains":"starts_with")+"(lower("+key+"::VARCHAR), lower("+literal(value)+"))";
      return key+" "+op+" "+literal(value);
    });
    const sql="SELECT "+select+" FROM data"+(where.length?"\nWHERE "+where.join("\n  AND "):"");
    await run(sql,0);
    visualState(next,sql);
    panel(false);
  });
}
function columns() {
  $("search").value="";
  $("columns").replaceChildren(...source.schema.map(c=>check(c.column_name,c.column_type.toLowerCase().replace(/^decimal.*/,"decimal"))));
  $("field").replaceChildren(...source.schema.map(c=>new Option(c.column_name,c.column_name)));
  $("op").selectedIndex=0;
  $("value").disabled=false;
}
const sharing=$("sharing");
const labels={"copy-badge":"Copy badge Markdown",share:"Share"};
const timers={};
function resetAction(id) {
  clearTimeout(timers[id]);
  $(id).querySelector("span").textContent=labels[id];
}
async function shareDataset(id) {
  const active=source;
  if (!active?.repo) return;
  const url="https://dissidentai.github.io/ParquetExplorer/?dataset="+active.repo;
  const share=id==="share";
  const value=share ? url : "[![Open in ParquetExplorer](https://img.shields.io/badge/Open_in_ParquetExplorer-087E70?style=for-the-badge&logo=duckdb&logoColor=white)]("+url+")";
  if (share && navigator.share) {
    try {
      await navigator.share({title:active.repo+" · ParquetExplorer",url});
      return;
    } catch (error) {
      if (error.name==="AbortError" || source!==active) return;
    }
  }
  try {
    await navigator.clipboard.writeText(value);
    if (source!==active) return;
    resetAction(id);
    $(id).querySelector("span").textContent=share?"Link copied!":"Badge copied!";
    timers[id]=setTimeout(()=>resetAction(id),2200);
  } catch {
    if (source!==active) return;
    const dialog=$("badge-fallback");
    dialog.querySelector("h3").textContent=share?"Share dataset":labels[id];
    dialog.querySelector("p").textContent=share?"Copy the selected link to share this dataset.":"Copy the selected Markdown for your dataset README.";
    $("badge-text").value=value;
    dialog.showModal();
    $("badge-text").select();
  }
}
for (const id of Object.keys(labels)) $(id).onclick=()=>shareDataset(id);

async function load(view,title,origin,detail,handles=[],repo=null) {
  await conn.query("BEGIN TRANSACTION");
  try {
    await conn.query("CREATE OR REPLACE VIEW data AS "+view);
    const schema=(await conn.query("DESCRIBE data")).toArray();
    const count=(await conn.query("SELECT count(*) AS n FROM data")).get(0).n;
    const result=await read(BASE);
    await conn.query("COMMIT");
    const previous=source?.handles||[];
    source={schema,count,handles,repo};
    page=result;
    order=null;
    for (const handle of previous) await db.dropFile(handle).catch(()=>{});
  } catch(e) {
    await conn.query("ROLLBACK").catch(()=>{});
    for (const handle of handles) await db.dropFile(handle).catch(()=>{});
    throw e;
  }
  $("origin").textContent=origin;
  for (const id of Object.keys(labels)) resetAction(id);
  sharing.hidden=!repo;
  $("copy-badge").title=repo ? "Copy the README badge for "+repo : "";
  $("share").title=repo ? "Share "+repo+" or copy its link" : "";
  $("title").textContent=$("current").textContent=title;
  $("title").title=$("current").title=title;
  $("info").textContent=fmt(source.count)+" rows   ·   "+source.schema.length+" columns   ·   "+detail;
  columns();
  visualState([],BASE);
  panel(false);
}
async function openFiles(items,remote=false) {
  if (!items.length) return;
  const handles=[];
  for (const f of items) {
    const key="pe"+crypto.randomUUID()+".parquet";
    if (remote) {
      const probe = await fetch(f.url, {headers:{Range:"bytes=0-0"}});
      if (probe.status !== 206) {
        await probe.body?.cancel();
        throw Error("The server does not support byte ranges.");
      }
      await probe.arrayBuffer();
      await db.registerFileURL(key,f.url,duck.DuckDBDataProtocol.HTTP,false);
    }
    else await db.registerFileHandle(key,f,duck.DuckDBDataProtocol.BROWSER_FILEREADER,true);
    handles.push(key);
  }
  const view="SELECT * FROM read_parquet(["+handles.map(literal).join(",")+"], union_by_name=true, hive_partitioning=false)";
  const title=items.length>1 ? items.length+" files" : items[0].name.split("/").pop();
  const detail=size(items.reduce((sum,f)=>sum+f.size,0));
  await load(view,title,remote?"Hugging Face":"Local",detail,handles,remote?items[0].repo:null);
}
function panel(on) {
  document.querySelector("aside").classList.toggle("expanded",on);
  $("panel").setAttribute("aria-expanded",on);
  $("panel").textContent=on?"Done":"Columns";
}
$("panel").onclick=()=>panel($("panel").getAttribute("aria-expanded")!=="true");
$("open").onclick=()=>$("files").click();
$("files").onchange=()=>{
  const items=Array.from($("files").files);
  $("files").value="";
  task("Opening…",()=>openFiles(items));
};
document.ondragover=e=>e.preventDefault();
document.ondrop=e=>{
  e.preventDefault();
  const items=Array.from(e.dataTransfer.files);
  if (items.length) task("Opening…",()=>openFiles(items));
};
$("all").onclick=()=>$("columns").querySelectorAll("input").forEach(i=>i.checked=true);
$("search").oninput=()=>{
  for (const i of $("columns").querySelectorAll("input"))
    i.parentElement.hidden=!i.value.toLowerCase().includes($("search").value.toLowerCase());
};
$("apply").onclick=()=>apply(filters);
$("reset").onclick=()=>{ columns(); apply([]); };
$("op").onchange=()=>$("value").disabled=$("op").value.endsWith("null");
$("filters").onsubmit=e=>{
  e.preventDefault();
  apply([...filters,[$("field").value,$("op").value,$("value").disabled?"":$("value").value]]);
};
$("query").onsubmit=e=>{e.preventDefault();task("Running SQL…",()=>run($("editor").value,0));};
$("editor").onkeydown=e=>{
  if (e.key==="Enter" && (e.ctrlKey||e.metaKey)) {e.preventDefault();$("query").requestSubmit();}
};
$("data").onclick=()=>task("Restoring filters…",async()=>{
  if (page.sql!==visual) await run(visual,0);
  showMode("data");
});
$("sql").onclick=()=>showMode("sql");
$("schema").onclick=()=>showMode("schema");
$("prev").onclick=()=>task("Reading…",()=>run(page.sql,page.offset-limit,order));
$("next").onclick=()=>task("Reading…",()=>run(page.sql,page.offset+limit,order));

$("hub").onclick=()=>$("pick").showModal();
function choices() {
  const pattern=$("find").value.toLowerCase();
  const shown=files.filter(f=>f.name.toLowerCase().includes(pattern));
  $("choices").replaceChildren(...shown.map((f,i)=>check(f.name,size(f.size),i===shown.length-1)));
  $("choices").scrollTop=$("choices").scrollHeight;
  count();
}
function selected() {
  const names=new Set([...$("choices").querySelectorAll(":checked")].map(b=>b.value));
  return files.filter(f=>names.has(f.name));
}
function count() {
  const items=selected();
  const visible=$("choices").childElementCount;
  const toggle=$("select-files");
  toggle.disabled=visible===0;
  toggle.textContent=visible && items.length===visible ? "Deselect all" :
    $("find").value ? "Select all matches" : "Select all";
  $("total").textContent=items.length+" of "+files.length+" selected · "+size(items.reduce((sum,f)=>sum+f.size,0));
  $("use").disabled=items.length===0;
}
$("select-files").onclick=()=>{
  const select=!!$("choices").querySelector("input:not(:checked)");
  for (const box of $("choices").querySelectorAll("input")) box.checked=select;
  count();
};
$("choices").onchange=count;
$("find").oninput=choices;
$("discover").onsubmit=e=>{
  e.preventDefault();
  task("Finding files…",discover);
};
async function discover() {
  $("results").hidden=true;
  const raw=$("dataset").value.trim().replace(/\/+$/,"");
  const path=raw.replace(/^(https:\/\/huggingface.co\/datasets\/|hf:\/\/datasets\/)/,"").split(/[?#]/)[0].split("/");
  const repo=path.splice(0,2).join("/");
  if(!/^[\w.-]+\/[\w.-]+$/.test(repo)||repo.includes("..")) throw Error("Enter a public dataset URL or owner/name.");
  let ref="main";
  if(["blob","resolve","tree"].includes(path[0])) { path.shift(); ref=path.shift()||"main"; }
  const prefix=decodeURIComponent(path.join("/"));
  const base="https://huggingface.co/api/datasets/"+repo;
  const info=await fetch(base+"/revision/"+encodeURIComponent(ref)+"?expand=sha");
  if (!info.ok) throw Error("Public dataset unavailable. Check the URL and revision.");
  const {sha}=await info.json();
  let url=base+"/tree/"+sha+"?recursive=true";
  const list=[];
  while (url) {
    const r=await fetch(url);
    if(!r.ok) throw Error("Unable to list dataset files.");
    for (const f of await r.json()) {
      if (f.type!=="file"||!/\.(parquet|pq)$/i.test(f.path)) continue;
      if(prefix && f.path!==prefix && !f.path.startsWith(prefix+"/")) continue;
      const encoded=f.path.split("/").map(encodeURIComponent).join("/");
      list.push({repo,name:f.path,size:f.size,url:"https://huggingface.co/datasets/"+repo+"/resolve/"+sha+"/"+encoded});
    }
    url=r.headers.get("link")?.match(/<([^>]+)>;\s*rel="next"/)?.[1];
  }
  if(!list.length) throw Error("No Parquet files found in this dataset or directory.");
  files=list.sort((a,b)=>a.name.localeCompare(b.name));
  $("results").hidden=false;
  $("find").value="";
  choices();
};
$("use").onclick=()=>{
  const items=selected();
  $("pick").close();
  task("Reading Hugging Face…",async()=>{
    try { await openFiles(items,true); }
    catch (e) { throw Error("This file could not be read remotely. Try the desktop app for files with browser access restrictions.\n"+e.message); }
  });
};

async function sqlite() {
  const SQL=await initSqlJs({locateFile:()=>new URL("sql-wasm.wasm",document.baseURI).href});
  const out=new SQL.Database();
  try {
    out.run("CREATE TABLE data ("+page.names.map(ident).join(",")+")");
    const insert=out.prepare("INSERT INTO data VALUES ("+page.names.map(()=>"?").join(",")+")");
    out.run("BEGIN");
    const stream=await conn.send("SELECT COLUMNS(*)::VARCHAR FROM ("+page.full+") q");
    for await (const batch of stream) {
      for (const r of batch.toArray()) insert.run(page.names.map(n=>r[n]));
    }
    out.run("COMMIT");
    insert.free();
    return out.export();
  } finally { out.close(); }
}
$("export").onclick=()=>$("save").showModal();
for (const b of document.querySelectorAll(".formats button")) {
  b.onclick=()=>{
    $("save").close();
    task("Exporting all results…",async()=>{
      const ext=b.textContent.toLowerCase();
      const file="result."+ext;
      const opts={csv:"FORMAT CSV, HEADER",json:"FORMAT JSON, ARRAY true",parquet:"FORMAT PARQUET, COMPRESSION ZSTD"};
      let bytes;
      if (ext==="sqlite") bytes=await sqlite();
      else {
        try {
          await conn.query("COPY ("+page.full+") TO "+literal(file)+" ("+opts[ext]+")");
          bytes=await db.copyFileToBuffer(file);
        } finally { await db.dropFile(file).catch(()=>{}); }
      }
      const a=el("a");
      a.download=file;
      a.href=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
      a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);
      return "Exported · "+file;
    });
  };
}
task("Starting DuckDB…",async()=>{
  const local=name=>new URL(name,document.baseURI).href;
  const bundle=await duck.selectBundle({
    mvp:{mainModule:local("duckdb-mvp.wasm"),mainWorker:local("duckdb-browser-mvp.worker.js")},
    eh:{mainModule:local("duckdb-eh.wasm"),mainWorker:local("duckdb-browser-eh.worker.js")}
  });
  db=new duck.AsyncDuckDB(new duck.VoidLogger(),new Worker(bundle.mainWorker));
  await db.instantiate(bundle.mainModule);
  await db.open({filesystem:{allowFullHTTPReads:true,reliableHeadRequests:false}});
  conn=await db.connect();
  const sample=()=>load("WITH prices AS (\n                SELECT i, ['NVDA','AAPL','MSFT','AMZN','META','TSLA','GOOG','AMD'][i%8+1] AS ticker,\n                       [137.40,228.18,432.54,198.42,591.28,287.77,173.21,151.38][i%8+1]::DOUBLE\n                           + sin(i/31.0)*1.3 AS base,\n                       sin(i*1.7+0.7)*0.43 AS move\n                FROM range(12480) t(i)\n            )\n            SELECT ticker,\n                   TIMESTAMP '2026-03-02 14:30:00' + (i//3120)*INTERVAL 1 DAY\n                       + ((i//8)%390)*INTERVAL 1 MINUTE AS timestamp,\n                   round(base,2)::DECIMAL(10,2) AS open,\n                   round(base+greatest(move,0)+0.12,2)::DECIMAL(10,2) AS high,\n                   round(base+least(move,0)-0.07,2)::DECIMAL(10,2) AS low,\n                   round(base+move,2)::DECIMAL(10,2) AS close,\n                   (14518 + (i*31787)%321880)::INTEGER AS volume\n            FROM prices ORDER BY i","Market sample","Demo","Synthetic market data");
  const dataset=new URLSearchParams(location.search).get("dataset");
  if (!dataset) return sample();
  $("title").textContent="Opening dataset…";
  $("origin").textContent="Hugging Face";
  $("info").textContent=dataset;
  $("current").textContent=dataset;
  $("dataset").value=dataset;
  try {
    if (!/^[\w.-]+\/[\w.-]+$/.test(dataset)) throw Error("Invalid dataset ID.");
    $("status").textContent="Finding Parquet files…";
    await discover();
    const latest=files.at(-1);
    $("status").textContent="Reading "+latest.name+"…";
    await openFiles([latest],true);
    $("info").textContent+=" · Latest of "+fmt(files.length)+" files";
    return "Choose other files via Hugging Face";
  } catch (e) {
    await sample();
    throw Error("Could not open the linked dataset. Showing the demo. Try Hugging Face to choose a file.\n"+e.message);
  }
});

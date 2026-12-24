import {build} from "esbuild";
import {copyFile, mkdir, readFile, writeFile} from "node:fs/promises";
import {createHash} from "node:crypto";
await mkdir("dist", {recursive: true});
await build({entryPoints:["main.js"], bundle:true, minify:true, outfile:"dist/app.js",
  platform:"browser", format:"esm", external:["fs","path","crypto"]});
for (const name of ["style.css","logo.svg"]) await copyFile(name,"dist/"+name);
const revision=createHash("sha256").update(await readFile("dist/app.js")).digest("hex").slice(0,12);
const html=await readFile("index.html","utf8");
const styleRevision=createHash("sha256").update(await readFile("dist/style.css")).digest("hex").slice(0,12);
await writeFile("dist/index.html",html.replace("app.js","app.js?v="+revision)
  .replace("style.css","style.css?v="+styleRevision));
for (const variant of ["mvp","eh"]) {
  for (const file of ["duckdb-"+variant+".wasm","duckdb-browser-"+variant+".worker.js"])
    await copyFile("node_modules/@duckdb/duckdb-wasm/dist/"+file,"dist/"+file);
}
await copyFile("node_modules/sql.js/dist/sql-wasm.wasm","dist/sql-wasm.wasm");

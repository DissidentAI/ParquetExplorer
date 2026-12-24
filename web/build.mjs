import {build} from "esbuild";
import {copyFile, mkdir} from "node:fs/promises";
await mkdir("dist", {recursive: true});
await build({entryPoints:["main.js"], bundle:true, minify:true, outfile:"dist/app.js",
  platform:"browser", format:"esm", external:["fs","path","crypto"]});
for (const name of ["index.html","style.css","logo.svg"]) await copyFile(name,"dist/"+name);
for (const variant of ["mvp","eh"]) {
  for (const file of ["duckdb-"+variant+".wasm","duckdb-browser-"+variant+".worker.js"])
    await copyFile("node_modules/@duckdb/duckdb-wasm/dist/"+file,"dist/"+file);
}
await copyFile("node_modules/sql.js/dist/sql-wasm.wasm","dist/sql-wasm.wasm");

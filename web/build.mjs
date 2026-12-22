import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";
const plugin = new URL('../plugin/webkanban/', import.meta.url);
const read = file => readFile(new URL(file, plugin), 'utf8');
const version = JSON.parse(await read('plugin.json')).version;
if (!version || version !== JSON.parse(await read('.codex-plugin/plugin.json')).version) {
  throw new Error('Set the same version in both plugin manifests.');
}
const license = await read('LUCIDE-LICENSE');
await build({ entryPoints:["native/native-bridge.ts"], bundle:true, platform:"node", format:"cjs", target:"node20", outfile:"../plugin/webkanban/native-bridge.cjs" });
const result = await build({ entryPoints: ["src/main.tsx"], bundle: true, minify: true, write: false, outdir: "dist", format: "iife", target: "es2022", define: { "process.env.NODE_ENV": '"production"' } });
const script = result.outputFiles.find(file => file.path.endsWith(".js")).text.replaceAll("</script", "<\\/script");
const style = result.outputFiles.find(file => file.path.endsWith(".css")).text.replaceAll("</style", "<\\/style");
await mkdir("../plugin/webkanban/ui", { recursive: true });
await writeFile("../plugin/webkanban/ui/index.html", `<!doctype html><html lang="en"><meta charset="utf-8"><title>Tidlane</title><meta name="viewport" content="width=device-width, initial-scale=1"><style>${style}</style><div id="root"></div><script>${script}</script></html>\n<!--\n${license}-->\n`);

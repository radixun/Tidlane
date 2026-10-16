import { readFileSync } from 'node:fs';
import { createRequire, Module } from 'node:module';
import { resolve } from 'node:path';
import assert from 'node:assert/strict';

const root = resolve(import.meta.dirname, '..');
const require = createRequire(resolve(root, 'web/package.json'));
const { build } = require('esbuild');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const main = resolve(root, 'web/src/main.tsx');
const result = await build({
  entryPoints:[main], bundle:true, platform:'node', format:'cjs', write:false,
  external:['react','react-dom','react-dom/*'], loader:{'.css':'empty'},
  plugins:[{name:'card-render',setup(build) {
    build.onLoad({filter:/\/main\.tsx$/},() => {
      const text = readFileSync(main,'utf8');
      return {contents:text.slice(0,text.lastIndexOf('createRoot(document.'))+'\nexport { ChatCard };',loader:'tsx'};
    });
    build.onLoad({filter:/\/bridge\.ts$/},() => ({contents:"export const APP_VERSION='test'; export const app={}; export async function call(){}; export async function openChat(){};",loader:'ts'}));
  }}],
});
const compiled = new Module(resolve(root,'web/card-render.cjs'));
compiled.filename = resolve(root,'web/card-render.cjs');
compiled.paths = [resolve(root,'web/node_modules')];
compiled._compile(result.outputFiles[0].text,compiled.filename);
const { ChatCard } = compiled.exports;
const base = {thread_id:'chat',origin_idea_id:'idea',title:'New Chat',project:'',initial_context:'Build the desktop tool.',color:0,
  run:{status:'in_progress',turn_id:null},goal:{goal:null},generation:{current:false,running:false},summary:null};
const render = card => renderToStaticMarkup(React.createElement(ChatCard,{card,boardId:'default',busy:false}));
const placeholder = 'Цель чата не указана';
let count = 0;
for (const text of [placeholder,'No chat purpose is available.','An old summary without source data.']) {
  for (const flag of [undefined,false]) {
    const html = render({...base,summary:{context:text,last_run:'No completed run.',source_turn_id:null,source_has_context:flag}});
    assert(!html.includes(text));
    assert(html.includes(base.initial_context));
    assert(html.includes('data-card-stage="context"'));
    count++;
  }
}
const valid = render({...base,summary:{context:'Build a tool for the desktop.',last_run:'No completed run.',source_turn_id:null,source_has_context:true}});
assert(valid.includes('Build a tool for the desktop.'));
assert(!valid.includes('No completed run.'));
count++;
const done = render({...base,title:'Desktop Tool',summary:{context:'Build a tool for the desktop.',last_run:'The desktop checks passed.',source_turn_id:'first'}});
assert(done.includes('The desktop checks passed.'));
assert(done.includes('Build a tool for the desktop.'));
count++;
const existing = render({...base,origin_idea_id:undefined,title:'Existing Chat',summary:{context:'Keep the existing context.',last_run:'No completed run.',source_turn_id:null}});
assert(existing.includes('Keep the existing context.'));
count++;
const raw = '<external_codex_apps_open_page>{"page_id":null}</external_codex_apps_open_page>' + ' Long source text.'.repeat(1000);
for (const generation of [{queued:true,running:false},{queued:true,running:true},{error:'Summary failed'}]) {
  const html = render({...base,origin_idea_id:undefined,title:'Added Chat',initial_context:raw,generation});
  assert(html.includes('Added Chat'));
  assert(!html.includes('external_codex_apps_open_page'));
  assert(!html.includes('Long source text.'));
  assert(!html.includes('class="card-result"'));
  count++;
}
const completeText = 'Keep all saved summary text. '.repeat(30);
assert(render({...base,summary:{context:'Purpose.',last_run:completeText,source_turn_id:'turn'}}).includes(completeText));
count++;
console.log(`PASS: ${count} card render checks. A draft keeps its request until the summary has source data.`);

import { chromium } from '/app/open-design/node_modules/.pnpm/playwright-core@1.60.0/node_modules/playwright-core/index.mjs';
import fs from 'node:fs';
const tag = process.argv[2] || 's01';
const root = new URL('..', import.meta.url).pathname;
const svg = fs.readFileSync(root + 'images/od/' + tag + '.svg', 'utf8');
const doc = '<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0}svg{display:block;width:100%;height:auto}</style></head><body>'+svg+'</body></html>';
const b = await chromium.launch({executablePath:'/root/.cache/ms-playwright/chromium-1243/chrome-linux64/chrome', args:['--no-sandbox']});
const p = await b.newPage();
const errs=[]; p.on('pageerror',e=>errs.push(String(e)));
await p.setContent(doc);
await p.waitForTimeout(800);
const r = await p.evaluate(()=>{
  const svg=document.querySelector('svg');
  return {hasSvg:!!svg, hasClock:!!(svg&&svg.getCurrentTime),
          controls:!!document.getElementById('od-controls'),
          buttons:[...document.querySelectorAll('#od-controls text')].map(t=>t.textContent),
          time: svg? svg.getCurrentTime():null};
});
console.log(JSON.stringify(r,null,1));
console.log('pageerrors:',errs);
// 点“下一步”看时钟是否跳
if(r.controls){
  const before=await p.evaluate(()=>document.querySelector('svg').getCurrentTime());
  await p.evaluate(()=>{const g=[...document.querySelectorAll('#od-controls g')];g[1].dispatchEvent(new MouseEvent('click',{bubbles:true}));});
  await p.waitForTimeout(300);
  const after=await p.evaluate(()=>({t:document.querySelector('svg').getCurrentTime(),paused:document.querySelector('svg').animationsPaused()}));
  console.log('click 下一步:',{before,after});
}
await b.close();

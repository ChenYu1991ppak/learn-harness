import { chromium } from '/app/open-design/node_modules/.pnpm/playwright-core@1.60.0/node_modules/playwright-core/index.mjs';
const b = await chromium.launch({executablePath:'/root/.cache/ms-playwright/chromium-1243/chrome-linux64/chrome', args:['--no-sandbox']});
const p = await b.newPage();
const errs=[]; p.on('pageerror',e=>errs.push(String(e)));
await p.goto('file:///root/notebooks/learn_harness/out/tutorial.html');
await p.waitForTimeout(2500);
const frames = p.frames().filter(f=>f!==p.mainFrame());
let found=0, sample=null;
for (const f of frames){
  try{
    const r = await f.evaluate(()=>({c:!!document.getElementById('od-controls'),
      b:[...document.querySelectorAll('#od-controls text')].map(t=>t.textContent)}));
    if(r.c){found++; if(!sample) sample=r.b;}
  }catch(e){}
}
console.log('iframe 总数:',frames.length,'| 含控件:',found);
console.log('样例按钮:',sample);
console.log('pageerrors:',errs.slice(0,3));
await b.close();

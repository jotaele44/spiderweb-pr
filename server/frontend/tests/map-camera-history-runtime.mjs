import { chromium } from 'playwright';
import assert from 'node:assert/strict';
const base = new URL(process.env.GUI_BASE_URL || 'http://127.0.0.1:5173');
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
// Actual MapLibre camera on the labeled offline/demo surface; no geometry or producer data claim.
const browser=await chromium.launch({...(executablePath ? {executablePath} : {}),headless:true,args:['--no-sandbox','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const p=await browser.newPage({viewport:{width:1440,height:900}});
const errors=[], mutations=[];
p.on('pageerror',e=>errors.push(e.name));
await p.route('**/*',async r=>{const u=new URL(r.request().url());if(!['GET','OPTIONS'].includes(r.request().method())){mutations.push(r.request().method());return r.abort()}return u.origin===base.origin?r.continue():r.abort()});
try{
await p.goto(new URL('/#mod=spatial',base).href,{waitUntil:'domcontentloaded'});
await p.getByRole('heading',{name:'Spatial Intelligence',exact:true}).waitFor({timeout:30000});
await p.getByRole('button',{name:'Search',exact:true}).click({timeout:15000});
const save=p.getByRole('button',{name:'Save view to URL',exact:true});
await save.waitFor({timeout:15000});
await p.locator('canvas.maplibregl-canvas').waitFor({timeout:15000});
const get=async()=>{await save.click();const map=new URL(p.url()).hash;return new URLSearchParams(map.slice(1)).get('map')?.split('/').map(Number)};
const initial=await get();assert(initial&&initial.length===5);
const zoomIn=p.getByRole('button',{name:'Zoom in',exact:true});
await zoomIn.click();
const back=p.getByRole('button',{name:'Back',exact:true}),forward=p.getByRole('button',{name:'Forward',exact:true}),home=p.getByRole('button',{name:'Home',exact:true});
const wait=async(pred)=>{const end=Date.now()+12000;while(Date.now()<end){const v=await get();if(pred(v))return v;await p.waitForTimeout(100)}throw Error('map camera did not settle')};
const near=(v,target)=>v&&Math.abs(v[0]-target[0])<=.02&&Math.abs(v[1]-target[1])<=.0001&&Math.abs(v[2]-target[2])<=.0001&&Math.abs(v[3]-target[3])<=1&&Math.abs(v[4]-target[4])<=1;
const zoomed=await wait(v=>v&&v[0]>=initial[0]+.95);
assert(await back.isEnabled());
await home.click();const homeView=await wait(v=>near(v,initial));
await back.click();await wait(v=>near(v,zoomed));
assert(await forward.isEnabled());
await forward.click();await wait(v=>near(v,homeView));
assert.equal(await p.locator('canvas.maplibregl-canvas').count(),1);
assert.deepEqual(errors,[]);assert.deepEqual(mutations,[]);
console.log('MapLibre actual camera Home/Back/Forward PASS; no geometry/source claims, no mutation.');
}finally{await browser.close()}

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
// The renderer owns one scale control. Home is enabled only after the
// viewer records its initial extent and subscribes to moveend.
await p.locator('.maplibregl-ctrl-bottom-right .maplibregl-ctrl-scale').waitFor({timeout:15000});
assert.equal(await p.locator('.maplibregl-ctrl-scale').count(),1);
await p.waitForFunction(()=>!!document.querySelector('button[title="Full extent"]:not([disabled])'));
const zoomIn=p.getByRole('button',{name:'Zoom in',exact:true});
const back=p.getByRole('button',{name:'Back',exact:true}),forward=p.getByRole('button',{name:'Forward',exact:true}),home=p.getByRole('button',{name:'Home',exact:true});
const near=(v,target)=>v&&target&&Math.abs(v[0]-target[0])<=.02&&Math.abs(v[1]-target[1])<=.0001&&Math.abs(v[2]-target[2])<=.0001&&Math.abs(v[3]-target[3])<=1&&Math.abs(v[4]-target[4])<=1;
// The URL is rounded; crossing a zoom threshold does not imply moveend or
// React's history render has completed. Require a stable full readback and
// the expected actual history control state within the existing 12s budget.
const wait=async(label,pred,nav)=>{
  const end=Date.now()+12000;let previous=null,stable=0,last=null;
  while(Date.now()<end){
    const v=await get();
    const state=[await back.isEnabled(),await forward.isEnabled()];
    last={view:v,back:state[0],forward:state[1]};
    if(v?.length===5&&v.every(Number.isFinite)&&pred(v)&&(!nav||state.every((enabled,i)=>enabled===nav[i]))){
      stable=previous&&v.every((n,i)=>n===previous[i])?stable+1:1;
      if(stable>=3)return v;
      previous=v;
    }else{stable=0;previous=null;}
    await p.waitForTimeout(100);
  }
  throw Error(label+' camera/history did not settle: '+JSON.stringify(last));
};
const initial=await wait('initial',()=>true,null);
await zoomIn.click();
const zoomTarget=[initial[0]+1,...initial.slice(1)];
const zoomed=await wait('zoom',v=>near(v,zoomTarget),[true,false]);
await home.click();
const homeView=await wait('Home',v=>near(v,initial),[true,false]);
await back.click();
await wait('Back',v=>near(v,zoomed),[true,true]);
await forward.click();
await wait('Forward',v=>near(v,homeView),[true,false]);
assert.equal(await p.locator('canvas.maplibregl-canvas').count(),1);
assert.deepEqual(errors,[]);assert.deepEqual(mutations,[]);
console.log('MapLibre actual camera Home/Back/Forward PASS; no geometry/source claims, no mutation.');
}finally{await browser.close()}

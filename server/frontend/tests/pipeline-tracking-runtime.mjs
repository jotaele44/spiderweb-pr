import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {chromium} from 'playwright';
// Run only against the isolated pipeline_browser_fixture.py launchers.
const out=process.env.EVIDENCE;
const browser=await chromium.launch({executablePath:process.env.CHROME_BIN,args:['--no-sandbox','--disable-dev-shm-usage']});
const records=[];
try {
 for(const mode of ['guest','operator']) for(const width of [390,1440]){
  const page=await browser.newPage({viewport:{width,height:900}});
  const url=fs.readFileSync(path.join(out,mode+'-launch.txt'),'utf8'), origin=new URL(url).origin;
  const errors=[], readings=[], requests=[];
  let launches=0;
  page.on('pageerror',e=>errors.push(e.name));
  page.on('request',r=>{const u=new URL(r.url());if(u.pathname==='/pipeline/run'&&r.method()==='POST') launches++;if(/\/pipeline\/(events|status)\//.test(u.pathname)) requests.push(r.allHeaders().then(h=>readings.push({path:u.pathname.split('/')[2],auth:Boolean(h.authorization),query:u.search!==''})));});
  await page.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  await page.goto(url,{waitUntil:'domcontentloaded'});
  await page.getByRole('heading',{name:'Command Center',exact:true}).waitFor({timeout:30000});
  await page.waitForFunction(()=>!new URL(location.href).searchParams.has('write_token'));
  await page.getByText(/UNCLASSIFIED · DEMO · NOT FOR DISTRIBUTION/).waitFor({timeout:30000});
  await page.evaluate(()=>document.fonts.ready);
  if(mode==='guest'){
   const result=await page.evaluate(async()=>{const status=await fetch('/pipeline/status/fixture-job');const events=await fetch('/pipeline/events/fixture-job');return {status:status.status,events:events.status,hasFixture:(await events.text()).includes('harmless fixture log')};});
   assert.equal(result.status,403);assert.equal(result.events,403);assert.equal(result.hasFixture,false);
   const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/pipeline/run'&&r.request().method()==='POST');
   await page.getByRole('button',{name:'RUN PIPELINE',exact:true}).click();assert.equal((await response).status(),403);
   await page.getByRole('button',{name:'RETRY',exact:true}).waitFor();records.push({mode,width,...result,errors});
  }else{
   const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/pipeline/run'&&r.request().method()==='POST');
   await page.getByRole('button',{name:'RUN PIPELINE',exact:true}).click();assert.equal((await response).status(),200);
   await page.getByRole('button',{name:'RUN AGAIN',exact:true}).waitFor({timeout:20000});
   await page.getByRole('tab',{name:'Query',exact:true}).click();
   await page.getByText('authorized fixture worker',{exact:true}).waitFor({timeout:15000});
   await Promise.all(requests);
   assert(readings.some(r=>r.path==='events'&&r.auth&&!r.query));
   await page.screenshot({path:path.join(out,mode+'-'+width+'.png'),animations:'disabled'});
   let unknownRecovered=false;
   {
     const drop=route=>route.abort();
     await page.route('**/pipeline/events/**',drop);
     await page.route('**/pipeline/status/**',drop);
     await page.getByRole('button',{name:'RUN AGAIN',exact:true}).click();
     await page.getByRole('button',{name:'CHECK STATUS',exact:true}).waitFor({timeout:30000});
     assert.equal(launches,2);
     await page.screenshot({path:path.join(out,'unknown-'+width+'.png'),animations:'disabled'});
     await page.unroute('**/pipeline/events/**',drop);
     await page.unroute('**/pipeline/status/**',drop);
     await page.getByRole('button',{name:'CHECK STATUS',exact:true}).click();
     await page.getByRole('button',{name:'RUN AGAIN',exact:true}).waitFor({timeout:15000});
     assert.equal(launches,2);
     await Promise.all(requests);
     assert(readings.some(r=>r.path==='status'&&r.auth&&!r.query));
     unknownRecovered=true;
   }
   records.push({mode,width,readings,errors,launches,unknownRecovered});
  }
  if(mode==='guest') await page.screenshot({path:path.join(out,mode+'-'+width+'.png'),animations:'disabled'});
  assert.equal(await page.evaluate(()=>localStorage.getItem('spiderweb_operator_session')),null);
  assert.deepEqual(errors,[]);await page.close();
 }
}finally{await browser.close()}
fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(records,null,2));

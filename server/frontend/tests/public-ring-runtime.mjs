import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
const out=path.resolve(process.env.EVIDENCE || 'artifacts/public-aoi');
fs.mkdirSync(out,{recursive:true});
const base='http://127.0.0.1:5173/';
const api='http://127.0.0.1:8000';
const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox','--disable-dev-shm-usage','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const records=[];
const roundIds=features=>features.map(f=>String(f.id??f.properties.GEOID)).sort();
try{
for(const width of [1440,390]){
 const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce',acceptDownloads:true});
 page.setDefaultTimeout(25000);
 const record={width,checks:{},queries:[],errors:[],unexpectedWrites:[]};records.push(record);
 page.on('pageerror',e=>record.errors.push(e.message));
 page.on('request',r=>{const u=new URL(r.url());if(r.method()!=='GET'&&!['/gis/query','/gis/export'].includes(u.pathname))record.unexpectedWrites.push(u.pathname);});
 await page.route('**/*',r=>[new URL(base).origin,api].includes(new URL(r.request().url()).origin)?r.continue():r.abort());
 const shot=async name=>{await page.waitForTimeout(400);return page.screenshot({path:path.join(out,width+'-'+name+'.png'),animations:'disabled'});};
 const tools=page.locator('#overlay-panel-tools');
 const btn=name=>tools.getByRole('button',{name,exact:true});
 const clickAt=async p=>{assert(await page.evaluate(([x,y])=>document.elementFromPoint(x,y)?.classList.contains('maplibregl-canvas'),p),'target must hit the map canvas');await page.mouse.click(...p);};
 const vertices=width===1440?[[410,350],[655,350],[655,490],[410,490]]:[[95,320],[295,320],[295,440],[95,440]];
 const mode=async name=>{await btn(name).click();await page.waitForFunction(n=>[...document.querySelectorAll('#overlay-panel-tools button[aria-pressed=true]')].some(x=>x.textContent.trim()===n),name);};
 const query=async kind=>{
  const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/gis/query');
  await btn('Run query').click();
  const res=await response;const body=res.request().postDataJSON();const value=await res.json();
  assert.equal(res.status(),200);assert.equal(body.geometry.type,kind);
  assert.deepEqual(body.layers,['municipios']);const layer=value.layers[0];
  assert(layer.features.every(f=>f.id===f.properties.GEOID));
  await tools.getByText(/(?:features?|layer match(?:es)?) in the area/).waitFor();
  const ids=roundIds(layer.features);
  record.queries.push({kind,geometry:body.geometry,ids,count:layer.matched_count});
  return {body,ids,count:layer.matched_count};
 };
 const exportPair=async q=>{
  const read=page.waitForResponse(r=>new URL(r.url()).pathname==='/gis/export');
  const dl=page.waitForEvent('download');
  await btn('Export GeoJSON').click();
  const res=await read;const exportBody=res.request().postDataJSON();const file=await dl;
  const f=JSON.parse(fs.readFileSync(await file.path(),'utf8'));
  const exact=JSON.stringify(exportBody.geometry)===JSON.stringify(q.body.geometry)&&JSON.stringify(exportBody.layers)===JSON.stringify(q.body.layers)&&JSON.stringify(roundIds(f.features))===JSON.stringify(q.ids);
  return exact;
 };
 try{
  await page.goto(base,{waitUntil:'domcontentloaded'});await page.getByRole('tab',{name:'Spatial',exact:true}).click({timeout:30000});
  await page.getByRole('button',{name:'Layers',exact:true}).click();const layers=page.locator('#overlay-panel-layers');
  for(const n of ['Contracts','Infrastructure','Sensitive sites','Anomalies']){const row=layers.getByRole('button',{name:new RegExp('^'+n+' ')});if(await row.getAttribute('aria-pressed')==='true')await row.click();}
  await page.waitForFunction(()=>[...document.querySelectorAll('#overlay-panel-layers button[data-status=loaded]')].some(x=>x.textContent.startsWith('Municipios')));
  await layers.getByRole('button',{name:/Close /}).click();
  await page.getByRole('button',{name:'Tools',exact:true}).click();await tools.waitFor();
  const canvas=page.locator('.maplibregl-canvas');await canvas.waitFor();
  await mode('Area query');await btn('Polygon').click();
  let requests=0;page.on('request',r=>{if(new URL(r.url()).pathname==='/gis/query')requests++;});
  for(const [name,points] of [
   ['crossing',[vertices[0],vertices[2],vertices[1],vertices[3]]],
   ['duplicate',[vertices[0],vertices[1],vertices[2],vertices[1]]],
   ['collinear',[[vertices[0][0],vertices[0][1]],[(vertices[0][0]+vertices[1][0])/2,vertices[0][1]],vertices[1]]],
  ]){
   await btn('Clear').click();
   for(const p of points)await clickAt(p);
   const disabled=await btn('Run query').isDisabled();
   const error=await tools.getByRole('alert').count();
   record.checks[name+'Disabled']=disabled;
   record.checks[name+'Explain']=error>0;
   await shot(name);
   if(disabled) await page.waitForTimeout(100);
  }
  record.checks.invalidNoRequests=requests===0;
  await btn('Clear').click();for(const p of vertices)await clickAt(p);
  record.checks.validEnabled=!(await btn('Run query').isDisabled());
  const q=await query('polygon');record.checks.validMatch=q.count>0;
  record.checks.countHonest=(await tools.textContent()).includes('not unique identities');
  record.checks.validExport=await exportPair(q);await shot('valid');
  await mode('Area');for(const p of [vertices[0],vertices[2],vertices[1],vertices[3]])await clickAt(p);
  record.checks.invalidAreaNoNumber=await tools.locator('.tools-readout strong').count()===0;
  record.checks.invalidAreaExplained=await tools.getByRole('alert').count()>0;await shot('area-invalid');
  record.checks.oneCanvas=await canvas.count()===1;
  record.checks.noOverflow=await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth);
 }catch(e){record.failure=String(e);await shot('failure');}
 await page.close();
}
}finally{await browser.close();fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(records,null,2));}
console.log(JSON.stringify(records,null,2));if(records.some(r=>r.failure||r.errors.length||r.unexpectedWrites.length||Object.values(r.checks).some(v=>!v)))process.exitCode=1;

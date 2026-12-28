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
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
const roundIds=features=>features.map(f=>String(f.id??f.properties.GEOID)).sort();
const rad=Math.PI/180;
const haversine=(a,b)=>{const dlat=(b[1]-a[1])*rad,dlon=(b[0]-a[0])*rad;return 6371.0088*2*Math.asin(Math.sqrt(Math.sin(dlat/2)**2+Math.cos(a[1]*rad)*Math.cos(b[1]*rad)*Math.sin(dlon/2)**2));};
try{
for(const width of [1440,390]){
 const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce',acceptDownloads:true});
 page.setDefaultTimeout(25000);
 const record={width,checks:{},queries:[],errors:[],unexpectedWrites:[]};records.push(record);
 page.on('pageerror',e=>record.errors.push(e.message));
 page.on('request',r=>{const u=new URL(r.url());if(r.method()!=='GET'&&!['/gis/query','/gis/export'].includes(u.pathname))record.unexpectedWrites.push(u.pathname);});
 await page.route('**/*',r=>[new URL(base).origin,api].includes(new URL(r.request().url()).origin)?r.continue():r.abort());
 const shot=name=>page.screenshot({path:path.join(out,width+'-'+name+'.png'),animations:'disabled'});
 const tools=page.locator('#overlay-panel-tools');
 const btn=name=>tools.getByRole('button',{name,exact:true});
 const clickAt=async p=>{assert(await page.evaluate(([x,y])=>document.elementFromPoint(x,y)?.classList.contains('maplibregl-canvas'),p),'target must hit the map canvas');await page.mouse.click(...p);};
 const vertices=width===1440?[[410,350],[655,350],[655,490],[410,490]]:[[95,320],[295,320],[295,440],[95,440]];
 const center=width===1440?[550,420]:[195,380];
 const mode=async name=>{await btn(name).click();await page.waitForFunction(n=>[...document.querySelectorAll('#overlay-panel-tools button[aria-pressed=true]')].some(x=>x.textContent.trim()===n),name);};
 const query=async kind=>{
  const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/gis/query');
  await btn('Run query').click();
  const res=await response;const body=res.request().postDataJSON();const value=await res.json();
  assert.equal(res.status(),200);assert.equal(body.geometry.type,kind);
  assert.deepEqual(body.layers,['municipios']);const layer=value.layers[0];
  assert(layer.features.every(f=>f.id===f.properties.GEOID));
  await tools.getByText(/layer match(?:es)? in the area/).waitFor();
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
 const hold=async(pathname,action)=>{
  const arrived=deferred(),release=deferred();let response;
  const matcher='**'+pathname+(pathname==='/gis/identify'?'?*':'');
  const handler=async r=>{const actual=await r.fetch();response=actual;arrived.resolve();await release.promise;await r.fulfill({response:actual});};
  await page.route(matcher,handler,{times:1});
  let timeout;await action();try{await Promise.race([arrived.promise,new Promise((_,reject)=>{timeout=setTimeout(()=>reject(Error('actual delayed API response missing')),20000);})]);}finally{clearTimeout(timeout);}
  return {release:async()=>{const wait=page.waitForResponse(r=>new URL(r.url()).pathname===pathname);release.resolve();await wait;await page.unroute(matcher,handler);assert(response.ok());await page.waitForTimeout(250);}};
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
  assert(await btn('Run query').isDisabled());
  for(const v of vertices)await clickAt(v);
  const poly=await query('polygon');record.checks.polygonNonempty=poly.count>0;record.checks.polygonClosed=JSON.stringify(poly.body.geometry.geojson.coordinates[0][0])===JSON.stringify(poly.body.geometry.geojson.coordinates[0].at(-1));record.checks.polygonExport=await exportPair(poly);await shot('polygon');
  await mode('Measure');await clickAt(vertices[0]);await clickAt(vertices[1]);
  const measure=await tools.locator('.tools-readout strong').textContent();
  const expectedKm=haversine(poly.body.geometry.geojson.coordinates[0][0],poly.body.geometry.geojson.coordinates[0][1]);
  record.checks.distanceAgrees=Math.abs(Number(measure.split(' ')[0])-expectedKm)<=0.02;record.measure={display:measure,expectedKm};await shot('measure');
  await mode('Area');for(const v of vertices)await clickAt(v);
  record.areaDisplay=await tools.locator('.tools-readout strong').textContent();record.checks.areaPositive=Number(record.areaDisplay.replaceAll(',','').split(' ')[0])>0;await shot('area');
  await mode('Area query');await btn('Radius').click();await clickAt(center);await btn('5 km').click();
  const radius=await query('radius');record.checks.radius5km=radius.body.geometry.radius_m===5000;record.checks.radiusNonempty=radius.count>0;record.checks.radiusExport=await exportPair(radius);await shot('radius');
  const pending=await hold('/gis/query',()=>btn('Run query').click());
  await btn('10 km').click();await pending.release();
  record.checks.radiusEditDiscardsPending=await btn('Export GeoJSON').count()===0;
  await shot('late-radius');
  // Hold a real old 10 km response while a newer 25 km query completes.
  const older=await hold('/gis/query',()=>btn('Run query').click());
  await btn('25 km').click();
  const latest=await query('radius');assert.equal(latest.body.geometry.radius_m,25000);
  await older.release();
  record.checks.latestQueryWins=(await tools.getByText(/layer match(?:es)? in the area/).textContent()).trim().startsWith(String(latest.count)+" ");
  record.checks.latestExportExact=await exportPair(latest);
  const unexpectedDownloads=[];const countDownload=d=>unexpectedDownloads.push(d);
  page.on('download',countDownload);
  const pendingExport=await hold('/gis/export',()=>btn('Export GeoJSON').click());
  await btn('Clear').click();await pendingExport.release();await page.waitForTimeout(1100);
  page.off('download',countDownload);record.checks.clearDiscardsPendingExport=unexpectedDownloads.length===0;
  await clickAt(center);
  const pendingClear=await hold('/gis/query',()=>btn('Run query').click());
  await btn('Clear').click();await pendingClear.release();
  record.checks.clearDiscardsPending=await btn('Export GeoJSON').count()===0;
  await shot('late-clear');
  await mode('Identify');
  const pendingIdentify=await hold('/gis/identify',()=>clickAt(center));
  await btn('Clear').click();await pendingIdentify.release();
  record.checks.identifyClearDiscardsPending=await tools.getByRole('link',{name:'Google Maps',exact:true}).count()===0;
  await shot('late-identify');
  await mode('Measure');await clickAt(vertices[0]);await clickAt(vertices[1]);
  await tools.getByRole('button',{name:/Close /}).click();
  // A closed tool must no longer consume map clicks or keep user mode active.
  await clickAt(vertices[2]);await page.getByRole('button',{name:'Tools',exact:true}).click();
  record.checks.closeResetsMode=(await btn('Off').getAttribute('aria-pressed'))==='true';
  record.checks.closeClearsMeasure=await tools.locator('.tools-readout strong').count()===0;
  await shot('reopen');
  record.checks.oneCanvas=await canvas.count()===1;
  record.checks.noOverflow=await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth);
 }catch(e){record.failure=String(e);await shot('failure');}
 await page.close();
}
}finally{await browser.close();fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(records,null,2));}
console.log(JSON.stringify(records,null,2));if(records.some(r=>r.failure||r.errors.length||r.unexpectedWrites.length||Object.values(r.checks).some(v=>!v)))process.exitCode=1;

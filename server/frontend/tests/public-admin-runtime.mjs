import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import {chromium} from 'playwright';
const out=path.resolve(process.env.EVIDENCE || 'artifacts/public-admin-runtime');
fs.mkdirSync(out,{recursive:true});
const expected=new Set(['municipios','barrios','places','tracts','puma']);
const manifest=JSON.parse(fs.readFileSync(path.join(process.env.PUBLIC_FIXTURE_ROOT,'data/tiger/2025/manifest.json'),'utf8'));
const hashes=Object.fromEntries(manifest.layers.map(x=>[x.layer,x.output.sha256]));
const browser=await chromium.launch({executablePath:process.env.CHROME_BIN || process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox','--disable-dev-shm-usage','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const records=[];
try{
for(const width of [1440,390]){
 const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce',acceptDownloads:true});
 page.setDefaultTimeout(20000);
 const errors=[],calls=[],dataWrites=[],geometryReceipts=[],bodyChecks=[],record={width,checks:{},calls,errors,dataWrites,geometryReceipts};records.push(record);
 page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{const match=/^\/geo\/(municipios|barrios)\.geojson$/.exec(new URL(r.url()).pathname);if(match&&r.ok())bodyChecks.push(r.body().then(b=>geometryReceipts.push({layer:match[1],sha256:crypto.createHash('sha256').update(b).digest('hex'),header:r.headers()['x-spiderweb-reference-state']})));});
 page.on('request',r=>{const u=new URL(r.url());if(u.pathname.startsWith('/gis/'))calls.push({method:r.method(),path:u.pathname});if(r.method()!=='GET'&&!['/gis/query','/gis/export'].includes(u.pathname))dataWrites.push(u.pathname);});
 await page.route('**/*',r=>{const u=new URL(r.request().url());return ['http://127.0.0.1:5173','http://127.0.0.1:8000'].includes(u.origin)?r.continue():r.abort();});
 const shot=name=>page.screenshot({path:path.join(out,width+'-'+name+'.png'),animations:'disabled'});
 try{
 await page.goto('http://127.0.0.1:5173/',{waitUntil:'domcontentloaded'});
 await page.getByRole('tab',{name:'Spatial',exact:true}).click({timeout:30000});
 await page.getByRole('button',{name:'Layers',exact:true}).click();
 const layers=page.locator('#overlay-panel-layers');
 await layers.getByRole('button',{name:/^Municipios/}).waitFor();
 for(const name of ['Contracts','Infrastructure','Sensitive sites','Anomalies']){
   const toggle=layers.getByRole('button',{name:new RegExp('^'+name+' ')});
   if(await toggle.getAttribute('aria-pressed')==='true')await toggle.click();
 }
 await page.waitForFunction(()=>document.querySelector('#overlay-panel-layers button[aria-pressed=true][data-status=loaded]')?.textContent?.includes('Municipios'));
 await layers.getByRole('button',{name:/^Barrios/}).click();
 await page.waitForFunction(()=>[...document.querySelectorAll('#overlay-panel-layers button[data-status=loaded]')].some(x=>x.textContent.includes('Barrios')));
 await shot('layers');
 record.checks.mapLibre=await page.locator('.maplibregl-canvas').isVisible();
 record.checks.twoBoundaryLayers=true;
 await layers.getByRole('button',{name:/^Barrios/}).click(); // only municipios for AOI
 await layers.getByRole('button',{name:/Close /}).click();
 await page.getByRole('button',{name:'Search',exact:true}).click();
 const search=page.locator('#overlay-panel-search');
 const searchResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/gis/search');
 await search.getByRole('searchbox',{name:'Search the map'}).fill('San Juan');
 const js=await (await searchResponse).json();
 const hit=js.hits.find(h=>h.layer_id==='municipios'&&h.label==='San Juan Municipio');assert(hit);
 record.checks.searchCanonicalId=hit.feature_id==='72127';
 await search.getByRole('button',{name:/San Juan Municipio.*Municipios.*GEOID 72127/}).waitFor();
 record.checks.visibleGeoid=true;
 await search.getByRole('button',{name:/San Juan Municipio.*Municipios/}).click();
 await page.waitForTimeout(900);
 await shot('search');
 await search.getByRole('button',{name:/Close /}).click();
 await page.getByRole('button',{name:'Tools',exact:true}).click();
 const tools=page.locator('#overlay-panel-tools');
 await tools.getByRole('button',{name:'Area query',exact:true}).click();
 await tools.getByRole('button',{name:'Current view',exact:true}).click();
 const q=page.waitForResponse(r=>new URL(r.url()).pathname==='/gis/query');
 await tools.getByRole('button',{name:'Run query',exact:true}).click();
 const qres=await q;const payload=await qres.json();
 assert.equal(qres.status(),200);assert(payload.layers.every(l=>expected.has(l.layer_id)));
 const mun=payload.layers.find(l=>l.layer_id==='municipios');
 record.checks.queryCanonicalIds=mun.features.every(f=>f.id===f.properties.GEOID);
 record.matchedCount=mun.matched_count;record.checks.queryNonempty=mun.matched_count>0;
 await tools.getByText(/layer match(?:es)? in the area/).waitFor();
 await shot('query');
 const csvDownload=page.waitForEvent('download');
 await tools.getByRole('button',{name:'Export CSV'}).click();
 const csv=await csvDownload;const csvPath=await csv.path();const rows=fs.readFileSync(csvPath,'utf8').trim().split(/\r?\n/);
 record.checks.csv=rows.length===mun.returned_count+1&&rows.slice(1).every(line=>/^72[0-9]{3},/.test(line));
 const geoDownload=page.waitForEvent('download');
 await tools.getByRole('button',{name:'Export GeoJSON'}).click();
 const geo=JSON.parse(fs.readFileSync(await (await geoDownload).path(),'utf8'));
 record.checks.exportGeojson=geo.features.length===mun.returned_count&&geo.features.every(f=>f.id===f.properties.GEOID);
 await tools.getByRole('button',{name:'Identify',exact:true}).click();
 const identifyResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/gis/identify');
 await page.mouse.click(width/2,450);
 const identify=await (await identifyResponse).json();
 record.checks.identifyIds=identify.hits.length>0&&identify.hits.every(h=>h.feature_id===h.properties.GEOID);
 const coords=identify.point.lat.toFixed(6)+','+identify.point.lon.toFixed(6);
 const maps=tools.getByRole('link',{name:'Google Maps',exact:true});
 const street=tools.getByRole('link',{name:'Street View',exact:true});await maps.waitFor();
 const mapsUrl=new URL(await maps.getAttribute('href'));const streetUrl=new URL(await street.getAttribute('href'));
 record.checks.mapsHandoff=mapsUrl.origin==='https://www.google.com'&&mapsUrl.pathname==='/maps/search/'&&mapsUrl.searchParams.get('query')===coords&&await maps.getAttribute('target')==='_blank'&&(await maps.getAttribute('rel')).includes('noopener');
 record.checks.streetHandoff=streetUrl.origin==='https://www.google.com'&&streetUrl.pathname==='/maps/@'&&streetUrl.searchParams.get('map_action')==='pano'&&streetUrl.searchParams.get('viewpoint')===coords&&await street.getAttribute('target')==='_blank'&&(await street.getAttribute('rel')).includes('noreferrer');
 // Links are inspected only. No coordinates are sent to an external service.

 await tools.getByRole('button',{name:/Close /}).click();
 await page.getByRole('button',{name:'2D',exact:true}).click();
 await page.getByText('Cesium (regional)',{exact:true}).waitFor({timeout:60000});
 await page.locator('.cesium-widget canvas').waitFor();
 await page.getByRole('button',{name:'Layers',exact:true}).click();
 await page.waitForFunction(()=>[...document.querySelectorAll('#overlay-panel-layers button[data-status=loaded]')].some(x=>x.textContent.includes('Municipios')));
 await page.waitForTimeout(600);
 await shot('cesium');
 record.checks.cesiumOneCanvas=await page.locator('.map-host canvas').count()===1;
 await Promise.all(bodyChecks);
 record.checks.exactGeometryBytes=geometryReceipts.filter(x=>x.layer==='municipios').length>=2&&geometryReceipts.some(x=>x.layer==='barrios')&&geometryReceipts.every(x=>x.sha256===hashes[x.layer]&&x.header==='VERIFIED');
 record.checks.noOverflow=await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth);
 }catch(e){record.failure=String(e);await shot('failure');}
 await page.close();
}
}finally{await browser.close();fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(records,null,2));}
console.log(JSON.stringify(records,null,2));
if(records.some(r=>r.failure||r.errors.length||r.dataWrites.length||Object.values(r.checks).some(v=>!v)))process.exitCode=1;

import fs from 'node:fs';
import path from 'node:path';
import {chromium} from 'playwright';
const out=path.resolve(process.env.EVIDENCE || 'artifacts/public-viewer');
fs.mkdirSync(out,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROME_BIN || process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox','--disable-dev-shm-usage','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const base='http://127.0.0.1:5173/';
const records=[];
try{
for(const width of [1440,390]){
 const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce',acceptDownloads:true});
 page.setDefaultTimeout(20000);
 const record={width,checks:{},errors:[],writes:[],downloads:[]};records.push(record);
 page.on('pageerror',e=>record.errors.push(e.message));
 page.on('request',r=>{if(r.method()!=='GET')record.writes.push(new URL(r.url()).pathname);});
 await page.route('**/*',r=>['http://127.0.0.1:5173','http://127.0.0.1:8000'].includes(new URL(r.request().url()).origin)?r.continue():r.abort());
 const shot=name=>page.screenshot({path:path.join(out,width+'-'+name+'.png'),animations:'disabled'});
 const open=async(name)=>{const button=page.getByRole('button',{name,exact:true});const panel=page.locator('#overlay-panel-'+name.toLowerCase());if(!await panel.isVisible())await button.click();await panel.waitFor();return panel;};
 const close=async(panel)=>{if(await panel.isVisible())await panel.getByRole('button',{name:/Close /}).click();};
 const layers=async()=>await open('Layers');
 const search=async()=>await open('Search');
 const row=(p,name)=>p.getByRole('button',{name:new RegExp('^'+name+' ')});
 const pressed=async(p,name)=>(await row(p,name).getAttribute('aria-pressed'))==='true';
 const toggle=async(p,name,on)=>{if(await pressed(p,name)!==on)await row(p,name).click();};
 const loaded=async(p,name)=>{await page.waitForFunction(n=>[...document.querySelectorAll('#overlay-panel-layers button[data-status=loaded]')].some(x=>x.textContent.startsWith(n)),name);};
 const spatial=async(url=base)=>{await page.goto(url,{waitUntil:'domcontentloaded'});await page.getByRole('tab',{name:'Spatial',exact:true}).click({timeout:30000});};
 const names=['Municipios','Barrios','Census tracts'];
 try{
 await spatial();
 let l=await layers();
 for(const n of ['Contracts','Infrastructure','Sensitive sites','Anomalies'])await toggle(l,n,false);
 await toggle(l,'Municipios',true);await loaded(l,'Municipios');await toggle(l,'Barrios',true);await loaded(l,'Barrios');await close(l);
 let s=await search(); const opacity=s.getByRole('slider',{name:/Municipios opacity/}); await opacity.waitFor();
 await opacity.focus();await opacity.press('Home');record.checks.opacityZero=(await opacity.inputValue())==='0';
 await shot('opacity-zero');
 for(let i=0;i<7;i++)await opacity.press('ArrowRight');
 record.checks.opacity35=Math.abs(Number(await opacity.inputValue())-.35)<.001;
 await shot('opacity-35');
 const input=s.getByRole('textbox',{name:'Bookmark name'});await input.fill('Public 35');await s.getByRole('button',{name:'Save bookmark',exact:true}).click();
 record.checks.bookmarkSaved=await s.getByRole('button',{name:'Public 35',exact:true}).isVisible();
 await close(s);l=await layers();await toggle(l,'Municipios',false);await toggle(l,'Barrios',false);await toggle(l,'Census tracts',true);await loaded(l,'Census tracts');await close(l);
 s=await search();await s.getByRole('button',{name:'Public 35',exact:true}).click();record.checks.bookmarkOpacity=Math.abs(Number(await s.getByRole('slider',{name:/Municipios opacity/}).inputValue())-.35)<.001;
 await shot('bookmark-restored');await close(s);l=await layers();
 record.checks.bookmarkExactVisibility=await pressed(l,'Municipios')&&await pressed(l,'Barrios')&&!await pressed(l,'Census tracts');
 await close(l);s=await search();await s.getByRole('button',{name:'Save view to URL',exact:true}).click();
 const savedUrl=page.url();const urlLayers=new URLSearchParams(new URL(savedUrl).hash.slice(1)).get('layers');
 record.checks.nonemptyUrlExact=urlLayers?.split(',').sort().join(',')==='barrios:1,municipios:0.35';
 await spatial(savedUrl);l=await layers();record.checks.nonemptyUrlRestored=await pressed(l,'Municipios')&&await pressed(l,'Barrios')&&!await pressed(l,'Census tracts');
 for(const n of ['Contracts','Infrastructure','Sensitive sites','Anomalies'])await toggle(l,n,false);
 await close(l);s=await search();record.checks.urlOpacity=Math.abs(Number(await s.getByRole('slider',{name:/Municipios opacity/}).inputValue())-.35)<.001;await close(s);l=await layers();
 for(const n of names)await toggle(l,n,false);
 await close(l);s=await search();
 await s.getByRole('textbox',{name:'Bookmark name'}).fill('Empty public');await s.getByRole('button',{name:'Save bookmark',exact:true}).click();
 await s.getByRole('button',{name:'Save view to URL',exact:true}).click();
 const emptyUrl=page.url();const emptyParams=new URL(emptyUrl).hash;record.checks.explicitEmptyUrl=new URLSearchParams(emptyParams.slice(1)).get('layers')==='';
 await close(s);l=await layers();await toggle(l,'Municipios',true);await loaded(l,'Municipios');await close(l);s=await search();
 await s.getByRole('button',{name:'Empty public',exact:true}).click();await close(s);l=await layers();record.checks.emptyBookmarkRestored=!await pressed(l,'Municipios');
 await spatial(emptyUrl);l=await layers();record.checks.emptyUrlRestored=!await pressed(l,'Municipios')&&!await pressed(l,'Barrios')&&!await pressed(l,'Census tracts');
 // Fresh page's demo marker defaults are explicitly disabled, never qualified here.
 for(const n of ['Contracts','Infrastructure','Sensitive sites','Anomalies'])await toggle(l,n,false);
 for(const n of names)await toggle(l,n,n==='Municipios');await loaded(l,'Municipios');await close(l);s=await search();
 const op=s.getByRole('slider',{name:/Municipios opacity/});await op.focus();await op.press('Home');for(let i=0;i<7;i++)await op.press('ArrowRight');
 await page.waitForTimeout(500);
 const downloads=[];page.on('download',d=>downloads.push(d));
 await s.getByRole('button',{name:'Print',exact:true}).click();
 const deadline=Date.now()+20000;
 while(downloads.length<2&&Date.now()<deadline){
   const error=s.getByRole('alert').filter({hasText:'Print failed:'});
   if(await error.count()){record.printAlert=await error.textContent();break;}
   await page.waitForTimeout(100);
 }
 for(const d of downloads){const fn=d.suggestedFilename();const ext=fn.endsWith('.json')?'json':fn.endsWith('.png')?'png':'other';const target=path.join(out,width+'-print.'+ext);await d.saveAs(target);record.downloads.push({ext,bytes:fs.statSync(target).size});}
 const jsonPath=path.join(out,width+'-print.json');const pngPath=path.join(out,width+'-print.png');
 record.checks.printPair=downloads.length===2&&fs.existsSync(jsonPath)&&fs.existsSync(pngPath);
 if(record.checks.printPair){const sidecar=JSON.parse(fs.readFileSync(jsonPath)); record.checks.printIdentity=sidecar.contract==='spiderweb-map-print/1.0'&&sidecar.producer_repo==='spiderweb-pr'&&sidecar.layers.length===1&&sidecar.layers[0].layer_id==='municipios'&&Math.abs(sidecar.layers[0].opacity-.35)<.001&&sidecar.bbox.every(Number.isFinite)&&sidecar.attribution.includes('TIGER/Line 2025')&&!!sidecar.scale_text;record.printSidecar=sidecar;}
 await s.getByRole('button',{name:'Delete bookmark Public 35'}).click();record.checks.deleteBookmark=await s.getByRole('button',{name:'Public 35',exact:true}).count()===0;
 await s.getByRole('button',{name:'Delete bookmark Empty public'}).click();
 await shot('print-controls');
 record.checks.oneCanvas=await page.locator('.map-host canvas').count()===1;
 record.checks.oneScale=await page.locator('.maplibregl-ctrl-scale').count()===1;
 // Negative: deny the next public reference fetch in this disposable browser.
 await close(s);l=await layers();await toggle(l,'Municipios',false);
 await page.route('**/geo/municipios.geojson',route=>route.abort());await toggle(l,'Municipios',true);
 await page.waitForFunction(()=>[...document.querySelectorAll('#overlay-panel-layers button[data-status=error]')].some(x=>x.textContent.startsWith('Municipios')));
 await close(l);s=await search();const priorDownloads=downloads.length;
 await s.getByRole('button',{name:'Print',exact:true}).click();
 await s.getByRole('alert').filter({hasText:'Selected catalog layers are unavailable'}).waitFor();
 record.checks.unavailablePrintRefused=downloads.length===priorDownloads;
 await shot('print-refused');
 }catch(e){record.failure=String(e);await shot('failure');}
 await page.close();
}
}finally{await browser.close();fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(records,null,2));}
console.log(JSON.stringify(records,null,2));if(records.some(r=>r.failure||r.errors.length||r.writes.length||Object.values(r.checks).some(v=>v!==true)))process.exitCode=1;

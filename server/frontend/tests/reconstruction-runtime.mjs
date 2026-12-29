import fs from 'node:fs';
import path from 'node:path';
import {chromium} from 'playwright';
const out=path.resolve(process.env.EVIDENCE || 'artifacts/reconstruction-runtime');
fs.mkdirSync(out,{recursive:true});
const base=new URL(process.env.GUI_BASE_URL || 'http://127.0.0.1:5173');
if(!['127.0.0.1','localhost','[::1]'].includes(base.hostname)) throw new Error('Use an isolated loopback fixture server');
const browser=await chromium.launch({executablePath:process.env.CHROME_BIN || process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox','--disable-dev-shm-usage','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const records=[];
try {
 for(const width of [1440,390]){
  const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce'});
  page.setDefaultTimeout(12000);
  const errors=[], writes=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',r=>{const u=new URL(r.request().url());if(r.request().method()!=='GET')writes.push(u.pathname);return u.origin===base.origin?r.continue():r.abort();});
  const record={width,checks:{},errors,writes}; records.push(record);
  const shot=async name=>page.screenshot({path:path.join(out,width+'-'+name+'.png'),animations:'disabled'});
  try{
   await page.goto(base.href,{waitUntil:'domcontentloaded'});
   await page.getByRole('tab',{name:'Spatial',exact:true}).click({timeout:30000});
   const launcher=page.getByRole('button',{name:'Reconstruction',exact:true});
   await launcher.click({timeout:30000});
   await page.getByRole('button',{name:'Switch to 3D',exact:true}).click();
   const panel=page.locator('#overlay-panel-reconstruction');
   const overlay=page.getByTestId('reconstruction-overlay');
   const canvas=page.locator('.cesium-widget canvas').first();
   await panel.getByRole('combobox',{name:'Reconstruction site'}).selectOption('demo-plaza-imaginaria');
   await overlay.getByText('Made-up demo, not a real place').waitFor({timeout:60000});
   await canvas.waitFor({timeout:30000});
   await page.waitForTimeout(900);
   await shot('first');
   record.checks.realCesium=await canvas.isVisible();
   record.checks.oneCanvas=await page.locator('.map-host canvas').count()===1;
   record.checks.site=await panel.getByRole('combobox',{name:'Reconstruction site'}).inputValue()==='demo-plaza-imaginaria';
   record.checks.previousDisabled=await panel.getByRole('button',{name:'Previous',exact:true}).isDisabled();
   record.checks.firstDate=(await overlay.locator('.recon-date').textContent())==='January 15, 2023';
   record.checks.stepSourceVisible=await overlay.getByRole('list',{name:'Current step sources'}).getByText('Made-up source: site survey, January 2023').isVisible();
   record.checks.stepDescriptionVisible=await panel.getByRole('region',{name:'Current date evidence'}).getByText(/The site before any change/).isVisible();
   await panel.getByRole('button',{name:'Next',exact:true}).click();
   await overlay.getByText('September 18, 2024',{exact:true}).waitFor();record.checks.next=true;
   await panel.getByRole('button',{name:'Previous',exact:true}).click();
   await overlay.getByText('January 15, 2023',{exact:true}).waitFor();record.checks.previous=true;
   await panel.getByRole('button',{name:'Play',exact:true}).click();
   await panel.getByRole('button',{name:'Pause',exact:true}).waitFor();
   await overlay.getByText('September 18, 2024',{exact:true}).waitFor({timeout:18000});
   await panel.getByRole('button',{name:'Pause',exact:true}).click();record.checks.playPause=true;
   await panel.getByRole('checkbox',{name:'Move the camera with each step'}).uncheck();
   await panel.getByRole('button',{name:/Foundation poured/}).click();
   await overlay.getByText('March to late April 2025',{exact:true}).waitFor();record.checks.uncertain=(await panel.locator('.recon-structures').textContent()).includes('timing uncertain');
   const range=panel.locator('input[type=range]');
   await range.focus();await range.press('ArrowRight');
   record.checks.keyboardDate=(await overlay.locator('.recon-date').textContent())!=='March to late April 2025';
   await panel.getByRole('button',{name:'Show site',exact:true}).click();
   record.checks.followDisabled=!(await panel.getByRole('checkbox',{name:'Move the camera with each step'}).isChecked());
   await panel.getByRole('button',{name:/still only planned/}).click();
   await overlay.getByText('Blue: planned, not built').waitFor();record.checks.planned=true;
   await panel.getByRole('checkbox',{name:'Compare with an earlier or later date'}).check();
   const date=panel.locator('input[type=date]');
   await date.fill('2024-10-01');
   const divider=overlay.getByRole('slider',{name:'Reconstruction comparison divider'});
   await divider.waitFor();
   record.checks.compare=(await overlay.locator('.recon-date').textContent()).includes('Left: October 1, 2024');
   record.checks.distinctCompareSources=(await overlay.getByRole('list',{name:'Left step sources'}).textContent()).includes('newspaper photos')&&(await overlay.getByRole('list',{name:'Right step sources'}).textContent()).includes('approved design drawings');
   record.checks.leftEvidence=await panel.getByRole('region',{name:'Left date evidence'}).isVisible();
   await divider.focus();await divider.press('ArrowLeft');
   record.checks.dividerKey=await divider.getAttribute('aria-valuenow')==='48';
   await divider.press('Home');record.checks.dividerHome=await divider.getAttribute('aria-valuenow')==='2';
   await divider.press('End');record.checks.dividerEnd=await divider.getAttribute('aria-valuenow')==='98';
   await divider.press('Shift+ArrowLeft');
   await page.waitForFunction(()=>document.querySelector('[aria-label="Reconstruction comparison divider"]')?.getAttribute('aria-valuenow')==='88');
   const parents=await divider.evaluate(el=>{const r=el.parentElement.getBoundingClientRect();const d=el.querySelector('.map-compare-grip').getBoundingClientRect();const x=d.left+d.width/2,y=d.top+d.height/2;return {left:r.left,width:r.width,y,x,hit:el.contains(document.elementFromPoint(x,y))};});
   // Use the actual pointer only where the divider has a visible hit area.
   await page.mouse.move(parents.x,parents.y);
   // Re-resolve the real grip after the keyboard state settles, then wait for
   // React's controlled pointer position to reach the expected fraction.
   await page.mouse.down();await page.mouse.move(parents.left+parents.width*.55,parents.y,{steps:8});await page.mouse.up();
   try{await page.waitForFunction(()=>Math.abs(Number(document.querySelector('[aria-label="Reconstruction comparison divider"]')?.getAttribute('aria-valuenow'))-55)<=2,{},{timeout:3500});}catch{}
   record.checks.pointerHit=parents.hit;
   record.checks.pointerDivider=Math.abs(Number(await divider.getAttribute('aria-valuenow'))-55)<=2;
   await shot('compare');
   await panel.getByRole('checkbox',{name:'Compare with an earlier or later date'}).uncheck();
   record.checks.compareOff=await divider.count()===0;
   await panel.getByRole('button',{name:'Play',exact:true}).click();
   await panel.getByRole('button',{name:'Close Site reconstruction over time'}).click();
   await overlay.waitFor({state:'detached'});
   record.checks.exitFocus=await launcher.evaluate(el=>el===document.activeElement);
   await shot('exit');
   await launcher.click();
   await overlay.waitFor({state:'visible'});
   record.checks.reopenPaused=await panel.getByRole('button',{name:'Play',exact:true}).isVisible();
   await panel.getByRole('button',{name:'Close Site reconstruction over time'}).click();
   record.checks.exitOverlay=await overlay.count()===0;
   record.checks.noOverflow=await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth);
  }catch(e){record.failure=String(e);await shot('failure');}
  await page.close();
 }
}finally{await browser.close();fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(records,null,2));}
console.log(JSON.stringify(records,null,2));if(records.some(r=>r.failure||r.errors.length||r.writes.length||Object.values(r.checks).some(v=>v!==true)))process.exitCode=1;

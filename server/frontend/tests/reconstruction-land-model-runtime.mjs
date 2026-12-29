import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const out = path.resolve(process.env.EVIDENCE || "artifacts/reconstruction-land-model-runtime");
fs.mkdirSync(out, { recursive: true });
const base = new URL(process.env.GUI_BASE_URL || "http://127.0.0.1:5173");
if (!["127.0.0.1", "localhost", "[::1]"].includes(base.hostname)) throw new Error("Loopback fixture required");
const browser = await chromium.launch({
  executablePath: process.env.CHROME_BIN || process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
const results = [];
try {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 900}, reducedMotion: "reduce"});
    page.setDefaultTimeout(30000);
    const result = {width, checks: {}, errors: [], writes: [], blockedExternal: 0};
    results.push(result);
    page.on("pageerror", e => result.errors.push(e.message));
    await page.route("**/*", r => {
      const u = new URL(r.request().url());
      if (r.request().method() !== "GET") result.writes.push(u.pathname);
      if (u.origin !== base.origin) {result.blockedExternal++; return r.abort();}
      return r.continue();
    });
    const shot = name => page.screenshot({path: path.join(out, width + "-" + name + ".png"), animations:"disabled", timeout:60000});
    const check = (name, value) => {result.checks[name] = value; console.log(width, name, value);};
    try {
      await page.goto(base.href, {waitUntil: "domcontentloaded"});
      await page.getByRole("tab",{name:"Spatial",exact:true}).click();
      await page.getByRole("button",{name:"Reconstruction",exact:true}).click();
      await page.getByRole("button",{name:"Switch to 3D",exact:true}).click();
      const panel = page.locator("#overlay-panel-reconstruction");
      const overlay = page.getByTestId("reconstruction-overlay");
      const site = panel.getByRole("combobox",{name:"Reconstruction site"});
      await site.selectOption("arecibo-observatory");
      await page.locator(".cesium-widget canvas").first().waitFor({timeout:60000});
      await overlay.getByText("Digital reconstruction, geometry approximate").waitFor();
      check("oneCanvas", await page.locator(".map-host canvas").count() === 1);
      check("wholeDefault", await panel.getByRole("button",{name:"Whole",exact:true}).getAttribute("aria-pressed")==="true");
      const ns = panel.getByRole("button",{name:"North–south",exact:true});
      await ns.click();
      check("northSouth", await ns.getAttribute("aria-pressed")==="true");
      const ew = panel.getByRole("button",{name:"East–west",exact:true});
      await ew.click();
      check("directionExclusive", await ew.getAttribute("aria-pressed")==="true" && await ns.getAttribute("aria-pressed")==="false");
      const pos = panel.getByRole("slider",{name:"Position, south to north"});
      const old = Number(await pos.inputValue());
      await pos.focus(); await pos.press("ArrowRight");
      check("keyboardSlice", Number(await pos.inputValue())>old);
      const layer=panel.getByRole("button",{name:/Lares Limestone/});
      await layer.click();
      check("layerExpanded",await layer.getAttribute("aria-expanded")==="true");
      const geology=panel.locator(".recon-layer").first();
      check("layerSource", await geology.locator(".recon-sources li").count()>0);
      await shot("land-evidence");
      await layer.click();
      check("layerCollapsed",await layer.getAttribute("aria-expanded")==="false");
      await panel.getByRole("button",{name:/The telescope opens/}).click();
      await panel.getByText("3D model",{exact:true}).waitFor();
      await overlay.getByText("193 m",{exact:true}).waitFor();
      check("registeredMeasurement",await overlay.getByText("193 m",{exact:true}).isVisible());
      const colour=panel.getByRole("checkbox",{name:"Colour by how each part is known"});
      await colour.check();
      check("certaintyOn",await colour.isChecked());
      const dish=panel.locator(".recon-model").getByRole("button",{name:/^Dish/}).first();
      await dish.click();
      check("partExpanded",await dish.getAttribute("aria-expanded")==="true");
      const part=panel.locator(".recon-model .recon-layer");
      check("partSource",await part.locator(".recon-sources li").count()>0);
      check("partCaption",await overlay.locator(".recon-part").count()===1);
      await shot("model-part-evidence");
      await dish.click();check("partCollapsed",await dish.getAttribute("aria-expanded")==="false");
      await colour.uncheck();check("certaintyOff",!(await colour.isChecked()));
      await panel.getByRole("checkbox",{name:"Compare with an earlier or later date"}).check();
      await overlay.getByRole("slider",{name:"Reconstruction comparison divider"}).waitFor();
      check("rightMeasurement", (await overlay.locator(".recon-measure").textContent()).includes("Right:"));
      const left=panel.getByRole("region",{name:"Left date evidence"});
      check("independentLeftSource",await left.getByRole("list",{name:"Left step sources"}).locator("li").count()>0);
      await left.scrollIntoViewIfNeeded();
      await shot("comparison-evidence");
      await site.selectOption("demo-plaza-imaginaria");
      await overlay.getByText("Made-up demo, not a real place").waitFor();
      check("reset",await panel.getByText("Slice the ground").count()===0 && await panel.getByText("3D model",{exact:true}).count()===0 && await overlay.getByRole("slider",{name:"Reconstruction comparison divider"}).count()===0);
      check("noOverflow",await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await shot("demo-reset");
    } catch(e) {
      result.failure = String(e); console.log(width, result.failure);
      try {await shot("failure");} catch (capture) {result.screenshotError=String(capture);}
    } finally {
      await page.close();
      fs.writeFileSync(path.join(out,"receipt.json"), JSON.stringify(results,null,2));
    }
  }
} finally {await browser.close();}
console.log(JSON.stringify(results,null,2));
if (results.some(r=>r.failure || r.errors.length || r.writes.length || Object.values(r.checks).some(v=>v!==true))) process.exitCode=1;

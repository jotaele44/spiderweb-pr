import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../src/components/CommandBar.tsx',import.meta.url),'utf8');
const css=readFileSync(new URL('../src/styles/app.css',import.meta.url),'utf8');
test('visible brand uses the existing approved app icon instead of a PR text seal',()=>{
 assert.match(source,/import appIcon from "\.\.\/assets\/icon-64\.png"/);
 assert.match(source,/<div className="seal app-brand-mark" aria-hidden="true"><img src=\{appIcon\} alt="" \/><\/div>/);
 assert.doesNotMatch(source,/<div className="seal">PR<\/div>/);
 assert.match(css,/\.seal\.app-brand-mark img\s*\{/);
});

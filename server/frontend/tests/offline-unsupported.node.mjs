import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const script=readFileSync(new URL('../offline/offline-client.js',import.meta.url),'utf8').replace('import.meta.url','"http://fixture.invalid/offline-client.js"');
test('unsupported context stays explicitly not ready and pageshow/online/offline never throw',()=>{
 const listeners={},status={setAttribute(){},style:{},dataset:{},isConnected:false};
 const document={createElement:()=>status,querySelector:()=>null,body:{prepend(){}},documentElement:{dataset:{}}};
 const window={isSecureContext:false,addEventListener:(name,fn)=>{listeners[name]=fn}};
 const navigator={onLine:true};
 vm.runInNewContext(script,{URL,document,window,navigator,MutationObserver:class{observe(){}}});
 assert.equal(document.documentElement.dataset.offlineShellReady,'false');
 assert.match(document.documentElement.dataset.offlineShellError,/unsupported/);
 for(const event of ['pageshow','online','offline'])assert.doesNotThrow(listeners[event],event);
 assert.equal(document.documentElement.dataset.offlineShellReady,'false');
});

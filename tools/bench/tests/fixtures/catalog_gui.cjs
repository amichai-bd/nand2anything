// Actual bench.js in a fake DOM/HTTP/WebSocket environment; no browser or devices.
// Event-target scaffolding adapted from #622's shared GUI integration fixture.
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
class Element {
  constructor(tag) { this.tag=tag; this.children=[]; this.events={}; this.value=''; this.textContent=''; }
  get textContent() { return this.children.map(x=>typeof x==='string'?x:x.textContent||'').join(''); }
  set textContent(value) { this.children=value===''?[]:[String(value)]; }
  setAttribute(k,v) { if(k==='value')this.value=v; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children=[...children]; }
  addEventListener(k,fn,options={}) { (this.events[k]??=[]).push({fn,once:options.once}); }
  dispatchEvent(event) { for(const item of [...(this.events[event.type]||[])]) { item.fn(event); if(item.once)this.events[event.type]=this.events[event.type].filter(x=>x!==item); } }
  showModal() { this.open=true; }
}
const settle=()=>new Promise(resolve=>setImmediate(resolve));
const click=node=>node.dispatchEvent({type:'click'});
const choose=(control,id)=>{control.select.value=id;control.select.dispatchEvent({type:'change'});};
const row=id=>({id,label:id,project:'n2d',eligible:true,reasons:[]});
const view=id=>({type:'board',board:{id,name:id,device:'fake',idcode:'fake'},status:{ready:true},attached:true,
  projects:[{id:'n2d',name:'Doom',synthesis:true}],loader:{busy:null,image:null,program:null,progress:null,error:null}});
const job=(id,state,board='a')=>({id,state,board,project:'n2d',commit:'a'.repeat(40),stages:[]});
async function fixture() {
  const ids=Object.fromEntries(['tabs','panels','warnings','confirm','confirm-subject','logout'].map(id=>[id,new Element(id)]));
  const sockets=[], requests=[], catalogs={a:{images:[],programs:[]},b:{images:[],programs:[]}}, pending=[];
  let delayed=false, dropAction=false;
  class Socket extends Element {
    static OPEN=1;
    constructor(url){super('socket');this.readyState=1;this.sent=[];sockets.push(this);}
    send(text){this.sent.push(JSON.parse(text));}
    receive(message){this.dispatchEvent({type:'message',data:JSON.stringify(message)});}
  }
  const context={document:{createElement:tag=>new Element(tag),getElementById:id=>ids[id]},
    window:{location:{host:'fake.invalid',replace:()=>assert.fail('unexpected login')}},
    localStorage:{getItem:()=>null,setItem:()=>{}},WebSocket:Socket,Event:class{constructor(type){this.type=type;}},setTimeout:()=>{},
    fetch:async(path,options)=>{
      requests.push({path,body:options.body&&JSON.parse(options.body)});
      let data;
      if(path==='/api/state')data={boards:[view('a'),view('b')],warnings:[]};
      else if(path.endsWith('/catalog')) {
        if(delayed)return new Promise((resolve,reject)=>pending.push({resolve:data=>resolve({ok:true,status:200,json:async()=>JSON.parse(JSON.stringify(data))}),reject}));
        data=catalogs[path.split('/')[3]];
      } else if(path.endsWith('/confirm'))data={subject:'immutable subject',token:'single-use'};
      else if(path.endsWith('/program')||path.endsWith('/load')) {
        if(dropAction)throw Error('connection lost');
        data=view(path.split('/')[3]);
      } else assert.fail(`unexpected API ${path}`);
      return {ok:true,status:200,json:async()=>JSON.parse(JSON.stringify(data))};
    }};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(process.argv[2]||'tools/bench/static/bench.js','utf8'),context,{filename:'bench.js'});
  await settle();await settle();
  const entry=id=>vm.runInContext(`boards.get('${id}')`,context);
  const refresh=id=>click(entry(id).status.children.flatMap(x=>x.children||[]).find(x=>x.textContent==='Refresh'));
  return {ids,sockets,requests,catalogs,pending,entry,refresh,delay:()=>{delayed=true;},drop:()=>{dropAction=true;}};
}
(async()=>{
  // Offline content becomes discoverable with unchanged board state, even with a closed WS.
  let f=await fixture();
  assert.equal(f.entry('a').catalog.controls.program.rows.length,0);
  f.catalogs.a={images:[row('new-image')],programs:[row('new-program')]};
  f.refresh('a');await settle();
  assert.deepEqual(f.sockets[0].sent,[{type:'refresh'}]);
  assert.equal(f.entry('a').catalog.controls.program.rows.length,1,'Refresh must fetch new offline catalog');
  assert.equal(f.entry('a').catalog.controls.program.rows[0].id,'new-image');
  assert.equal(f.entry('a').catalog.controls.load.rows[0].id,'new-program');
  f.sockets[0].readyState=3;f.catalogs.a.images.push(row('offline-image'));
  f.refresh('a');await settle();assert.equal(f.entry('a').catalog.controls.program.rows.length,2);

  // Project/date controls use measured UTC only, unknown last, and never replace an ID.
  f=await fixture();
  f.catalogs.a.images=[{...row('unknown'),project:'n2m'},
    {...row('older'),built_at:'2020-01-01T00:00:00Z'},
    {...row('newer'),built_at:'2025-01-01T00:00:00Z'}];
  f.refresh('a');await settle();
  let library=f.entry('a').catalog;
  assert.equal(library.controls.program.rows.map(r=>r.id).join(','),'newer,older,unknown');
  choose(library.controls.program,'newer');
  library.order.value='oldest';library.order.dispatchEvent({type:'change'});
  assert.equal(library.controls.program.rows.map(r=>r.id).join(','),'older,newer,unknown');
  assert.equal(library.controls.program.select.value,'newer');
  library.project.value='n2m';library.project.dispatchEvent({type:'change'});
  assert.equal(library.controls.program.rows.map(r=>r.id).join(','),'unknown');
  assert.equal(library.controls.program.select.value,'');

  // Only primary-socket successful transitions trigger admission refresh; coalesce per board.
  f=await fixture();let count=f.requests.length;
  f.sockets[1].receive({type:'synthesis',jobs:[job('j','passed')],gate:null});await settle();assert.equal(f.requests.length,count);
  for(const state of ['queued','running','checking','failed','cancelled']) {
    f.sockets[0].receive({type:'synthesis',jobs:[job('j',state)],gate:null});await settle();assert.equal(f.requests.length,count);
  }
  f.catalogs.a.images=[row('built')];
  const passed={type:'synthesis',jobs:[job('j','passed'),job('k','passed'),job('other','running','b')],gate:null};
  f.sockets[0].receive(passed);await settle();
  assert.equal(f.requests.length,count+1);assert.equal(f.requests.at(-1).path,'/api/boards/a/catalog');
  assert.equal(f.entry('a').catalog.controls.program.rows[0].id,'built');
  f.sockets[0].receive(passed);f.sockets[0].receive({type:'synthesis-log',job:'j',lines:['done']});await settle();assert.equal(f.requests.length,count+1);
  f.sockets[0].receive({type:'synthesis',jobs:[...passed.jobs,job('b-job','passed','b')],gate:null});await settle();assert.equal(f.requests.at(-1).path,'/api/boards/b/catalog');

  // Both stale success and stale failure must leave a newer chooser untouched.
  f=await fixture();f.delay();f.refresh('a');f.refresh('a');
  f.pending[1].resolve({images:[row('latest')],programs:[]});await settle();
  const control=f.entry('a').catalog.controls.program;choose(control,'latest');
  f.pending[0].reject(Error('obsolete failure'));await settle();
  assert.equal(control.button.disabled,false);assert.equal(f.entry('a').catalog.message.textContent,'');
  f.refresh('a');f.refresh('a');f.pending[3].resolve({images:[row('latest')],programs:[]});await settle();
  f.pending[2].resolve({images:[row('stale')],programs:[]});await settle();assert.equal(control.select.value,'latest');

  // Preserve only identical IDs, clear removed IDs, and show ineligibility without substitution.
  f=await fixture();f.catalogs.a.images=[row('old')];f.refresh('a');await settle();
  const select=f.entry('a').catalog.controls.program;choose(select,'old');
  f.refresh('a');await settle();assert.equal(select.select.value,'old');
  f.catalogs.a.images=[row('replacement')];f.refresh('a');await settle();assert.equal(select.select.value,'');assert.equal(select.button.disabled,true);
  f.catalogs.a.images=[{...row('blocked'),eligible:false,reasons:[{reason:'not admitted'}]}];f.refresh('a');await settle();choose(select,'blocked');
  assert.equal(select.button.disabled,true);assert.equal(select.reason.textContent,'not admitted');

  // Refresh during confirmation cannot replace the selected immutable subject; a lost POST is not retried.
  for(const [action,key,list] of [['program','image','images'],['load','program','programs']]) {
    f=await fixture();f.catalogs.a[list]=[row('captured')];f.refresh('a');await settle();
    const c=f.entry('a').catalog.controls[action];choose(c,'captured');click(c.button);await settle();
    f.catalogs.a[list]=[row('replacement')];f.refresh('a');await settle();f.drop();
    f.ids.confirm.returnValue='confirm';f.ids.confirm.dispatchEvent({type:'close'});await settle();await settle();
    const posts=f.requests.filter(x=>x.path===`/api/boards/a/${action}`);
    assert.equal(posts.length,1);assert.deepEqual(posts[0].body,{[key]:'captured',token:'single-use'});
    assert.equal(f.entry('a').catalog.message.textContent,'connection lost');
  }
  console.log('catalog lifecycle: 7 scenarios PASS');
})().catch(error=>{console.error(error);process.exitCode=1;});

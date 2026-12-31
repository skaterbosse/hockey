const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const root=path.resolve(process.argv[2]||'_site');
class El {
 constructor(tag='div'){this.tagName=tag;this.children=[];this.dataset={};this.style={};this.attributes={};this.className='';this._html='';this.textContent='';this.value='';this.checked=false;this.scrollTop=0;this.listeners={};this.hidden=false;
 const set=new Set();this.classList={add:(...x)=>x.forEach(v=>set.add(v)),remove:(...x)=>x.forEach(v=>set.delete(v)),contains:x=>set.has(x),toggle:(x,b)=>{if(b===undefined)b=!set.has(x);b?set.add(x):set.delete(x);return b;}};
 }
 set innerHTML(x){this._html=x;this.children=[];}get innerHTML(){return this._html;}
 append(...nodes){for(const node of nodes)this.appendChild(node);}
 appendChild(x){if(x.tagName==='fragment')this.children.push(...x.children);else this.children.push(x);return x;}
 replaceChildren(...nodes){this.children=[];this.append(...nodes);}
 addEventListener(name,fn){(this.listeners[name]??=[]).push(fn);}
 dispatch(name,value){for(const fn of this.listeners[name]||[])fn({target:{value,checked:!!value},preventDefault(){},stopPropagation(){}});}
 setAttribute(name,val){this.attributes[name]=val;}
 querySelector(sel){return this._query?this._query[sel]??=(new El()):(this._query={[sel]:new El()})[sel];}
 querySelectorAll(){return [];}
 insertAdjacentHTML(_,html){this._html+=html;}
 getBoundingClientRect(){return {bottom:0,top:0};}
 scrollTo(){}
}
const elements=new Map();const getEl=x=>{if(!elements.has(x))elements.set(x,new El());return elements.get(x);};
const document={getElementById:getEl,querySelector:getEl,querySelectorAll:()=>[],createElement:tag=>new El(tag),createDocumentFragment:()=>new El('fragment'),body:new El('body'),addEventListener(){}};
const storage=new Map([["localsport_sport_v1","both"]]);
const localStorage={getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,String(v))};
const context=vm.createContext({document,localStorage,console,URL,Intl,setTimeout,clearTimeout,window:{},fetch:async(url)=>{const p=path.join(root,url);const exists=fs.existsSync(p);return {ok:exists,status:exists?200:404,text:async()=>fs.readFileSync(p,'utf8')};}});
vm.runInContext('window.__mapStub={markers:[],views:[]};\nfunction chain(){return {addTo(target){if(target && target._markers) target._markers.push(this);return this;},bindPopup(v){this.popup=v;return this;},bindTooltip(v,opts){this.tooltip=v;this.tooltipOptions=opts;return this;},setLatLng(){return this;},on(){return this;},off(){return this;}};}\nwindow.L={\n map(){\n  let c={lat:57.7,lng:11.98},z=11;\n  return {setView(a,b){c=Array.isArray(a)?{lat:a[0],lng:a[1]}:a;z=b;window.__mapStub.views.push([c,z]);return this;},\n    setMaxBounds(){return this;},setMinZoom(){return this;},getCenter(){return c;},getZoom(){return z;},\n    removeLayer(){return this;},hasLayer(){return true;},invalidateSize(){return this;},on(){return this;},off(){return this;}};\n },\n tileLayer:chain,circle:chain,\n circleMarker(coord,style){const marker=chain();marker.coord=coord;marker.style=style;return marker;},\n markerClusterGroup(){const group=chain();group._markers=[];group.clearLayers=()=>{group._markers.length=0;};window.__mapStub.markers=group._markers;return group;}\n};\n\nglobalThis.L=window.L;',context);
const html=fs.readFileSync(path.join(root,'LocalSports.html'),'utf8');
const js=html.match(/<script>([\s\S]*?)<\/script>/)[1].replace('(async function boot(){','globalThis.__boot=(async function boot(){');
vm.runInContext(js,context);
const ev=s=>vm.runInContext(s,context);

(async()=>{
  await context.__boot;
  // The outer tooltip is transparent, and every visible row owns its
  // own black background and intrinsic width (not the width of the longest row).
  const cssRule=(selector)=>{
    const start=html.indexOf(selector+'{');
    assert.ok(start>=0,selector);
    return html.slice(start+selector.length+1,html.indexOf('}',start));
  };
  const number=(rule,prop)=>{
    const match=rule.match(new RegExp('(?:^|;|\\n)\\s*'+prop+':\\s*([0-9.]+)px'));
    assert.ok(match,prop);
    return Number(match[1]);
  };
  const panel=cssRule('.field-label.arena-label-managed'), paint=cssRule('.field-label .arena-label-row'),
    group=cssRule('.field-label .arena-club-logos'), row=cssRule('.field-label .arena-club-logo-row'), logo=cssRule('.arena-club-logo img');
  assert.match(cssRule('.field-label'),/color:#fff;/);
  assert.match(cssRule('.arena-club-logo .arena-club-fallback'),/color:#fff;/);
  assert.match(panel,/background:transparent;/);
  assert.match(panel,/padding:0;/);
  assert.match(panel,/border:0;/);
  assert.match(panel,/box-shadow:none;/);
  assert.match(panel,/min-width:0;/);
  assert.match(panel,/width:max-content;/);
  assert.match(panel,/max-width:min\(420px,/);
  assert.match(panel,/margin:0 !important;/);
  assert.match(panel,/align-items:flex-start;/);
  assert.match(panel,/visibility:hidden;/);
  assert.match(cssRule('.field-label.arena-label-managed.is-positioned'),/visibility:visible;/);
  assert.match(paint,/background:#000;/);
  assert.match(paint,/width:max-content;/);
  assert.match(paint,/min-width:0;/);
  assert.match(paint,/max-width:100%;/);
  assert.match(group,/align-items:flex-start;/);
  assert.doesNotMatch(group,/background:/);
  assert.match(row,/flex-wrap:nowrap;/);
  assert.equal(number(row,'gap'),3);
  assert.equal(number(logo,'width'),32.5);
  assert.equal(number(logo,'height'),32.5);
  console.log("PASS: independent black backgrounds, intrinsic row widths, larger name limit and unchanged logos");

  // Test actual generated labels, including long names and partial final rows.
  for(const n of [0,1,2,3,6,7,9,11,12,13]){
    const clubs=Array.from({length:n},(_,i)=>({id:String(i),name:'Klubb '+i,logo:'https://staticcdn.svenskfotboll.se/img/teamssm/'+(i+1)+'.png'}));
    ev('arenaClubCatalog.set("row-test",'+JSON.stringify(clubs)+')');
    const label=ev('arenaClubLabel({sport:"football",key:"row-test",name:"Roslagens Sparbank Arena, Norrtälje"},true)');
    assert.ok(label.startsWith('<span class="arena-label-row arena-club-name">Roslagens Sparbank Arena, Norrtälje</span>'));
    const matches=[...label.matchAll(/<div class="arena-label-row arena-club-logo-row">([\s\S]*?)<\/div>/g)];
    assert.equal(matches.length,Math.ceil(n/6));
    assert.deepEqual(matches.map(m=>(m[1].match(/class="arena-club-logo"/g)||[]).length),
      Array.from({length:Math.ceil(n/6)},(_,i)=>Math.min(6,n-i*6)));
    assert.equal((label.match(/<img /g)||[]).length,n);
  }
  ev('arenaClubCatalog.delete("row-test")');
  // A leader should land on the shorter logo row when that is closest,
  // rather than stop in the transparent area inside the bounding box.
  const r={x:100,y:100,w:260,h:64}, rows=[{x:0,y:0,w:260,h:22},{x:0,y:22,w:70,h:42}];
  const nearest=pos=>JSON.parse(ev('JSON.stringify(nearestArenaLabelPoint('+JSON.stringify(pos)+','+JSON.stringify(r)+','+JSON.stringify(rows)+'))'));
  assert.deepEqual(nearest({x:180,y:151}),{x:170,y:151});
  assert.deepEqual(nearest({x:370,y:150}),{x:360,y:122});
  console.log("PASS: long arena name, one to thirteen logos, short final rows and leader endpoints");

  const cat=JSON.parse(fs.readFileSync(path.join(root,'data/ArenaClubCatalog.json'),'utf8'));
  const allKeys=Object.keys(cat.arenas);
  const special={
    "hockey:arena:111":["Djurgårdens IF","AIK"],
    "hockey:arena:175":["Djurgårdens IF","AIK"]
  };
  assert.deepEqual(Object.keys(cat.mapDisplayOverrides).sort(),Object.keys(special).sort());
  assert.equal(ev('arenaClubDisplayOverrides.size'),2);
  const cmp=(a,b)=>(Number(b.homeMatches)||0)-(Number(a.homeMatches)||0)||a.name.localeCompare(b.name,"sv")||a.id.localeCompare(b.id,"sv");
  for(const [key,expected] of Object.entries(special)){
    const entries=cat.mapDisplayOverrides[key];
    assert.deepEqual(entries.map(c=>c.name).sort(),[...expected].sort());
    assert.ok(entries.every(c=>c.kind==="display_override"&&Number.isInteger(c.homeMatches)&&c.homeMatches>=0));
    // The full seasonal association catalog is retained.
    assert.deepEqual(JSON.parse(ev('JSON.stringify(arenaClubCatalog.get('+JSON.stringify(key)+'))')),cat.arenas[key]);
    const sorted=[...entries].sort(cmp).map(c=>c.name);
    assert.deepEqual(JSON.parse(ev('JSON.stringify(arenaMapClubs({sport:"hockey",key:'+JSON.stringify(key)+'},true).map(c=>c.name))')),sorted);
  }
  const priorityKey="hockey:cluster:46";
  assert.deepEqual(Object.keys(cat.mapDisplayPriorities).sort(),[priorityKey,"hockey:cluster:54"].sort());
  assert.equal(ev('arenaClubDisplayPriorities.size'),2);
  assert.deepEqual(cat.mapDisplayPriorities["hockey:cluster:54"].map(c=>c.id),["Frölunda HC"]);
  const sc=JSON.parse(ev('JSON.stringify(arenaMapClubs({sport:"hockey",key:"hockey:cluster:54"},true).map(c=>c.id))'));
  assert.deepEqual(sc,["Frölunda HC",...cat.arenas["hockey:cluster:54"].filter(c=>c.id!=="Frölunda HC").sort(cmp).map(c=>c.id)]);
  assert.equal(sc.filter(c=>c==="Frölunda HC").length,1);
  assert.deepEqual(cat.mapDisplayPriorities[priorityKey].map(c=>c.id),["Frölunda HC"]);
  const frArena=JSON.stringify({sport:"hockey",key:priorityKey});
  const frClubs=()=>JSON.parse(ev('JSON.stringify(arenaMapClubs('+frArena+',true).map(c=>c.id))'));
  assert.deepEqual(frClubs(),["Frölunda HC",...cat.arenas[priorityKey].filter(c=>c.id!=="Frölunda HC").sort(cmp).map(c=>c.id)]);
  // Pinned club stays first even if another club has more matches, and
  // is not duplicated if it becomes an ordinary association later.
  const originalFr=JSON.parse(ev('JSON.stringify(arenaClubCatalog.get('+JSON.stringify(priorityKey)+'))'));
  ev('arenaClubCatalog.set('+JSON.stringify(priorityKey)+','+JSON.stringify([...originalFr.filter(c=>c.id!=="Frölunda HC"),{id:"Frölunda HC",name:"Frölunda HC",homeMatches:1},{id:"New Club",name:"New Club",homeMatches:1000}])+')');
  assert.equal(frClubs()[0],"Frölunda HC");
  assert.equal(frClubs()[1],"New Club");
  assert.equal(frClubs().filter(c=>c==="Frölunda HC").length,1);
  ev('arenaClubCatalog.set('+JSON.stringify(priorityKey)+','+JSON.stringify(originalFr)+')');
  console.log("PASS: Frölunda first at Frölundaborg and Scandinavium, retaining other clubs and avoiding duplicates");
  // Sorting also handles ties and zero/missing match counts without editing
  // the source array. Swedish alphabetical order is the tiebreaker.
  const rank=[{id:"b",name:"B",homeMatches:5},{id:"a",name:"A",homeMatches:3},
    {id:"c",name:"C",homeMatches:5},{id:"d",name:"D",homeMatches:0},{id:"e",name:"E"}];
  ev('arenaClubCatalog.set("rank-test",'+JSON.stringify(rank)+')');
  assert.deepEqual(JSON.parse(ev('JSON.stringify(arenaMapClubs({sport:"football",key:"rank-test"},true).map(c=>c.id))')),["b","c","a","d","e"]);
  assert.deepEqual(JSON.parse(ev('JSON.stringify(arenaClubCatalog.get("rank-test"))')),rank);
  ev('arenaClubCatalog.delete("rank-test")');
  console.log("PASS: two replacement exceptions and two priority rules and descending seasonal home-match order");
  const sports=["hockey","football"];
  for(const sport of sports){
    ev('sportMode='+JSON.stringify(sport)+';rebuildDates();render()');
    getEl('showAllArenas').checked=false;getEl('showAllArenas').dispatch('change');
    assert.equal(ev('window.__mapStub.markers.length'),ev('groupByArena(visibleGamesForSelectedDate()).length'));
    assert.equal(ev('window.__mapStub.markers.some(m=>m.tooltip.includes("arena-club-logos"))'),false);
    assert.ok(ev('window.__mapStub.markers.every(m=>m.tooltipOptions.className==="field-label arena-label-managed")'));
    getEl('showAllArenas').checked=true;getEl('showAllArenas').dispatch('change');
    const keys=JSON.parse(ev('JSON.stringify(allKnownArenas().map(a=>a.key))'));
    assert.equal(new Set(keys).size,keys.length);
    const missing=allKeys.filter(k=>k.startsWith(sport+":")&&!keys.includes(k));
    assert.deepEqual(missing,[],"Catalog keys must resolve to real map arenas");
    assert.equal(ev('window.__mapStub.markers.length'),keys.length);
    assert.ok(ev('window.__mapStub.markers.some(m=>m.tooltip.includes("arena-club-logos"))'));
    assert.ok(ev('window.__mapStub.markers.every(m=>m.tooltip.includes("arena-club-logos") ? m.tooltipOptions.className==="field-label arena-label-managed has-clubs" && m.tooltip.includes("arena-club-name") : m.tooltipOptions.className==="field-label arena-label-managed")'));
    assert.ok(ev(`window.__mapStub.markers.some(m=>m.tooltip.includes('width="33" height="33"'))`));
    // Every mapped cluster displays association names, even if an image is unavailable.
    assert.equal(ev('window.__mapStub.markers.filter(m=>m.tooltip.includes("arena-club-logos")).length'),allKeys.filter(k=>k.startsWith(sport+":")).length);
    assert.equal(ev('window.__mapStub.markers.some(m=>m.tooltip.includes("arena-club-logos")&&!m.popup.includes("Hemmaklubbar:")&&!m.popup.includes("<b>Klubbar:</b>"))'),false);
    // Inspect the actual tooltip for every arena, not just the sort helper.
    const markers=JSON.parse(ev('JSON.stringify(window.__mapStub.markers.map(m=>({tooltip:m.tooltip,popup:m.popup})))'));
    assert.equal(markers.length,keys.length);
    for(let i=0;i<keys.length;i++){
      const ordinary=[...(cat.mapDisplayOverrides[keys[i]]||cat.arenas[keys[i]]||[])].sort(cmp);
      const priorities=cat.mapDisplayPriorities[keys[i]]||[];
      const expected=[...priorities,...ordinary.filter(c=>!priorities.some(p=>p.id===c.id))];
      const names=[...markers[i].tooltip.matchAll(/class="arena-club-logo" title="([^"]*)"/g)].map(m=>m[1]);
      const escaped=expected.map(c=>ev('escapeHtml('+JSON.stringify(c.name)+')'));
      assert.deepEqual(names,escaped,keys[i]+" logo order");
      if(priorities.length){
        assert.ok(markers[i].popup.includes("<b>Klubbar:</b>"));
        assert.ok(markers[i].tooltip.includes('alt="Frölunda HC"'));
      }
      if(special[keys[i]]){
        assert.ok(markers[i].popup.includes("<b>Klubbar:</b>"));
        assert.equal((markers[i].tooltip.match(/<img /g)||[]).length,expected.length);
      }
    }
    console.log("PASS",sport,keys.length,"map markers,",allKeys.filter(k=>k.startsWith(sport+":")).length,"with clubs");
    getEl('showAllArenas').checked=false;getEl('showAllArenas').dispatch('change');
    assert.equal(ev('window.__mapStub.markers.some(m=>m.tooltip.includes("arena-club-logos"))'),false);
    assert.ok(ev('window.__mapStub.markers.every(m=>m.tooltipOptions.className==="field-label arena-label-managed")'));
  }
  ev('sportMode="football"');
  assert.equal(ev('allKnownArenas().filter(a=>a.name==="Björkvallen").length'),3);
  assert.equal(ev('new Set(allKnownArenas().filter(a=>a.name==="Björkvallen").map(a=>a.key)).size'),3);
  assert.ok(ev('allKnownArenas().find(a=>a.name==="Härryda") && arenaClubCatalog.get(allKnownArenas().find(a=>a.name==="Härryda").key).some(c=>c.name==="Härryda IF")'));
  assert.ok(ev('!arenaClubCatalog.get(allKnownArenas().find(a=>a.name==="Härlanda Park").key).some(c=>c.name==="Härryda IF")'));
  assert.equal(ev('arenaClubLabel({sport:"football",key:"test",name:"<&"},false)'),'<span class="arena-label-row arena-club-name">&lt;&amp;</span>');
  ev('arenaClubCatalog.set("test",[{id:"x",name:"<bad>",logo:"javascript:alert(1)"}])');
  assert.ok(ev('arenaClubLabel({sport:"football",key:"test",name:"<&"},true).includes("&lt;bad&gt;")'));
  assert.equal(ev('arenaClubLabel({sport:"football",key:"test",name:"<&"},true).includes("javascript:")'),false);
  ev('arenaClubCatalog.clear();render()');
  assert.equal(ev('window.__mapStub.markers.some(m=>m.tooltip.includes("arena-club-logos"))'),false);
  console.log("PASS: disambiguation, Härryda, unsafe URL, fallback and checkbox");

  // Geometry tests: actual label dimensions are passed into the same
  // collision algorithm used by the browser, with all arena dots reserved.
  function pack(items,w,h,blocked=[]){
    return JSON.parse(ev('JSON.stringify([...packArenaLabels('+JSON.stringify(items)+','+w+','+h+','+JSON.stringify(blocked)+')])'));
  }
  function validate(items, placements, width,height,blocked=[]){
    const hits=(a,b)=>a.x<b.x+b.w&&a.x+a.w>b.x&&a.y<b.y+b.h&&a.y+a.h>b.y;
    const dots=items.filter(a=>a.x>=0&&a.x<=width&&a.y>=0&&a.y<=height).map(a=>{
      const r=(a.radius||5)+1;return {x:a.x-r,y:a.y-r,w:2*r,h:2*r};
    });
    const used=[];
    for(const [key,r] of placements){
      assert.ok(items.some(a=>a.key===key),'Known arena');
      assert.ok(r.x>=5&&r.y>=5&&r.x+r.w<=width-5&&r.y+r.h<=height-5,'Inside viewport');
      const expanded={x:r.x-4,y:r.y-4,w:r.w+8,h:r.h+8};
      assert.ok(![...used,...dots,...blocked].some(b=>hits(expanded,b)),'No colliding arena label, dot or control');
      used.push(r);
    }
    assert.equal(new Set(placements.map(([k])=>k)).size,placements.length);
  }
  const sparse=[{key:'a',x:120,y:120,w:88,h:24,active:true,radius:7},
    {key:'b',x:320,y:220,w:72,h:55},{key:'c',x:530,y:440,w:156,h:55}];
  let placed=pack(sparse,800,600);
  assert.equal(placed.length,sparse.length);
  validate(sparse,placed,800,600);
  for(const [k,r] of placed){
    const a=sparse.find(x=>x.key===k);
    assert.ok(r.x-a.x<=15&&r.x>=a.x,'Sparse layout stays next to true position');
  }
  const crowded=Array.from({length:12},(_,i)=>({key:'c'+i,x:300,y:250,w:100+(i%3)*20,h:52,active:i===0,radius:7}));
  const control={x:5,y:5,w:50,h:95};
  const fixed=pack(crowded,640,520,[control]);
  assert.equal(fixed.length,crowded.length);
  validate(crowded,fixed,640,520,[control]);
  assert.equal(fixed[0][0],'c0','Active arena goes first');
  assert.deepEqual(pack([...crowded].reverse(),640,520,[control]),fixed,'Deterministic for same viewport');
  const edge=[{key:'top',x:0,y:0,w:95,h:53},{key:'bottom',x:359,y:479,w:105,h:54},
    {key:'out',x:-100,y:20,w:80,h:20}];
  placed=pack(edge,360,480,[control]);
  assert.equal(placed.length,2);
  validate(edge,placed,360,480,[control]);
  const saturated=Array.from({length:120},(_,i)=>({key:'s'+i,x:120+i%12,y:150+Math.floor(i/12),w:110,h:55,active:i===0,radius:5}));
  const original=JSON.stringify(saturated);
  placed=pack(saturated,320,460);
  assert.ok(placed.length>0&&placed.length<saturated.length);
  validate(saturated,placed,320,460);
  assert.equal(JSON.stringify(saturated),original,'No change to the true arena coordinates');
  const spread=saturated.map((a,i)=>({...a,x:30+(i%10)*150,y:40+Math.floor(i/10)*95}));
  const zoomed=pack(spread,1550,1200);
  assert.equal(zoomed.length,spread.length);
  validate(spread,zoomed,1550,1200);
  console.log('PASS: non-overlapping labels, edge controls, active priority, saturation and zoom recovery');

  // Exercise the Leaflet adapter with measured tooltip elements, map
  // transforms, and leader lines. No browser substitute for visual QA.
  const layout=ev(`(()=>{
    const box=document.createElement("div");
    box.clientWidth=400;box.clientHeight=300;
    box.parentElement=document.createElement("div");
    box.getBoundingClientRect=()=>({left:0,top:0,width:400,height:300});
    let leaderLines=[];
    arenaLabelLeaders={clearLayers(){leaderLines=[];}};
    L.point=(x,y)=>({x,y});
    L.DomUtil={setPosition(el,p){el.position=p;}};
    L.polyline=(endpoints,options)=>({addTo(){leaderLines.push({endpoints,options});}});
    map={
      getContainer:()=>box,getSize:()=>({x:400,y:300}),
      latLngToContainerPoint:p=>({x:p[0],y:p[1]}),
      containerPointToLayerPoint:p=>({x:p.x-30,y:p.y+20}),
      containerPointToLatLng:p=>[p.x,p.y]
    };
    arenaLabelRecords=Array.from({length:6},(_,i)=>{
      const el=document.createElement("div");
      el.offsetWidth=94;el.offsetHeight=52;
      return {key:String(i),latlng:[180,140],active:i===0,radius:5,
        marker:{getTooltip:()=>({getElement:()=>el})}};
    });
    layoutArenaLabels();
    const result=arenaLabelRecords.map(r=>{
      const el=r.marker.getTooltip().getElement();
      return {coords:r.latlng,shown:el.classList.contains("is-positioned"),
        position:el.position&&{x:el.position.x+30,y:el.position.y-20,w:94,h:52}};
    });
    const leaders=leaderLines.map(l=>({from:l.endpoints[0],interactive:l.options.interactive}));
    suspendArenaLabels();
    const hidden=box.classList.contains("arena-labels-moving")&&leaderLines.length===0;
    clearArenaLabelLayout();
    return JSON.stringify({result,leaders,hidden,cleared:arenaLabelRecords.length===0});
  })()`);
  const adapter=JSON.parse(layout);
  assert.equal(adapter.result.filter(r=>r.shown).length,6);
  assert.equal(adapter.leaders.length,6);
  assert.ok(adapter.result.every(r=>r.coords[0]===180&&r.coords[1]===140));
  assert.ok(adapter.leaders.every(l=>l.from[0]===180&&l.from[1]===140&&l.interactive===false));
  validate(Array.from({length:6},(_,i)=>({key:String(i),x:180,y:140,w:94,h:52})),
    adapter.result.map((r,i)=>[String(i),r.position]),400,300);
  assert.ok(adapter.hidden&&adapter.cleared);
  console.log('PASS: Leaflet adapter, leader lines, map transforms and cleanup');


})().catch(err=>{console.error(err);process.exitCode=1;});

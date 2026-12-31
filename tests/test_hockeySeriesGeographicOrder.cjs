const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "LocalSports.html"), "utf8");
const part = (start, end) => {
  const a = html.indexOf(start), b = html.indexOf(end, a + start.length);
  assert.ok(a >= 0 && b > a, start);
  return html.slice(a, b);
};
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.textContent = ""; }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); return child; }
  replaceChildren(...children) { this.children = children; }
  addEventListener() {}
  setAttribute() {}
}
const root = new Element("div");
const context = vm.createContext({
  URL, document: { getElementById: () => root, createElement: tag => new Element(tag) },
  hockeySeriesEntries: new Map(), hockeySeriesFilterOff: new Set(),
  hockeySeriesExpanded: new Set(), hockeyCatalogError: "",
  seriesRanking: new Map(), seriesRankingByName: new Map(),
  hockeyGroupRule: p => "g:" + JSON.stringify(p)
});
const run = source => vm.runInContext(source, context);
run([
  part("function seriesKey(game){", "function sportName(){"),
  part("function seriesRankKeyFromValues(", "async function loadSeriesRanking(){"),
  part("function getSeriesRanking(game){", "function updateSortPills(){"),
  part("function hockeyRanking(game){", "async function loadHockeySeriesCatalog(){"),
  "let hockeyTreeControls=[];",
  part("function makeHockeyTree(){", "function haversineKm("),
  part("function absoluteUrl(", "function linkedText(")
].join("\n"));
const hockey = (series, adminHost = "Svenska Ishockeyförbundet", seriesUrl = "") =>
  ({ sport: "hockey", series, adminHost, seriesUrl });
const groups = games => JSON.parse(run("JSON.stringify(groupBySeries(" + JSON.stringify(games) + ").map(g=>g.name))"));
const setEntries = games => {
  run("hockeySeriesEntries.clear(); for(const game of " + JSON.stringify(games) +
    "){const e=fallbackHockeySeries(game);hockeySeriesEntries.set(e.key,e);}");
};
const regions = ["Region Norr", "Region Väst", "Region Öst", "Region Syd"];

// Real same-ID national leagues and general Norra/Norr/Södra/Syd pairs.
for (const family of ["Hockeyettan", "U18 Herr Nationell", "U20 Herr Nationell"]) {
  for (const [north,south] of [["Norra","Södra"],["Norr","Syd"],["Norra","Syd"],["Norr","Södra"]]) {
    const games = [hockey(family+" "+north,"Svenska Ishockeyförbundet","/Overview/123"),
                   hockey(family+" "+south,"Svenska Ishockeyförbundet","/Overview/123")];
    const expected = [family+" "+south, family+" "+north];
    assert.deepEqual(groups(games), expected, "fallback national");
    setEntries(games);
    assert.deepEqual(groups(games), expected, "catalogue national");
    context.hockeySeriesEntries.clear();
  }
}
// Genuine directions are whole words: club names containing Syd/Norr as
// substrings are not promoted; ambiguous combined divisions are neutral.
assert.equal(run('hockeyGeographicRank({scope:"Nationell",name:"Norrbotten U16"})'),1);
assert.equal(run('hockeyGeographicRank({scope:"Nationell",name:"U16 Norr/Syd"})'),1);
assert.equal(run('hockeyGeographicRank({scope:"Nationell",name:"Hockeyettan Södra"})'),2);

// All prior levels have strictly higher priority than geography.
const national = ["U18 Herr Nationell Syd","U20 Herr Nationell Norr",
  "Hockeyettan Södra","Hockeyettan Norra","SHL","SDHL","HockeyAllsvenskan",
  "U20 Dam Nationell Syd","U18 Herr Nationell Norr"].map(n=>hockey(n));
assert.deepEqual(groups(national),["SHL","HockeyAllsvenskan","Hockeyettan Södra","Hockeyettan Norra","SDHL",
  "U20 Herr Nationell Norr","U20 Dam Nationell Syd","U18 Herr Nationell Syd","U18 Herr Nationell Norr"]);

// Regional pairwise order, with senior herr, senior dam, older age first,
// and division rank taking precedence over the geographical tie-break.
const regional = regions.flatMap(r => [
  "HockeyTvåan Herr", "HockeyTrean Herr", "HockeyTvåan Dam",
  "U20 Herr Regional", "U18 Pojk Regional", "U18 Flick Regional"
].map(n=>hockey(n+" "+r,r)));
const expectedRegional = ["HockeyTvåan Herr","HockeyTrean Herr","HockeyTvåan Dam",
  "U20 Herr Regional","U18 Pojk Regional","U18 Flick Regional"]
  .flatMap(n=>[...regions].reverse().map(r=>n+" "+r));
assert.deepEqual(groups(regional),expectedRegional);
setEntries(regional);
assert.deepEqual(groups(regional),expectedRegional);

// The catalogue's region, not merely a direction in a display name,
// controls the regional order. Unknown regions are last within a tie.
const stored = run(`(()=>{
  const make=(key,region)=>({key,name:key,scope:"Regional",region,rank:2020065,gender:"Senior herr",level:""});
  return [make("A", "Region Norr"),make("B","Region Väst"),make("C","Region Öst"),make("D","Region Syd"),
          make("0","Regionöverskridande / ej fastställd region")].sort(compareHockeySeriesOrder).map(e=>e.name).join(",");
})()`);
assert.equal(stored,"D,C,B,A,0");

// Same regional tie-break also covers districts, without putting district
// senior games before regional youth games (scope rank still comes first).
context.hockeySeriesEntries.clear();
const districts = [
  hockey("U16 P Grupp 1", "Norrbottens Ishockeyförbund"),
  hockey("U16 P Grupp 2", "Dalarnas Ishockeyförbund"),
  hockey("U16 P Grupp 3", "Stockholms Ishockeyförbund"),
  hockey("U16 P Grupp 4", "Göteborgs Ishockeyförbund")
];
assert.deepEqual(groups(districts),["U16 P Grupp 4","U16 P Grupp 3","U16 P Grupp 2","U16 P Grupp 1"]);
assert.deepEqual(groups([hockey("HockeyTvåan Herr", "Göteborgs Ishockeyförbund"),
  hockey("U14 Regional Norr", "Region Norr")]),["U14 Regional Norr","HockeyTvåan Herr"]);

// Inspect actual tree rendering, not only the comparison helper.
setEntries([...national,...regional,...districts]);
run("buildHockeySeriesTree()");
const groupsAt = node => node.children.filter(e=>e.tag==="details");
const labelOf = d => d.children[0].children[1].textContent;
const group = (node,label) => groupsAt(node).find(d=>labelOf(d)===label);
const content = d => d.children[1];
const regionTree = content(group(root,"Regional"));
assert.deepEqual(groupsAt(regionTree).map(labelOf),["Region Syd","Region Öst","Region Väst","Region Norr"]);
const nationalTree = content(group(root,"Nationell"));
const senior = content(group(nationalTree,"Senior herr"));
assert.deepEqual(senior.children.filter(e=>e.tag==="label").map(e=>e.children[1].textContent),
  ["SHL","HockeyAllsvenskan","Hockeyettan Södra","Hockeyettan Norra"]);

// Football must continue to use original ranking and alphabetical ties.
const football = ["Division Norra","Division Södra"].map(series=>({sport:"football",series}));
run('seriesRankingByName.set("Division Norra",{rank:10});seriesRankingByName.set("Division Södra",{rank:10});');
assert.deepEqual(groups(football),["Division Norra","Division Södra"]);

console.log("PASS: national South before North; regional South, East, West, North; existing priorities, loaded and fallback entries, settings tree and football");

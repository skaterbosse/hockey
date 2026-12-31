const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(path.join(__dirname,'..','LocalSports.html'),'utf8');
const ranking=html.slice(html.indexOf('function hockeyRanking(game){'),html.indexOf('async function loadHockeySeriesCatalog(){'));
const key=html.slice(html.indexOf('function seriesKey(game){'),html.indexOf('function sportName(){'));
const context=vm.createContext({});
vm.runInContext(key+ranking,context);
const result=(series,adminHost="",extra={})=>{
  const game={sport:"hockey",series,adminHost,...extra};
  return JSON.parse(vm.runInContext('JSON.stringify(fallbackHockeySeries('+JSON.stringify(game)+'))',context));
};
for(const [host,region] of [["Göteborgs Ishockeyförbund","Region Syd"],["Dalanas Ishockeyförbund","Region Väst"],["Upplands Ishockeyförbund","Region Öst"],["Norrbottens Ishockeyförbund","Region Norr"]]){
  for(const name of ["International U16 Cup","Nationell U16 Cup","Grupp 1"]){
    const x=result(name,host);assert.equal(x.scope,"Distrikt");assert.equal(x.region,region);
  }
}
assert.equal(result("International U16 Cup, Göteborgs Ishockeyförbund","",{homeName:"Vålerenga"}).scope,"Distrikt");
assert.equal(result("Cup, Göteborgs Ishockeyförbund","Region Syd").scope,"Regional");
assert.equal(result("Cup, Region Syd","Svenska Ishockeyförbundet").scope,"Nationell");
assert.equal(result("Cup, Svenska Ishockeyförbundet","Göteborgs Ishockeyförbund").scope,"Distrikt");
assert.equal(result("JVM","Svenska Ishockeyförbundet").scope,"Internationell");
assert.equal(result("U20 5-Nations").scope,"Internationell");
assert.equal(result("International Youth Cup").scope,"Oklassificerat");
assert.equal(result("SHL").scope,"Nationell");
assert.equal(result("TV-pucken Slutspel","Göteborgs Ishockeyförbund").scope,"Nationell");
const reps=result("Distriktslag U16","Göteborgs Ishockeyförbund",{homeClubs:"Småland",awayClubs:"Göteborg"});
assert.equal(reps.scope,"Regional");assert.equal(reps.region,"Region Syd");
assert.ok(result("SHL").rank>result("International U16 Cup","Göteborgs Ishockeyförbund").rank);
const checkSibling=(conflict)=>{
  const candidates=[
    result("International U16 Cup","Göteborgs Ishockeyförbund",{seriesUrl:"/ScheduleAndResults/Overview/123456"}),
    result("Pl. 1-4","",{seriesUrl:"/ScheduleAndResults/Overview/123456"})];
  if(conflict) candidates.push(result("Grupp 2","Region Syd",{seriesUrl:"/ScheduleAndResults/Overview/123456"}));
  const checked=JSON.parse(vm.runInContext("(()=>{const e="+JSON.stringify(candidates)+";inheritHockeyOrganiser(e);return JSON.stringify(e);})()",context));
  assert.equal(checked[1].scope,conflict?"Oklassificerat":"Distrikt");
};
checkSibling(false);checkSibling(true);
console.log("PASS: organiser priority, true international competitions, district teams, and ordering");

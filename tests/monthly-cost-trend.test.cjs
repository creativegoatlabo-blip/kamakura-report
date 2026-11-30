const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {buildCostConfig}=require('../assets/trend-granularity.js');
const read=name=>JSON.parse(fs.readFileSync(name+'.html','utf8').match(/const reportData\s*=\s*(\{.*?\});/s)[1]);
test('every report offers monthly cost in both selectors with a twelve-month series',()=>{
 for(const f of fs.readdirSync('.').filter(f=>f.endsWith('.html')&&f!=='index.html')){
  const html=fs.readFileSync(f,'utf8');const d=read(f.slice(0,-5));const t=d.monthly_cost_trend;
  assert.equal((html.match(/value="monthly_cost"/g)||[]).length,2,f);
  assert.equal(t.current_cost.length,12);assert.equal(t.previous_cost.length,12);
  assert.deepEqual(t.labels,d.monthly_trend.labels);
  assert.ok([...t.current_cost,...t.previous_cost].every(v=>v===null||(Number.isInteger(v)&&v>=0)));
 }
});
test('October uses the latest snapshot, September uses the approved published value, and forecast months are not zero',()=>{
 const t=read('all_course_report').monthly_cost_trend;
 assert.equal(t.current_cost[5],7606041);
 assert.equal(t.current_cost[6],8310920);assert.equal(t.current_meta[6].provisional,false);assert.equal(t.current_meta[6].through,'2026-11-30');
 assert.equal(t.current_cost[4],6271551);
 assert.equal(t.current_meta[4].adopted_from_published_report,true);
 assert.ok(t.current_cost.slice(7).every(v=>v===null));
 assert.equal(t.current_meta[5].through,'2026-10-31');
 assert.equal(t.current_meta[5].provisional,true);
 const config=buildCostConfig(t);
 assert.equal(config.options.plugins.tooltip.callbacks.afterLabel({datasetIndex:0,dataIndex:5}),'2026-10（全月）・暫定額');
 assert.equal(config.data.datasets[0].spanGaps,false);
});
test('regional views do not allocate shared listing fees to a store',()=>{
 const all=read('all_course_report').monthly_cost_trend;
 const kanto=read('kamakura_course_report').monthly_cost_trend;
 const osaka=read('course_report').monthly_cost_trend;
 assert.equal(kanto.current_cost[5],5917078);assert.equal(osaka.current_cost[5],1368963);
 assert.equal(all.current_cost[5]-kanto.current_cost[5]-osaka.current_cost[5],320000);
 for(const stem of ['yokohama_course_report','kuramae_course_report'])assert.deepEqual(read(stem).monthly_cost_trend.current_cost,kanto.current_cost);
 assert.equal(kanto.current_meta[5].provisional,false);
});
test('historical fiscal years include acquired later months in the same fiscal year',()=>{
 const jan=read('all_course_report_2026_01').monthly_cost_trend;
 assert.equal(jan.current_meta[0].month,'2025-05');
 assert.equal(jan.current_meta[8].month,'2026-01');
 assert.equal(jan.current_cost[8],9187324);
 assert.equal(jan.current_meta[11].month,'2026-04');
 assert.equal(jan.current_cost[11],8888275);
 assert.ok(jan.previous_cost.every(v=>v===null));
});

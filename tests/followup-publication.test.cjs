const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs');
const stems=['all_course_report','kamakura_course_report','yokohama_course_report','course_report','kuramae_course_report'];
const read=(stem,month='11')=>{const html=fs.readFileSync(stem+'_2026_'+month+'.html','utf8');return {html,data:JSON.parse(html.match(/id="visitFollowupData">(.*?)<\/script>/s)[1])};};
test('published follow-up denominators, rates, maturity and store totals agree',()=>{
 for(const month of ['10','11']){
  const reports=stems.map(s=>read(s,month)),all=reports[0].data;
  for(const {html,data} of reports){
   assert.equal(data.cutoff,month==='10'?'2026-10-31':'2026-11-30');assert.equal(data.cohort_start,'2026-07-01');assert.equal((html.match(/id="visitFollowupSection"/g)||[]).length,1);
   if(month==='10')assert.match(html,/見学予定日ベース・実来店確認ではありません/);
   else {
    assert.doesNotMatch(html,/id="visitBridalConversionSection"|id="ledgerSalesSection"|11月 売上・客数・客単価/);
    assert.match(html,/分母に入る組[\s\S]*分子に入る組[\s\S]*<\/figure>\s*<div class="overflow-x-auto"><table class="followup-table">/);
    assert.match(html,/7\/1〜10\/31/);
    assert.match(html,/7\/1〜9\/1/);
    assert.match(html,/予約管理に登録された見学予定日で集計/);
   }
   for(const row of data.months)for(const days of [30,90]){const v=row['days_'+days];assert.equal(v.eligible+v.pending,row.total_groups);assert.ok(v.converted<=v.eligible);assert.equal(v.rate,v.eligible?Math.round(v.converted/v.eligible*1000)/10:null);assert.equal(v.status,row.total_groups===0?'no_cohort':v.pending?'tracking':'complete');}
  }
  for(let i=0;i<all.months.length;i++)for(const days of [30,90])for(const k of ['eligible','converted','pending'])assert.equal(all.months[i]['days_'+days][k],reports.slice(1).reduce((n,r)=>n+r.data.months[i]['days_'+days][k],0));
 }
 const {data,html}=read('all_course_report');const october=data.months.find(x=>x.month==='2026-10');assert.deepEqual(october.days_30,{eligible:53,converted:22,pending:0,rate:41.5,status:'complete'});
 assert.match(html,/22 \/ 53組/);assert.equal(october.days_30.pending,0);
 const archive=read('all_course_report','10');assert.match(archive.html,/現在の取消状態による参考値/);assert.equal(archive.data.months.at(-1).days_30.eligible,0);assert.ok(!archive.data.months.some(x=>x.month==='2026-11'));
});
test('all stores can be compared by month using the same figures as their individual reports',()=>{
 const [{html,data:all},...stores]=stems.map(s=>read(s));
 assert.match(html,/<option value="2026-08" selected>/);
 const months=[...html.matchAll(/data-followup-month="(2026-\d{2})">([\s\S]*?)<\/table>/g)];
 assert.deepEqual(months.map(([,month])=>month),all.months.map(row=>row.month).reverse());
 for(const [,month,table] of months)for(const {data} of stores){
  const row=data.months.find(entry=>entry.month===month);
  const line=[...table.matchAll(/<tr><th scope="row">([^<]+)<\/th>(.*?)<\/tr>/g)].find(([,store])=>store===data.store)[2];
  assert.ok(line.startsWith('<td>'+row.total_groups+'組</td>'));
  for(const days of [30,90]){
   const {rate,converted,eligible}=row['days_'+days];
   assert.ok(line.includes('>'+(rate===null?'—':rate.toFixed(1)+'%')+'</strong><span class="followup-store-counts">'+converted+' / '+eligible+'組</span>'));
  }
 }
});
test('latest and November archive follow-up sections match and historical WEB orders remain intact',()=>{
 for(const stem of stems){const latest=fs.readFileSync(stem+'.html','utf8'),archive=fs.readFileSync(stem+'_2026_11.html','utf8');assert.equal(latest.match(/<!-- visit-followup:start -->.*?<!-- visit-followup:end -->/s)[0],archive.match(/<!-- visit-followup:start -->.*?<!-- visit-followup:end -->/s)[0]);}
 const latest=fs.readFileSync('all_course_report.html','utf8');const web=JSON.parse(latest.match(/id="webOrdersData">(.*?)<\/script>/s)[1]);assert.equal(web.through,'2026-11-30');assert.equal(web.confirmed,1);assert.equal(web.statuses['入金待ち'],0);assert.equal(web.statuses['製作中'],1);assert.equal(web.total,1);assert.equal(web.observed_on,'2026-12-01');
});

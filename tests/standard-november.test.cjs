const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {buildMediaConfig}=require('../assets/trend-granularity.js');
const read=p=>JSON.parse(fs.readFileSync(p,'utf8').match(/const reportData\s*=\s*(\{.*?\});/s)[1]);
const stems=['all_course_report','kamakura_course_report','yokohama_course_report','course_report','kuramae_course_report'];
const sum=a=>a.reduce((s,v)=>s+(v??0),0);
const november=stem=>stem+'_2026_11.html';
test('the standard latest URLs match their month archives and retain November actuals',()=>{
 for(const stem of stems){
  const d=read(stem+'.html');
  assert.deepEqual(d,read(stem+'_'+d.daily_trend.month.replace('-','_')+'.html'));
  const html=fs.readFileSync(november(stem),'utf8'),closed=read(november(stem));
  assert.equal(closed.daily_trend.month,'2026-11');
  assert.equal(closed.daily_trend.accepted_through,'2026-11-30');
  assert.equal(read(stem+'_2026_10.html').daily_trend.month,'2026-10');
  assert.match(html,/<h1[^>]*>2026年11月/);assert.match(html,/<option value="ad_spend">/);assert.match(html,/<option value="ad_cpa">/);
  assert.equal(closed.new_monthly_trend.current_reservations[6],sum(closed.daily_trend.current_new_reservations));
 }
 const all=read(november('all_course_report'));assert.equal(all.cost_roas.cost,8310920);assert.equal(all.cost_roas.cpa,47764);assert.equal(all.new_monthly_trend.current_bridal[6],174);assert.equal(all.new_monthly_trend.current_reservations[6],434);
});
test('a weekly update reconciles its visible cutoff, bookings and carry-forward',()=>{
 const current=read('all_course_report.html');
 if(!current.receipt_summary)return;
 const counts=current.receipt_summary;
 const details=fs.readFileSync('all_course_report.html','utf8');
 const index=(Number(current.daily_trend.month.slice(5))+7)%12;
 assert.equal(counts.through,current.daily_trend.accepted_through);
 assert.equal(sum(current.daily_trend.current_new_reservations),counts.current.total);
 assert.equal(sum(current.daily_trend.current_new_bridal),counts.current.bridal);
 assert.equal(counts.current.total,counts.current.web+sum(stems.slice(1).map(stem=>read(stem+'.html').receipt_summary.current.total)));
 assert.equal(counts.current.bridal,counts.current.web+sum(stems.slice(1).map(stem=>read(stem+'.html').receipt_summary.current.bridal)));
 if(counts.previous?.bridal)assert.ok(details.includes('前年同期比 '+(counts.current.bridal/counts.previous.bridal*100).toFixed(1)+'%'));
 if(current.cost_roas.carry_forward_month){
  assert.equal(current.cost_roas.cost,sum(current.cost_roas.sources.map(source=>source.amount)));
  assert.equal(current.monthly_cost_trend.current_cost[index],null);
  assert.equal(current.cost_roas.cpa,null);
  assert.ok(current.daily_media.current_spend.every(amount=>amount===null));
 }
});
test('weekly CPA uses total spend divided by total bookings and excludes unobserved days',()=>{
 const d=read(november('all_course_report'));
 const day=buildMediaConfig(d,'daily','ad_spend'),week=buildMediaConfig(d,'weekly','ad_spend');assert.equal(day.data.labels.length,30);assert.deepEqual(week.data.labels,['11/01','11/02〜11/08','11/09〜11/15','11/16〜11/22','11/23〜11/29','11/30']);assert.ok(Math.abs(sum(day.data.datasets[0].data)-sum(week.data.datasets[0].data))<0.000001);
 const cpa=buildMediaConfig(d,'weekly','ad_cpa');assert.equal(cpa.data.datasets[0].data[1],sum(d.daily_media.current_spend.slice(1,8))/sum(d.daily_media.current_bridal.slice(1,8)));
 const mom=buildMediaConfig(d,'weekly','ad_cpa','mom');assert.equal(mom.data.datasets[1].data[1],sum(d.daily_media.previous_month_spend.slice(1,8))/sum(d.daily_media.previous_month_bridal.slice(1,8)));
 assert.ok(day.data.datasets[1].data.every(v=>v===null));
 const missing=structuredClone(d);missing.daily_media.current_spend[1]=null;assert.equal(buildMediaConfig(missing,'weekly','ad_cpa').data.datasets[0].data[1],null);
 const zero=structuredClone(d);zero.daily_media.current_bridal[0]=0;assert.equal(buildMediaConfig(zero,'daily','ad_cpa').data.datasets[0].data[0],null);
});
test('regional CPA uses all three Kanto stores without allocating spend to individual stores',()=>{
 const d=read(november('kamakura_course_report')),y=read(november('yokohama_course_report')),k=read(november('kuramae_course_report'));assert.deepEqual(d.daily_media,y.daily_media);assert.deepEqual(d.daily_media,k.daily_media);assert.equal(sum(d.daily_media.current_bridal),160);
 const all=read(november('all_course_report'));
 const web=JSON.parse(fs.readFileSync(november('all_course_report'),'utf8').match(/id="webOrdersData">([^<]+)/)[1]);
 assert.equal(web.confirmed,1);
 assert.equal(sum(all.daily_media.current_bridal),sum(d.daily_media.current_bridal)+sum(read(november('course_report')).daily_media.current_bridal)+web.confirmed);
 assert.equal(all.cost_roas.prev_month.bridal_count,156);
 assert.equal(all.cost_roas.prev_year.bridal_count,366);
});
test('monthly reports omit the daily acquisition table and preserve month and store navigation',()=>{
 for(const f of fs.readdirSync('.').filter(f=>f.endsWith('.html')&&f!=='index.html')){
  const html=fs.readFileSync(f,'utf8'),d=read(f);let selectedMonths=0;
  assert.doesNotMatch(html, /id="dailyAcquisitionSection"|日次の広告消化額・CPA・各予約数/, f);
  for(const [,attrs,label] of html.matchAll(/<option\s+([^>]+)>([^<]+)<\/option>/g)){
   const url=attrs.match(/value="([^"]+\.html)"/);if(url)assert.ok(fs.existsSync(url[1]),f+':'+url[1]);
   if(attrs.includes('selected')&&/^2026年\d+月$/.test(label)){selectedMonths++;assert.equal(Number(label.match(/年(\d+)/)[1]),Number(d.daily_trend.month.slice(5)),f)}
  }
  assert.equal(selectedMonths,1,f);
 }
});

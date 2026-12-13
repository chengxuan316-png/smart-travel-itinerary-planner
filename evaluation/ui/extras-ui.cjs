const {chromium}=require('playwright-core');
const assert=require('node:assert/strict');
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader']});
 try{
 const p=await b.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
 p.setDefaultTimeout(20000);
 p.on('pageerror',e=>console.log('page error',e.message));
 const button=name=>p.getByRole('button',{name,exact:true}).last().click();
 const input=name=>p.locator('[name="'+name+'"]');
 async function open(){
   await p.goto('http://127.0.0.1:4173/');
   await p.getByText('Tokyo',{exact:true}).first().click();
   await button('Plan trip');await p.locator('.assistant-open').click();
 }
 await open();
 await p.getByText('Tokyo forecast',{exact:true}).click();
 await button('Check forecast');
 await p.getByText('Open-Meteo',{exact:true}).waitFor();
 await p.locator('.trip-extras').screenshot({path:'out/weather.png'});
 if(await p.getByText('Preview indoor stops · ≥50%').count()){
   const pending=p.waitForResponse(r=>r.url().endsWith('/api/conditions'));
   await button('Preview indoor stops · ≥50%');
   const res=await pending; const data=await res.json(); console.log('preview',res.status(),data.reply||data.detail);
   if(res.ok())await button('Keep the current plan');
 }
 await p.getByText('Budget & preferences',{exact:true}).click();
 for(const [k,v] of Object.entries({adults:'2',food_daily:'3000',transport_daily:'800',lodging_nightly:'12000',limit_jpy:'55000'}))await input(k).fill(v);
 await input('pace').selectOption('relaxed');
 await button('Calculate budget');await p.locator('.extra-total').waitFor();
 console.log(await p.locator('.extra-total').innerText());
 assert.equal(await p.evaluate(()=>localStorage.getItem('trip.preferences.v1')),null);
 await button('Save preferences');
 await p.getByText('Saved on this browser.').waitFor();
 console.log('width',await p.evaluate(()=>document.documentElement.scrollWidth));
 await p.locator('.trip-extras').screenshot({path:'out/budget.png'});
 await open();
 await p.getByText('Budget & preferences · saved').click();
 assert.equal(await input('pace').inputValue(),'relaxed');
 assert.equal(await input('food_daily').inputValue(),'3000');
 await input('food_daily').fill('2500');await button('Update saved preferences');
 assert.equal(await p.evaluate(()=>JSON.parse(localStorage.getItem('trip.preferences.v1')).costs.food_daily),2500);
 await button('Delete preferences');
 assert.equal(await p.evaluate(()=>localStorage.getItem('trip.preferences.v1')),null);
 console.log('save, reload, update, delete OK');
 } finally {await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

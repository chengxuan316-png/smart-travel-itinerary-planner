const {chromium}=require('playwright-core');
const assert=require('node:assert/strict');
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader']});
  try {
    const p=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    p.setDefaultTimeout(25000);
    p.on('pageerror',e=>console.log(e.message));
    await p.goto('http://127.0.0.1:4173/');
    await p.getByText('Tokyo',{exact:true}).first().click();
    const button=name=>p.getByRole('button',{name,exact:true}).last().click();
    const initial=p.waitForResponse(r=>r.url().endsWith('/api/itinerary'));
    await button('Plan trip');
    const prior=await (await initial).json();
    const stops=trip=>trip.day_plans.map(day=>day.stops.map(s=>s.poi_id));
    await p.locator('.assistant-open').click();
    for(const action of ['Use this plan']){
      await p.getByText('Dates & rainy days',{exact:true}).click();
      await p.locator('input[name=start]').fill('2026-12-14');
      await p.locator('input[name=rain][value="2"]').check();
      const pending=p.waitForResponse(r=>r.url().endsWith('/api/conditions'));
      await button('Preview changes');
      const res=await pending;
      const r=await res.json();
      console.log(res.status(),r.reply || r.detail);
      assert.equal(r.preview,true);
      assert.equal(r.rounds,0);
      for(const i of [0,2])assert.deepEqual(stops(prior)[i],stops(r.itinerary)[i]);
      assert.ok(!stops(r.itinerary)[1].includes('tokyo-national-museum'));
      await button(action);
      await p.getByText(action.startsWith('Keep')?'Kept the current plan.':'Used.',{exact:true}).waitFor();
      console.log(action,await p.evaluate(()=>document.documentElement.scrollWidth));
      if(action.startsWith('Use')){
        await p.getByText('Dates & rainy days',{exact:true}).click();
        assert.equal(await p.locator('input[name=start]').inputValue(),'2026-12-14');
        assert.ok(await p.locator('input[name=rain][value="2"]').isChecked());
        await p.getByText('Dates & rainy days',{exact:true}).click();
        const next=p.waitForResponse(r=>r.url().endsWith('/api/itinerary'));
        await button('Undo this change');
        const restored=await (await next).json();
        await p.getByText('Change undone.',{exact:true}).waitFor();
        assert.deepEqual(stops(restored),stops(prior));
        await p.getByText('Dates & rainy days',{exact:true}).click();
        assert.equal(await p.locator('input[name=start]').inputValue(),'');
        assert.ok(!await p.locator('input[name=rain][value="2"]').isChecked());
        assert.equal(await p.getByText('Undo this change',{exact:true}).count(),0);
        console.log('Undo restored all days and dates.');
      }
    }
  }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1})

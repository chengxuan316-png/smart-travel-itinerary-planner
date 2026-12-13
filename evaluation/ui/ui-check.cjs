const { chromium } = require('playwright-core');
(async () => {
  const browser = await chromium.launch({channel:'chrome', headless:true, args:['--enable-unsafe-swiftshader']});
  try {
    const page = await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    await page.goto('http://127.0.0.1:4173/');
    await page.getByText('Tokyo',{exact:true}).first().click();
    await page.getByRole('button',{name:'Plan trip',exact:true}).first().click();
    await page.locator('.assistant-open').click({timeout:60000});
    await page.getByLabel('Message to the trip assistant').fill('东京国立博物馆常设展成人门票价格？请查资料，别修改路线。');
    await page.getByRole('button',{name:'Send',exact:true}).click();
    const link = page.locator('.assistant-msg a[href^="https://www.tnm.jp/"]').first();
    await link.waitFor({timeout:90000});
    console.log(await link.innerText(),await page.evaluate(()=>document.documentElement.scrollWidth));
    await page.locator('.assistant').screenshot({path:'out/sources.png'});
  } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1});

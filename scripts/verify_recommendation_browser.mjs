import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const [port, url, output, mode] = process.argv.slice(2);
let target;
for (let i=0;i<60&&!target;i++) {
  try { target=(await (await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(x=>x.type==='page'); }
  catch { await pause(150); }
}
const ws=new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve,reject)=>{ ws.onopen=resolve; ws.onerror=reject; });
try {
  const pending=new Map();
  let next=0;
  ws.onmessage=e=>{ const msg=JSON.parse(e.data); pending.get(msg.id)?.(msg); pending.delete(msg.id); };
  const send=(method,params={})=>new Promise(resolve=>{ const id=++next; pending.set(id,resolve); ws.send(JSON.stringify({id,method,params})); });
  const val=async expression=>{
    const msg=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if (msg.error || msg.result.exceptionDetails) throw Error(expression.slice(0,100));
    return msg.result.result.value;
  };
  const wait=async expression=>{
    for(let i=0;i<80;i++) {
      try { if(await val(expression)) return; } catch {}
      await pause(125);
    }
    throw Error('Timed out: '+expression);
  };
  await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await send('Page.navigate',{url});
  await wait("document.querySelector('#recommend') && document.readyState==='complete'");
  assert.equal(await val("document.documentElement.scrollWidth <= 390"),true);
  await val("document.querySelector('#locale').value='en';document.querySelector('#locale').dispatchEvent(new Event('change',{bubbles:true}))");
  await wait("document.querySelector('#cook-view h1').textContent.includes('What can I cook')");
  await val("document.querySelector('#food').value='tomaat';document.querySelector('#food').dispatchEvent(new Event('input',{bubbles:true}))");
  await wait("[...document.querySelectorAll('#suggestions button')].some(b=>b.textContent.trim().toLowerCase()==='tomato')");
  await val("[...document.querySelectorAll('#suggestions button')].find(b=>b.textContent.trim().toLowerCase()==='tomato').click()");
  await val("document.querySelector('#recommend').click()");
  await wait("document.querySelector('#now button, #near button')");
  const cards=await val("[...document.querySelectorAll('#now button, #near button')].slice(0,10).map(e=>e.textContent)");
  await val("document.querySelector('#now button, #near button').click()");
  await wait("document.querySelector('dialog[open] #detail').textContent.length > 30");
  const groups=await val(`(async () => {
    const results=[];
    for(const foods of [['potato','beef'],['tomato','pork'],['cabbage','pork'],['egg','rice'],['chicken','carrot'],['tofu','tomato']]){
      const r=await fetch('/cook/api/v1/recommendations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({user_ingredients:foods,user_equipment:['pot','wok'],locale:'en'})});
      const data=await r.json();
      results.push({foods,status:r.status,groups:r.ok ? Object.fromEntries(Object.entries(data).map(([k,v])=>[k,v.slice(0,10).map(i=>[i.recipe_id,i.name])])) : data});
    }
    return results;
  })()`);
  assert.ok(groups.every(r=>r.status===200),JSON.stringify(groups));
  if (mode === 'candidate') {
    assert.equal(groups[0].groups.add_few_ingredients[0][0], 10);
    await val("document.querySelector('dialog[open] form button').click()");
    await val("document.querySelector('#theme').click()");
    assert.ok(await val("document.querySelector('#theme').getAttribute('aria-pressed') === 'true'"));
    await send('Emulation.setDeviceMetricsOverride',{width:1280,height:900,deviceScaleFactor:1,mobile:false});
    assert.ok(await val("document.documentElement.scrollWidth <= 1280"));
    await wait("[...document.querySelector('#filter-cuisine').options].some(o=>o.value==='chinese')");
    await val("document.querySelector('#filter-cuisine').value='chinese';document.querySelector('#dietary-food').value='carrot';document.querySelector('#dietary-food').dispatchEvent(new Event('input',{bubbles:true}))");
    await wait("[...document.querySelectorAll('#dietary-options button')].some(b=>b.textContent.trim().toLowerCase()==='carrot')");
    await val("[...document.querySelectorAll('#dietary-options button')].find(b=>b.textContent.trim().toLowerCase()==='carrot').click()");
    assert.ok(await val("document.querySelector('#dietary-chips').textContent.toLowerCase().includes('carrot')"));
    await val("document.querySelector('#filter-minutes').value=20; document.querySelector('#apply-filters').click()");
    await wait("!document.querySelector('#recommend').disabled");
    const filters = await val(`(async () => {
      const result=await fetch('/cook/api/v1/recommendations',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({user_ingredients:['tomato','egg'],max_minutes:20,filter_difficulty:'EASY',filter_cuisines:['chinese']})});
      const data=await result.json();
      return {accepted:result.ok,cards:Object.values(data).flat().map(x=>[x.total_minutes,x.difficulty,x.allergen_status])};
    })()`);
    assert.ok(filters.accepted && filters.cards.length > 0);
    assert.ok(filters.cards.every(([minutes,difficulty])=>minutes>0 && minutes<=20 && difficulty==='EASY'));
    const dietary = await val(`(async () => {
      const r=await fetch('/cook/api/v1/recommendations',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({user_ingredients:['tomato','egg'],user_equipment:['pot','wok'],dietary_exclusions:['carrot']})});
      return {accepted:r.ok,cards:Object.values(await r.json()).flat().map(x=>[x.recipe_id,x.allergen_status])};
    })()`);
    assert.ok(dietary.accepted && dietary.cards.length > 0);
    assert.ok(dietary.cards.every(([id,status])=>id!==1 && status==='unverified'));
    await val("document.querySelector('#locale').value='zh-CN';document.querySelector('#locale').dispatchEvent(new Event('change',{bubbles:true}))");
    await wait("document.documentElement.lang === 'zh-CN'");
    await wait("[...document.querySelectorAll('#chips button')].some(b=>b.textContent.includes('番茄'))");
    await wait("document.querySelector('#dietary-chips').textContent.includes('胡萝卜')");
    await val("document.querySelector('#dietary-chips button').click(); document.querySelector('#chips button').click()");
    assert.equal(await val("document.querySelectorAll('#chips button').length"),0);
  }
  await fs.writeFile(output,JSON.stringify({url:await val('location.href'),viewport:390,dutchSearch:'tomaat',cards,groups,
    candidateFiltersAndDesktop:mode==='candidate'},null,2)+'\n');
} finally { ws.close(); }

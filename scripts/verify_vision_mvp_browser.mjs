import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const [port, url, output, photo, mode] = process.argv.slice(2);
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
  await send('Emulation.setDeviceMetricsOverride', {width:390,height:844,deviceScaleFactor:1,mobile:true});
  await send('Page.navigate', {url});
  await wait("document.querySelector('#photo-inputs')?.hidden === false");
  assert.equal(await val("document.querySelector('#camera').getAttribute('capture')"), 'environment');
  const capabilities = await val("fetch('/cook/api/v1/vision/status?locale=en').then(r=>r.json())");
  assert.equal(capabilities.model_version, 'siglip2-presence-12-v1');
  assert.equal(capabilities.supported_ingredients.length, 12);
  await val("document.querySelector('#locale').value='en';document.querySelector('#locale').dispatchEvent(new Event('change',{bubbles:true}))");
  await wait("document.querySelector('#vision-state').textContent.includes('Photo recognition Beta')");
  const {result:{root}} = await send('DOM.getDocument');
  const {result:{nodeId}} = await send('DOM.querySelector', {nodeId:root.nodeId,selector:'#photo-files'});
  const sendPhoto = async () => {
    const response = await send('DOM.setFileInputFiles', {nodeId,files:[photo]});
    assert.ok(!response.error, JSON.stringify(response));
    await wait("!document.querySelector('#photo-queue').hidden");
    await val("document.querySelector('#photo-start').click()");
    await wait("document.querySelector('#photo-candidates').textContent.toLowerCase().includes('tomato')");
  };
  await sendPhoto();
  assert.ok(await val("!document.querySelector('#chips').textContent.toLowerCase().includes('tomato')"));
  const feedback = await val(`(async () => {
    const submit = (body, csrf) => fetch('/cook/api/v1/vision/feedback', {
      method:'POST', headers:{'Content-Type':'application/json',...(csrf?{'X-CookWhat-CSRF':'1'}:{})},
      body:JSON.stringify(body)
    }).then(r=>r.status);
    const valid = {consent:true,action:'confirm',ingredient_id:'tomato'};
    return [await submit(valid,false), await submit({...valid,consent:false},true)];
  })()`);
  assert.deepEqual(feedback,[403,400]);
  if (mode !== 'public') await val("document.querySelector('#photo-feedback-consent').click()");
  await val("[...document.querySelectorAll('#photo-candidates button')].find(x=>x.textContent==='Confirm').click()");
  await wait("document.querySelector('#chips').textContent.toLowerCase().includes('tomato')");
  await val("document.querySelector('#food').value='egg';document.querySelector('#food').dispatchEvent(new Event('input',{bubbles:true}))");
  await wait("[...document.querySelectorAll('#suggestions button')].some(b=>b.textContent.trim().toLowerCase()==='egg')");
  await val("[...document.querySelectorAll('#suggestions button')].find(b=>b.textContent.trim().toLowerCase()==='egg').click()");
  await val("document.querySelector('#recommend').click()");
  await wait("document.querySelector('#now button, #near button, #related button')");
  const recipe = await val("document.querySelector('#now button, #near button, #related button').textContent");
  await val("document.querySelector('#now button, #near button, #related button').click()");
  await wait("document.querySelector('dialog[open] #detail').textContent.length > 30");
  const width = await val("document.documentElement.scrollWidth");
  assert.ok(width <= 390, String(width));
  await fs.writeFile(output,JSON.stringify({url, viewport:width, supported:capabilities.supported_ingredients,
    feedbackRejectedWithoutConsentOrCsrf:feedback, recipe, candidateConfirmation:true},null,2));
} finally { ws.close(); }

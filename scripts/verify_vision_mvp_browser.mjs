import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const [port, url, output, photo, mode] = process.argv.slice(2);
const complex = photo.endsWith('.json') ? JSON.parse(await fs.readFile(photo, 'utf8')) : null;
for (const original of complex?.originals || []) {
  const contents = await fs.readFile(path.resolve(path.dirname(photo), original.path));
  assert.equal(createHash('sha256').update(contents).digest('hex'), original.sha256, original.path);
}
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
    for(let i=0;i<(complex ? 840 : 80);i++) {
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
  assert.equal(capabilities.model_version, complex?.modelVersion ??
    (complex ? 'siglip2-presence-12-v2' : 'siglip2-presence-12-v1'));
  if (complex?.expectedSupported) {
    assert.deepEqual(capabilities.supported_ingredients.map(item => item.id).sort(), [...complex.expectedSupported].sort());
  } else {
    assert.equal(capabilities.supported_ingredients.length, 12);
  }
  if (complex?.expectedExperimental) {
    assert.deepEqual(capabilities.experimental_ingredients.map(item => item.id).sort(), [...complex.expectedExperimental].sort());
    assert.equal(await val("document.querySelector('#photo-experimental-opt-in').checked"), complex.experimentalDefault ?? false);
    if (complex.experimentalDefault) {
      await val("document.querySelector('#photo-experimental-opt-in').click()");
      assert.equal(await val("document.querySelector('#photo-experimental-opt-in').checked"), false);
    }
  }
  await val("document.querySelector('#locale').value='en';document.querySelector('#locale').dispatchEvent(new Event('change',{bubbles:true}))");
  await wait("document.querySelector('#vision-state').textContent.includes('Photo recognition Beta')");
  if (complex?.originals) {
    assert.ok((await val("document.querySelector('#vision-state').textContent")).includes(complex.productVersion || '1.3.2'));
  }
  const {result:{root}} = await send('DOM.getDocument');
  const {result:{nodeId}} = await send('DOM.querySelector', {nodeId:root.nodeId,selector:'#photo-files'});
  const sendPhotos = async files => {
    const response = await send('DOM.setFileInputFiles', {nodeId,files});
    assert.ok(!response.error, JSON.stringify(response));
    await wait("!document.querySelector('#photo-queue').hidden");
    await val("document.querySelector('#photo-start').click()");
  };
  const outcomes = [];
  const checkJob = async (fixtures, candidates, exact = false, experimental = false) => {
    console.log(JSON.stringify({step:'photos',fixtures,experimental}));
    await val('window.cookwhatAcceptanceJob = null');
    await sendPhotos(fixtures.map(name => path.resolve(path.dirname(photo), name)));
    await wait("window.cookwhatAcceptanceJob?.status === 'complete' && document.querySelector('#photo-queue').hidden");
    const job = await val('window.cookwhatAcceptanceJob');
    assert.equal(job.photos.length, fixtures.length);
    for (const [index, result] of job.photos.entries()) {
      assert.equal(result.error, undefined, JSON.stringify(result));
      assert.ok(Number.isFinite(result.timing_ms.inference), JSON.stringify(result));
      assert.equal(result.outcome, candidates[index].length ? 'candidates' : 'no_confident_candidates');
      const actual = result.candidates.map(item => item.id);
      const extras = result.candidates.filter(item => item.tier === 'experimental');
      if (experimental) {
        assert.ok(extras.length <= 4);
        for (const id of candidates[index]) assert.ok(extras.some(item => item.id === id));
      } else {
        assert.equal(extras.length, 0);
      }
      for (const id of candidates[index]) assert.ok(actual.includes(id), JSON.stringify({actual, expected:id}));
      if (exact || !candidates[index].length) assert.equal(actual.length, candidates[index].length);
    }
    outcomes.push({fixtures, photos:job.photos});
  };
  const sendPhoto = async () => {
    await sendPhotos([photo]);
    await wait("document.querySelector('#photo-candidates').textContent.toLowerCase().includes('tomato')");
  };
  if (complex) {
    await val(`(() => {
      const fetchOriginal = window.fetch;
      window.fetch = async (...args) => {
        const response = await fetchOriginal(...args);
        if (typeof args[0] === 'string' && /\\/vision\\/jobs\\/[a-f0-9]+(?:\\?|$)/.test(args[0]) && response.ok) {
          window.cookwhatAcceptanceJob = await response.clone().json();
        }
        return response;
      };
    })()`);
    await checkJob([complex.negative], [[]]);
    if (complex.originals) {
      const inputs = complex.originals;
      await checkJob(inputs.map(item => item.path), inputs.map(item => item.expected), !complex.preserveBaseline);
      if (complex.preserveBaseline) {
        const photos = outcomes.at(-1).photos;
        for (const [index, result] of photos.entries()) {
          const previous = result.candidates.map(item => item.id).filter(id => complex.preserveBaseline.includes(id));
          assert.deepEqual(previous.sort(), [...inputs[index].expected].sort());
        }
      }
      assert.equal(await val("document.querySelector('#chips').children.length"), 0);
    }
    await checkJob([complex.webp], [['tomato']]);
  } else {
    await sendPhoto();
  }
  assert.ok(await val("!document.querySelector('#chips').textContent.toLowerCase().includes('tomato')"));
  await val("[...document.querySelectorAll('.photo-candidate')].find(x=>x.firstElementChild.textContent.toLowerCase()==='tomato').querySelectorAll('button')[1].click()");
  await wait("document.querySelector('#food').value.toLowerCase()==='tomato'");
  assert.ok(await val("!document.querySelector('#chips').textContent.toLowerCase().includes('tomato')"));
  await wait("!document.querySelector('#photo-start').disabled");
  if (complex) {
    await checkJob([complex.jpg, complex.webp, complex.multi, complex.crisper],
      [['tomato'], ['tomato'], ['tomato','bell_pepper'], ['carrot']]);
    assert.equal(await val("[...document.querySelectorAll('.photo-candidate')].filter(x=>x.firstElementChild.textContent.toLowerCase()==='tomato').length"), 1);
    assert.ok(await val("document.querySelector('#chips').children.length === 0"));
    await val("[...document.querySelectorAll('.photo-candidate')].find(x=>x.firstElementChild.textContent.toLowerCase()==='carrot').querySelectorAll('button')[2].click()");
    assert.ok(await val("![...document.querySelectorAll('.photo-candidate')].some(x=>x.firstElementChild.textContent.toLowerCase()==='carrot')"));
    if (complex.cycleNovel?.length) {
      await checkJob(complex.cycleNovel.map(item => item.path), complex.cycleNovel.map(item => item.expected));
    }
    if (complex.experimentalFixture) {
      await wait("document.querySelector('#photo-experimental')?.hidden === false");
      await val("document.querySelector('#photo-experimental-opt-in').click()");
      await checkJob([complex.experimentalFixture.path], [[complex.experimentalFixture.expected]], false, true);
      assert.ok(await val("document.querySelector('#photo-candidates').textContent.includes('Experimental')"));
      assert.equal(await val("document.querySelector('#chips').children.length"), 0);
      await checkJob([complex.negative], [[]], true, true);
      await val("document.querySelector('#photo-experimental-opt-in').click()");
    }
    if (complex.novel) {
      await checkJob(complex.novel.map(item => item.path), complex.novel.map(item => item.expected));
      const novelName = JSON.stringify(complex.confirmNovel || 'cauliflower');
      const novelRow = `[...document.querySelectorAll('.photo-candidate')].filter(x=>x.firstElementChild.textContent.toLowerCase()===${novelName})`;
      assert.equal(await val(`${novelRow}.length`), 1);
      assert.ok(await val("document.querySelector('#chips').children.length === 0"));
      await val(`${novelRow}[0].querySelector('button').click()`);
      await wait(`document.querySelector('#chips').textContent.toLowerCase().includes(${novelName})`);
      await val(`[...document.querySelectorAll('#chips button')].find(x=>x.textContent.toLowerCase().includes(${novelName})).click()`);
    }
  } else {
    await sendPhoto();
  }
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
  await val("[...document.querySelectorAll('.photo-candidate')].find(x=>x.firstElementChild.textContent.toLowerCase()==='tomato').querySelector('button').click()");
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
  await fs.writeFile(output,JSON.stringify({url, viewport:width, supported:capabilities.supported_ingredients, experimental:capabilities.experimental_ingredients || [],
    feedbackRejectedWithoutConsentOrCsrf:feedback, recipe, candidateConfirmation:true, candidateCorrection:true,
    ...(complex ? {outcomes, duplicateCandidateMerged:true} : {})},null,2));
} finally { ws.close(); }

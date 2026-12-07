const el = id => document.getElementById(id);
const base = document.querySelector('meta[name="cookwhat-base"]').content;
let savedKitchen = null;
const excluded = new Set();
const sharedTheme = window.matchMedia('(prefers-color-scheme: dark)');
function applyTheme() {
  const value = savedKitchen?.theme || localStorage.getItem('theme');
  const dark = value === 'dark' || (value !== 'light' && sharedTheme.matches);
  document.documentElement.classList.toggle('dark', dark);
  el('theme').setAttribute('aria-pressed', String(dark));
}
el('theme').onclick = () => {
  const value = document.documentElement.classList.contains('dark') ? 'light' : 'dark';
  if (savedKitchen) return changeAppearance({theme: value});
  localStorage.setItem('theme', value);
  applyTheme();
};
sharedTheme.addEventListener('change', applyTheme);
window.addEventListener('storage', applyTheme);
applyTheme();
el('locale').value = localStorage.getItem('locale') === 'en' ? 'en' : 'zh-CN';
const locale = () => el('locale').value;
const tr = (zh, en) => locale() === 'en' ? en : zh;
const selected = new Map();
const checked = id => [...el(id).querySelectorAll('input:checked')].map(input => input.value);
const button = (label, action) => {
  const node = document.createElement('button');
  node.type = 'button';
  node.textContent = label;
  node.onclick = action;
  return node;
};
const paragraph = (label, container, tag = 'p') => {
  const node = document.createElement(tag);
  node.textContent = label;
  container.append(node);
};
async function api(path, options) {
  const response = await fetch(base + '/api/v1/' + path + (path.includes('?') ? '&' : '?') +
    'locale=' + encodeURIComponent(locale()), options);
  if (!response.ok) throw new Error((await response.json()).error?.code || response.status);
  return response.json();
}
function failure() { el('status').textContent = tr('请求失败，请重试。', 'Request failed. Please try again.'); }
function chips() {
  el('chips').replaceChildren();
  selected.forEach((name, id) => {
    const chip = button(name + ' ×', () => { selected.delete(id); chips(); });
    chip.className = 'chip';
    chip.setAttribute('aria-label', tr('移除 ', 'Remove ') + name);
    el('chips').append(chip);
  });
}
function add(item) {
  selected.set(item.id, item.name);
  el('food').value = '';
  el('suggestions').replaceChildren();
  chips();
  el('food').focus();
}
async function search(confirm = false) {
  const query = el('food').value.trim();
  if (!query) { el('suggestions').replaceChildren(); return; }
  try {
    const results = await api('ingredients/search?q=' + encodeURIComponent(query));
    if (el('food').value.trim() !== query) return;
    if (confirm && results.status === 'exact') { add(results.items[0]); return; }
    el('suggestions').replaceChildren();
    if (!results.items.length) paragraph(tr('未找到食材', 'No ingredients found'), el('suggestions'));
    for (const item of results.items) {
      el('suggestions').append(button(item.name, () => add(item)));
    }
  } catch { failure(); }
}
function checks(id, items, defaults = []) {
  el(id).replaceChildren();
  for (const item of items) {
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = item.id;
    input.checked = defaults.includes(item.id);
    label.append(input, item.name);
    el(id).append(label);
  }
}
function equipmentChecks(id, options, defaults) {
  const panel = el(id);
  panel.replaceChildren();
  const previous = new Set(defaults);
  const groups = new Map();
  for (const option of options) {
    if (option.legacy_only && !previous.has(option.id)) continue;
    if (!groups.has(option.category)) groups.set(option.category, []);
    groups.get(option.category).push(option);
  }
  for (const [category, items] of groups) {
    const group = document.createElement('details');
    group.className = 'equipment-group';
    group.open = panel.childElementCount === 0;
    const summary = document.createElement('summary');
    const filter = document.createElement('input');
    filter.type = 'search';
    filter.placeholder = tr('搜索本组厨具', 'Search this group');
    filter.setAttribute('aria-label', filter.placeholder + ' · ' + category);
    const empty = document.createElement('p');
    empty.textContent = tr('未找到厨具。', 'No matching tools.');
    empty.hidden = true;
    const list = document.createElement('div');
    list.className = 'equipment-options';
    const rows = new Map();
    function checkbox(item, container) {
      const label = document.createElement('label');
      const control = document.createElement('input');
      control.type = 'checkbox';
      control.value = item.id;
      control.checked = previous.has(item.id);
      if (item.parent) {
        const parent = items.find(candidate => candidate.id === item.parent);
        if (parent) control.setAttribute('aria-label', parent.name + ' · ' + item.name);
      }
      label.append(control, item.name);
      container.append(label);
    }
    for (const item of items.filter(option => !option.parent)) {
      const row = document.createElement('div');
      row.className = 'equipment-option';
      rows.set(item, row);
      checkbox(item, row);
      const features = items.filter(option => option.parent === item.id);
      if (features.length) {
        const details = document.createElement('details');
        const title = document.createElement('summary');
        title.textContent = tr('规格与数量', 'Specifications and quantities');
        details.append(title);
        details.open = features.some(feature => previous.has(feature.id));
        for (const feature of features) checkbox(feature, details);
        row.append(details);
      }
      list.append(row);
    }
    function count() {
      const selected = new Set([...list.querySelectorAll('input:checked')].map(control =>
        items.find(item => item.id === control.value)?.parent || control.value));
      summary.textContent = category + ' · ' + tr('已选 ', 'Selected ') + selected.size;
    }
    filter.addEventListener('input', () => {
      const term = filter.value.trim().toLocaleLowerCase();
      for (const [item, row] of rows) {
        row.hidden = ![item, ...items.filter(option => option.parent === item.id)]
          .some(option => option.name.toLocaleLowerCase().includes(term));
        if (term && !row.hidden && row.querySelector('details')) row.querySelector('details').open = true;
      }
      empty.hidden = [...rows.values()].some(row => !row.hidden);
    });
    list.addEventListener('change', count);
    group.append(summary, filter, empty, list);
    count();
    panel.append(group);
  }
}
async function settings(initial) {
  const defaults = initial ? ['wok','saucepan','frying_pan'] : checked('equipment');
  const staples = checked('staples'), custom = checked('seasonings');
  const stapleIds = ['rice','flour','egg','pasta'];
  const cuisineFilter = el('filter-cuisine');
  const currentCuisine = cuisineFilter.value;
  const [tools, profiles, cuisines, foods] = await Promise.all([api('equipment'), api('seasoning-profiles'), api('cuisines'),
    Promise.all(stapleIds.map(id => api('ingredients/search?ingredient_id=' + encodeURIComponent(id))))]);
  cuisineFilter.replaceChildren(cuisineFilter.options[0], ...cuisines.map(c => new Option(c.name, c.id)));
  cuisineFilter.value = currentCuisine;
  equipmentChecks('equipment', tools, defaults);
  checks('staples', foods.flatMap(r => r.items), staples);
  const items = new Map(profiles.flatMap(p => p.ingredients).map(i => [i.id, i]));
  checks('seasonings', [...items.values()], custom);
  el('seasonings').hidden = el('profile').value !== 'CUSTOM';
}
const dietary = new Map();
function renderDietary() {
  const panel = el('dietary-chips');
  panel.replaceChildren();
  for (const [id, name] of dietary) {
    panel.append(button(tr('取消排除 ', 'Stop excluding ') + name, () => {
      dietary.delete(id);
      renderDietary();
    }));
  }
}
let dietaryTimer;
el('dietary-food').oninput = () => {
  clearTimeout(dietaryTimer);
  const input = el('dietary-food');
  const panel = el('dietary-options');
  const term = input.value.trim();
  panel.replaceChildren();
  if (!term) return;
  dietaryTimer = setTimeout(async () => {
    try {
      const result = await api('ingredients/search?q=' + encodeURIComponent(term));
      if (input.value.trim() !== term) return;
      if (!result.items.length) paragraph(tr('未找到食材', 'No ingredients found'), panel);
      for (const food of result.items) panel.append(button(food.name, () => {
        dietary.set(food.id, food.name);
        input.value = '';
        panel.replaceChildren();
        renderDietary();
      }));
    } catch { failure(); }
  }, 120);
};
function metadata(r) {
  const difficulty = {EASY:tr('简单','Easy'),NORMAL:tr('普通','Normal'),ADVANCED:tr('进阶','Advanced')};
  const time = r.estimated_minutes
    ? tr('预计 ','Estimated ') + r.estimated_minutes.join('–') + tr(' 分钟',' min')
    : r.total_minutes == null ? tr('耗时未知','Time unknown') : r.total_minutes + tr(' 分钟',' min');
  return [time,
    difficulty[r.difficulty], r.cuisine].filter(Boolean).join(' · ');
}
const names = items => items.map(i => i.name).join(tr('、', ', '));
function cards(id, entries) {
  const parent = el(id);
  parent.replaceChildren();
  if (!entries.length) paragraph(tr('这组暂时没有合适的菜谱。','No recipes in this group yet.'), parent);
  for (const entry of entries) {
    const card = document.createElement('article');
    card.className = 'card';
    card.append(button(entry.name, () => detail(entry.recipe_id)));
    paragraph(metadata(entry), card);
    if (entry.allergen_status === "unverified") paragraph(tr("过敏原未核实", "Allergen status unverified"), card);
    if (entry.used_selected?.length) paragraph(tr("用到你选的食材", "Uses your selected ingredients")
      + " · " + names(entry.used_selected), card);
    if (entry.supporting_selected?.length) paragraph(tr('也会用到你选的辅料或调料', 'Also uses your selected supporting ingredients')
      + ' · ' + names(entry.supporting_selected), card);
    if (entry.confirm_ingredients?.length) paragraph(tr('请确认食材规格', 'Confirm ingredient type')
      + ' · ' + names(entry.confirm_ingredients), card);
    for (const role of ['CORE','REQUIRED','SEASONING']) {
      const missing = entry.missing.filter(i => i.role === role);
      const label = {CORE:tr('缺主料','Missing main ingredients'), REQUIRED:tr('缺食材','Missing ingredients'),
        SEASONING:tr('缺调料','Missing seasonings')}[role];
      if (missing.length) paragraph(label + ' · ' + names(missing), card);
    }
    for (const g of entry.equipment_groups.filter(g => !g.satisfied)) {
      paragraph(tr('缺厨具','Missing equipment') + ' · ' + g.options.map(i => i.name).join(tr(' 或 ',' or ')), card);
    }
    for (const swap of entry.substitutions) paragraph(
      swap.available.name + tr(' 可替代 ', ' can replace ') + swap.required.name + ' · ' + ({EQUIVALENT:tr('等同','Equivalent'),GOOD:tr('推荐','Good'),ACCEPTABLE:tr('可接受','Acceptable'),CHANGES_RECIPE:tr('会改变菜谱','Changes recipe')}[swap.quality] || swap.quality), card);
    parent.append(card);
  }
}
let recommendationGeneration = 0;
async function recommend() {
  if (!el('filter-minutes').reportValidity()) return;
  const request = ++recommendationGeneration;
  el('recommend').disabled = true;
  el('status').textContent = tr('正在查找菜谱…','Finding recipes…');
  try {
    const result = await api('recommendations', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({locale:locale(),user_ingredients:[...selected.keys()],
        use_saved_kitchen:Boolean(savedKitchen), staple_ingredients:savedKitchen ? [] : checked('staples'),
        excluded_ingredients:[...excluded], dietary_exclusions:[...dietary.keys()],
        filter_cuisines:el('filter-cuisine').value ? [el('filter-cuisine').value] : [],
        max_minutes:el('filter-minutes').valueAsNumber || null, filter_difficulty:el('filter-difficulty').value || null,
        seasoning_availability:el('profile').value,custom_seasonings:checked('seasonings'),
        user_equipment:checked('equipment'),seasoning_preference:el('fewer').checked ? 'PREFER_FEWER' : 'NEUTRAL'})});
    if (request !== recommendationGeneration) return;
    el('near-group').hidden = el('filter-ready').checked;
    cards('now', result.can_cook_now);
    cards('near', result.add_few_ingredients);
    el('related-group').hidden = el('filter-ready').checked || !result.related?.length;
    cards('related', result.related || []);
    el('status').textContent = '';
  } catch (error) {
    if (request === recommendationGeneration) {
      if (error.message === 'sign_in_required') accountError(error);
      else failure();
    }
  }
  finally { if (request === recommendationGeneration) el('recommend').disabled = false; }
}
async function detail(id) {
  const node = el('detail');
  node.replaceChildren();
  paragraph(tr('正在载入…','Loading…'), node);
  if (!el('recipe').open) el('recipe').showModal();
  try {
    const r = await api('recipes/' + id);
    node.replaceChildren();
    paragraph(r.name, node, 'h2');
    if (r.variant && r.variant !== r.name) paragraph(r.variant, node);
    const originalServings = r.servings > 0 ? r.servings : null;
    const scaling = originalServings && r.requested_servings && r.requested_servings !== originalServings;
    paragraph(metadata(r) + ' · ' + (originalServings
      ? originalServings + tr(' 原始人份',' original servings') : tr('原始人份未知','Original servings unknown')), node);
    if (r.requested_servings) {
      paragraph(tr('我的默认人数 ', 'My default servings ') + r.requested_servings, node);
      if (scaling) paragraph(tr('数值数量已换算，文字用量仍为原文。', 'Numeric amounts are scaled. Text amounts remain as written.'), node);
    }
    if (savedKitchen) node.append(favoriteButton(id));
    paragraph(tr('食材','Ingredients'), node, 'h3');
    const ul = document.createElement('ul');
    for (const item of r.ingredients) {
      const quantity = scaling && item.quantity != null
        ? new Intl.NumberFormat(locale(), {maximumFractionDigits: 2}).format(item.quantity * r.requested_servings / originalServings)
        : item.quantity;
      const amount = scaling && quantity != null ? [quantity, unitName(item.unit)].filter(v => v != null).join(' ')
        : item.quantity_text || (quantity == null ? '' : [quantity, unitName(item.unit)].filter(v => v != null).join(' '));
      paragraph([item.name, amount, item.notes].filter(Boolean).join(' · '), ul, 'li');
    }
    node.append(ul);
    if (r.equipment.length) {
      paragraph(tr('厨具','Equipment'), node, 'h3');
      const tools = document.createElement('ul');
      const relations = {REQUIRED:tr('必需','Required'), PREFERRED:tr('建议','Preferred'), ALTERNATIVE:tr('可替换','Alternative')};
      for (const item of r.equipment) paragraph(item.name + (relations[item.relation]
        ? ' · ' + relations[item.relation] : ''), tools, 'li');
      node.append(tools);
    }
    paragraph(tr('步骤','Steps'), node, 'h3');
    const ol = document.createElement('ol');
    r.steps.forEach((step, index) => {
      const row = document.createElement('li');
      row.textContent = step;
      if (r.step_tips?.[index]) paragraph(r.step_tips[index], row);
      ol.append(row);
    });
    node.append(ol);
    paragraph([r.source.attribution || r.source.name,r.source.license].filter(Boolean).join(' · '), node);
    if (r.source.url && /^https:\/\//.test(r.source.url)) {
      const link = document.createElement('a');
      link.href = r.source.url;
      link.textContent = tr('查看菜谱来源','View recipe source');
      node.append(link);
    }
  } catch { node.replaceChildren(); paragraph(tr('详情载入失败。','Could not load recipe.'), node); }
}
function unitName(unit) {
  const labels = {g:tr('克','g'), kg:tr('千克','kg'), ml:tr('毫升','mL'), l:tr('升','L'),
    '个':tr('个','pieces'), '瓣':tr('瓣','cloves'), '根':tr('根','pieces'), '片':tr('片','slices'),
    '碗':tr('碗','bowls'), '棵':tr('棵','plants'), '小段':tr('小段','short pieces'), '勺':tr('勺','spoonfuls'), '杯':tr('杯','cups'), '块':tr('块','pieces'), '段':tr('段','pieces'),
    piece:tr('个','piece'), tsp:tr('茶匙','tsp'), tbsp:tr('汤匙','tbsp'), clove:tr('瓣','clove')};
  return unit ? labels[unit] ?? tr('单位待确认','Unit unverified') : null;
}
function localeUI() {
  document.title = tr('CookWhat · 今天做什么', 'CookWhat · What can I cook?');
  document.documentElement.lang = locale();
  document.querySelectorAll('[data-zh]').forEach(n => { n.textContent = n.dataset[locale() === 'en' ? 'en' : 'zh']; });
  document.querySelectorAll('[data-aria-zh]').forEach(n => n.setAttribute('aria-label', n.dataset[locale() === 'en' ? 'ariaEn' : 'ariaZh']));
  el('food').placeholder = tr('番茄、鸡蛋…','Tomato, egg…');
  el('dietary-food').placeholder = tr('搜索要排除的食材','Search for an ingredient to exclude');
}
let timer;
el('food').oninput = () => { clearTimeout(timer); timer = setTimeout(search, 120); };
el('search').onsubmit = event => { event.preventDefault(); clearTimeout(timer); search(true); };
el('recommend').onclick = recommend;
el('apply-filters').onclick = recommend;
el('profile').onchange = () => { el('seasonings').hidden = el('profile').value !== 'CUSTOM'; };
el('locale').onchange = async () => {
  if (savedKitchen) await changeAppearance({locale: locale()});
  else localStorage.setItem('locale', locale() === 'en' ? 'en' : 'zh');
  localeUI();
  try {
    await settings(false);
    for (const id of new Set([...selected.keys(), ...dietary.keys()])) {
      const result = await api('ingredients/search?ingredient_id=' + encodeURIComponent(id));
      if (result.items.length) {
        if (selected.has(id)) selected.set(id, result.items[0].name);
        if (dietary.has(id)) dietary.set(id, result.items[0].name);
      }
    }
    chips();
    renderDietary();
    if (el('now').childElementCount || el('near').childElementCount) recommend();
    else showInitialStatus();
  } catch { failure(); }
};
function showInitialStatus() {
  el('status').textContent = tr('添加食材后，查找适合你的菜谱。','Add ingredients to start finding recipes.');
}
localeUI();
showInitialStatus();
settings(true).catch(failure);

const photoCandidates = new Map();
let photoBusy = false;
function showPhotoCandidates() {
  const panel = el('photo-candidates');
  panel.replaceChildren();
  if (photoCandidates.size) paragraph(tr('确认识别候选', 'Confirm detected ingredients'), panel, 'h3');
  for (const [id, item] of photoCandidates) {
    const row = document.createElement('div');
    row.className = 'photo-candidate';
    const confidence = item.status === 'CONFIDENT' ? tr('高置信度', 'High confidence') : tr('待确认', 'Review');
    paragraph(item.name + ' · ' + confidence + ' · ' + Math.round(item.confidence * 100) + '%', row);
    function remove() { photoCandidates.delete(id); showPhotoCandidates(); }
    row.append(button(tr('确认', 'Confirm'), () => { add(item); remove(); }),
      button(tr('修改', 'Change'), () => {
        remove();
        el('food').value = item.name;
        el('food').focus();
        el('food').select();
        search();
      }),
      button(tr('删除', 'Remove'), remove));
    panel.append(row);
  }
}
async function loadVisionStatus() {
  let available = false;
  try { available = (await api('vision/status')).available; } catch {}
  el('photo-panel').hidden = !available;
  el('photo-inputs').hidden = !available;
  el('vision-state').textContent = available
    ? tr('本地照片识别 · 实验功能', 'Local photo recognition · Experimental')
    : tr('照片识别暂不可用，可继续手动添加。', 'Photo recognition is unavailable. You can still add ingredients.');
}
async function uploadPhotos(input) {
  if (photoBusy) return;
  const files = [...input.files];
  input.value = '';
  if (!files.length) return;
  photoBusy = el('photo-files').disabled = el('camera').disabled = true;
  let failures = 0;
  try {
    for (const [index, file] of files.entries()) {
      el('photo-status').textContent = tr('正在识别 ', 'Recognizing ') + (index + 1) + '/' + files.length;
      try {
        if (file.size > 8 * 1024 * 1024) throw Error('size');
        const result = await api('vision/recognize', {method:'POST', body:file, signal:AbortSignal.timeout(85000)});
        for (const detection of result.detections) {
          for (const candidate of detection.candidates) {
            if (selected.has(candidate.id)) continue;
            const existing = photoCandidates.get(candidate.id);
            if (!existing || candidate.confidence > existing.confidence) {
              photoCandidates.set(candidate.id, {...candidate, status:detection.status});
            }
          }
        }
        showPhotoCandidates();
      } catch { failures++; }
    }
  } finally {
    photoBusy = el('photo-files').disabled = el('camera').disabled = false;
    el('photo-status').textContent = failures ? failures + tr(' 张识别失败，可重试或手动添加。', ' photos failed. Retry or add ingredients manually.')
      : photoCandidates.size ? '' : tr('没有新的候选食材。', 'No new ingredient candidates.');
  }
}
for (const id of ['photo-files','camera']) el(id).onchange = event => uploadPhotos(event.target);
el('locale').addEventListener('change', () => { loadVisionStatus(); showPhotoCandidates(); });
loadVisionStatus();

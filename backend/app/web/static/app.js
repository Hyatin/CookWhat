const el = id => document.getElementById(id);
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
  const response = await fetch('/api/v1/' + path + (path.includes('?') ? '&' : '?') +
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
      el('suggestions').append(button(item.name + (results.status === 'ambiguous' ? ' · ' + item.id : ''), () => add(item)));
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
async function settings(initial) {
  const defaults = initial ? ['wok','saucepan','frying_pan'] : checked('equipment');
  const staples = checked('staples'), custom = checked('seasonings');
  const [tools, profiles, foods] = await Promise.all([api('equipment'), api('seasoning-profiles'),
    Promise.all(['rice','flour','egg','pasta'].map(id => api('ingredients/search?q=' + id)))]);
  checks('equipment', tools, defaults);
  checks('staples', foods.flatMap(r => r.status === 'exact' ? r.items : []), staples);
  const items = new Map(profiles.flatMap(p => p.ingredients).map(i => [i.id, i]));
  checks('seasonings', [...items.values()], custom);
  el('seasonings').hidden = el('profile').value !== 'CUSTOM';
}
function metadata(r) {
  const difficulty = {EASY:tr('简单','Easy'),NORMAL:tr('普通','Normal'),ADVANCED:tr('进阶','Advanced')};
  return [r.total_minutes == null ? tr('耗时未知','Time unknown') : r.total_minutes + tr(' 分钟',' min'),
    difficulty[r.difficulty]].filter(Boolean).join(' · ');
}
const names = items => items.map(i => i.name).join('、');
function cards(id, entries) {
  const parent = el(id);
  parent.replaceChildren();
  if (!entries.length) paragraph(tr('这组暂时没有合适的菜谱。','No recipes in this group yet.'), parent);
  for (const entry of entries) {
    const card = document.createElement('article');
    card.className = 'card';
    card.append(button(entry.name, () => detail(entry.recipe_id)));
    paragraph(metadata(entry), card);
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
      swap.available.name + tr(' 可替代 ', ' can replace ') + swap.required.name + ' · ' + swap.quality, card);
    parent.append(card);
  }
}
async function recommend() {
  el('recommend').disabled = true;
  el('status').textContent = tr('正在查找菜谱…','Finding recipes…');
  try {
    const result = await api('recommendations', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({locale:locale(),user_ingredients:[...selected.keys()],staple_ingredients:checked('staples'),
        seasoning_availability:el('profile').value,custom_seasonings:checked('seasonings'),
        user_equipment:checked('equipment'),seasoning_preference:el('fewer').checked ? 'PREFER_FEWER' : 'NEUTRAL'})});
    cards('now', result.can_cook_now);
    cards('near', result.add_few_ingredients);
    el('status').textContent = '';
  } catch { failure(); }
  finally { el('recommend').disabled = false; }
}
async function detail(id) {
  const node = el('detail');
  node.replaceChildren();
  paragraph(tr('正在载入…','Loading…'), node);
  el('recipe').showModal();
  try {
    const r = await api('recipes/' + id);
    node.replaceChildren();
    paragraph(r.name, node, 'h2');
    paragraph(metadata(r) + (r.servings ? ' · ' + r.servings + tr(' 人份',' servings') : ''), node);
    paragraph(tr('食材','Ingredients'), node, 'h3');
    const ul = document.createElement('ul');
    for (const item of r.ingredients) paragraph([item.name, item.quantity_text ||
      (item.quantity == null ? '' : [item.quantity,item.unit].filter(Boolean).join(' '))].filter(Boolean).join(' · '), ul, 'li');
    node.append(ul);
    if (r.equipment.length) paragraph(tr('厨具','Equipment') + ' · ' + names(r.equipment), node);
    paragraph(tr('步骤','Steps'), node, 'h3');
    const ol = document.createElement('ol');
    r.steps.forEach(step => paragraph(step, ol, 'li'));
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
function localeUI() {
  document.documentElement.lang = locale();
  document.querySelectorAll('[data-zh]').forEach(n => { n.textContent = n.dataset[locale() === 'en' ? 'en' : 'zh']; });
  el('food').placeholder = tr('番茄、鸡蛋…','Tomato, egg…');
}
let timer;
el('food').oninput = () => { clearTimeout(timer); timer = setTimeout(search, 120); };
el('search').onsubmit = event => { event.preventDefault(); clearTimeout(timer); search(true); };
el('recommend').onclick = recommend;
el('profile').onchange = () => { el('seasonings').hidden = el('profile').value !== 'CUSTOM'; };
el('locale').onchange = async () => {
  localeUI();
  try {
    await settings(false);
    for (const id of selected.keys()) {
      const result = await api('ingredients/search?q=' + encodeURIComponent(id));
      if (result.items.length) selected.set(id, result.items[0].name);
    }
    chips();
    if (el('now').childElementCount || el('near').childElementCount) recommend();
  } catch { failure(); }
};
el('status').textContent = tr('添加食材后，查找适合你的菜谱。','Add ingredients to start finding recipes.');
settings(true).catch(failure);

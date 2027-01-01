const el = id => document.getElementById(id);
const base = document.querySelector('meta[name="cookwhat-base"]').content;
let savedKitchen = null;
const excluded = new Set();
const sharedTheme = window.matchMedia('(prefers-color-scheme: dark)');
function applyTheme() {
  const value = savedKitchen?.theme || localStorage.getItem('theme');
  const dark = value === 'dark' || (value !== 'light' && sharedTheme.matches);
  document.documentElement.classList.toggle('dark', dark);
  document.documentElement.classList.toggle('light', !dark);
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
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const error = new Error(body.error?.code || response.status);
    if (body.retry_after) error.retryAfter = body.retry_after;
    throw error;
  }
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
const guestKitchenKey = 'cookwhat-guest-kitchen-v1';
function guestKitchen() {
  try { return JSON.parse(localStorage.getItem(guestKitchenKey) || 'null'); } catch { return null; }
}
function saveGuestKitchen() {
  if (savedKitchen || !el('equipment').querySelector('input')) return;
  try { localStorage.setItem(guestKitchenKey, JSON.stringify({user_equipment:checked('equipment'),
    staple_ingredients:checked('staples'),custom_seasonings:checked('seasonings'),
    seasoning_availability:el('profile').value,seasoning_preference:el('fewer').checked ? 'PREFER_FEWER' : 'NEUTRAL'})); } catch {}
}
async function settings(initial) {
  const guest = initial ? guestKitchen() : null;
  const defaults = initial ? (guest?.user_equipment || ['wok','saucepan','frying_pan']) : checked('equipment');
  const staples = guest?.staple_ingredients || checked('staples'), custom = guest?.custom_seasonings || checked('seasonings');
  if (guest) { el('profile').value = guest.seasoning_availability; el('fewer').checked = guest.seasoning_preference === 'PREFER_FEWER'; }
  const stapleIds = ['rice','flour','egg','pasta'];
  const [tools, profiles, foods] = await Promise.all([api('equipment'), api('seasoning-profiles'),
    Promise.all(stapleIds.map(id => api('ingredients/search?ingredient_id=' + encodeURIComponent(id))))]);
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
function dishPhoto(image, container, detailView) {
  const photo = document.createElement('img');
  photo.src = detailView ? image.detail : image.thumbnail;
  photo.alt = ''; photo.loading = 'lazy'; photo.decoding = 'async'; photo.className = 'dish-photo';
  photo.onerror = () => { photo.onerror = null; photo.src = base + '/static/illustrations/plate.svg'; };  container.append(photo);
  if (detailView) {
    const credit = String(image.attribution || '').replace(/<[^>]*>/g, '');
    paragraph([credit, image.license].filter(Boolean).join(' · '), container);
    if (/^https?:\/\//.test(image.source_url || '')) {
      const link=document.createElement('a'); link.href=image.source_url; link.rel='noreferrer';
      link.textContent=tr('图片来源','Image source'); container.append(link);
    }
  }
}
function cards(id, entries) {
  const parent = el(id);
  parent.replaceChildren();
  if (!entries.length) paragraph(tr('这组暂时没有合适的菜谱。','No recipes in this group yet.'), parent);
  for (const entry of entries) {
    const card = document.createElement('article');
    card.className = 'card';
    if (entry.image?.thumbnail) dishPhoto(entry.image, card, false);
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
el('filter-ready').addEventListener('change', () => {
  if (el('status').querySelector('button')) recommend(0);
});
async function recommend(offset = 0) {
  if (typeof offset !== "number") offset = 0;
  if (!el('filter-minutes').reportValidity()) return;
  const request = ++recommendationGeneration;
  el('recommend').disabled = true;
  el('status').textContent = tr('正在查找菜谱…','Finding recipes…');
  try {
    saveGuestKitchen();
    const result = await api('recommendations', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({limit:24,offset,locale:locale(),user_ingredients:[...selected.keys()],
        use_saved_kitchen:Boolean(savedKitchen), staple_ingredients:savedKitchen ? [] : checked('staples'),
        excluded_ingredients:[...excluded], dietary_exclusions:[...dietary.keys()],
        sort_by:el('sort-by').value, filter_cuisines:el('filter-cuisine').value ? [el('filter-cuisine').value] : [],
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
    for (const [label, target, enabled] of [[tr('上一页','Previous'),offset-24,offset>0],[tr('下一页','Next'),offset+24,(el('filter-ready').checked ? [result.totals.can_cook_now] : Object.values(result.totals)).some(n => n > offset + 24)]]) {
      const button=document.createElement('button'); button.textContent=label; button.disabled=!enabled; button.onclick=()=>recommend(target); el('status').append(button);
    }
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
    if (r.original_locale && r.original_locale !== locale()) paragraph(tr('部分内容保留原文，翻译待补齐。','Original-language content; translation pending.'), node);
    if (r.image?.detail) dishPhoto(r.image, node, true);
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
    if (r.description) paragraph(r.description, node);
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
    if (r.source.url && /^https?:\/\//.test(r.source.url)) {
      const link = document.createElement('a');
      link.href = r.source.url; link.rel = 'noreferrer';
      link.textContent = tr('查看菜谱来源','View recipe source');
      node.append(link);
    } else if (r.original_locale) paragraph(tr('原始链接未随数据提供。','Original source URL was not supplied.'), node);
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
for (const id of ['filter-cuisine', 'sort-by']) {
  el(id).addEventListener('change', () => { if (recommendationGeneration) recommend(0); });
}
el('profile').onchange = () => { el('seasonings').hidden = el('profile').value !== 'CUSTOM'; };
el('anonymous-kitchen').addEventListener('change', saveGuestKitchen);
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
let visionLimits;
let pendingPhotos = [];
let photoTask;
let uploadRequest;
let photoCancelled = false;
let photoPollStop;
let photoGeneration = 0;
const reviewedCandidates = new Set();
function showPhotoCandidates() {
  const panel = el('photo-candidates');
  panel.replaceChildren();
  if (photoCandidates.size) paragraph(tr('确认识别候选', 'Confirm detected ingredients'), panel, 'h3');
  for (const [id, item] of photoCandidates) {
    const row = document.createElement('div');
    row.className = 'photo-candidate';
    paragraph(item.name, row);
    if (item.tier) {
      const confidence = {high: tr('较有把握', 'Likely'),
        review: tr('可能的食材', 'Possible ingredient'),
        experimental: tr('实验识别 · 待确认', 'Experimental · needs confirmation')};
      paragraph(confidence[item.tier] || confidence.review, row);
    }
    if (item.alternatives?.length) {
      paragraph(tr('同图也可确认 ', 'Also suggested in this photo ') +
        item.alternatives.map(other => other.name).join(tr('、', ', ')), row);
    }
    function remove(action) {
      if (visionLimits?.feedback && el('photo-feedback-consent').checked) {
        fetch(base + '/api/v1/vision/feedback', {
          method: 'POST', headers: {'Content-Type': 'application/json', 'X-CookWhat-CSRF': '1'},
          body: JSON.stringify({consent: true, action, ingredient_id: id}),
        }).catch(() => {});
      }
      reviewedCandidates.add(id);
      photoCandidates.delete(id);
      showPhotoCandidates();
    }
    row.append(button(tr('确认', 'Confirm'), () => { add(item); remove('confirm'); }),
      button(tr('修改', 'Change'), () => {
        remove('change');
        el('food').value = item.name;
        el('food').focus();
        el('food').select();
        search();
      }),
      button(tr('删除', 'Remove'), () => remove('remove')));
    panel.append(row);
  }
}
async function loadVisionStatus() {
  let capabilities;
  try { capabilities = await api('vision/status', {signal: AbortSignal.timeout(2500)}); } catch {}
  if (capabilities?.asynchronous) visionLimits = capabilities;
  const available = Boolean(capabilities?.available);
  el('photo-panel').hidden = !available && !visionLimits;
  el('photo-inputs').hidden = !available;
  el('photo-feedback').hidden = !(available && capabilities.feedback);
  const experimental = available ? capabilities.experimental_ingredients || [] : [];
  const supported = available ? capabilities.supported_ingredients || [] : [];
  const standardCount = supported.length;
  el('photo-experimental').hidden = !experimental.length;
  el('photo-experimental-label').textContent = tr('启用 Beta 识别（' + experimental.length + ' 类）',
    'Enable Beta recognition (' + experimental.length + ' classes)');
  const betaToggle = el('photo-experimental-opt-in');
  let savedBeta;
  try { savedBeta = localStorage.getItem('cookwhat-beta-recognition'); } catch {}
  betaToggle.checked = Boolean(experimental.length &&
    (savedBeta == null ? capabilities.experimental_default : savedBeta === '1'));
  const standardNotice = standardCount
    ? tr(standardCount + ' 类标准识别' + (experimental.length ? '，另有 ' + experimental.length + ' 类 Beta 可选' : ''),
         standardCount + ' standard classes' + (experimental.length ? ' and ' + experimental.length + ' optional Beta classes' : ''))
    : '';
  el('vision-state').textContent = available
    ? capabilities.asynchronous
      ? standardCount
        ? tr('拍照识别 · ' + standardNotice + '。请确认识别结果并补充遗漏的食材。识别结果无法验证过敏原或食品安全。',
             'Photo recognition · ' + standardNotice + '. Review the suggestions and add any missing ingredients. Image recognition cannot verify allergens or food safety.')
        : tr('拍照识别。请确认识别结果并补充遗漏的食材。识别结果无法验证过敏原或食品安全。',
             'Photo recognition. Review the suggestions and add any missing ingredients. Image recognition cannot verify allergens or food safety.')
      : tr('本地照片识别 · 实验功能', 'Local photo recognition · Experimental')
    : tr('照片识别暂不可用，可继续手动添加。', 'Photo recognition is unavailable. You can still add ingredients.');
  el('photo-supported').hidden = !supported.length;
  el('photo-supported-list').textContent = supported.map(item => item.name).join(tr('、', ', '));
}

function renderPhotos() {
  const panel = el('photo-previews');
  panel.replaceChildren();
  for (const [index, item] of pendingPhotos.entries()) {
    const row = document.createElement('li');
    const preview = document.createElement('img');
    preview.src = item.url;
    preview.alt = item.file.name;
    const remove = button(tr('删除照片', 'Remove photo'), () => {
      URL.revokeObjectURL(item.url);
      pendingPhotos.splice(index, 1);
      renderPhotos();
    });
    remove.setAttribute('aria-label', tr('删除照片 ', 'Remove photo ') + (index + 1));
    remove.disabled = photoBusy;
    row.append(preview, remove);
    panel.append(row);
  }
  el('photo-queue').hidden = !pendingPhotos.length;
  el('photo-start').disabled = photoBusy;
  el('photo-files').disabled = el('camera').disabled = photoBusy;
  el('photo-cancel').hidden = !photoBusy;
}

function stagePhotos(input) {
  const files = [...input.files];
  input.value = '';
  let rejected = false;
  let bytes = pendingPhotos.reduce((sum, item) => sum + item.file.size, 0);
  for (const file of files) {
    if (!file.size || file.size > visionLimits.max_photo_bytes ||
        bytes + file.size > visionLimits.max_batch_bytes || pendingPhotos.length >= visionLimits.max_files) {
      rejected = true;
      continue;
    }
    bytes += file.size;
    pendingPhotos.push({file, url: URL.createObjectURL(file)});
  }
  el('photo-status').textContent = rejected
    ? tr('最多 4 张，每张 8 MB，总计 16 MB。', 'Choose up to 4 photos, 8 MB each and 16 MB total.') : '';
  renderPhotos();
}

function createPhotoJob() {
  const files = pendingPhotos.map(item => item.file);
  return new Promise((resolve, reject) => {
    const xhr = uploadRequest = new XMLHttpRequest();
    const progress = el('photo-progress');
    const experimental = !el('photo-experimental').hidden && el('photo-experimental-opt-in').checked;
    xhr.open('POST', base + '/api/v1/vision/jobs' + (experimental ? '?experimental=1' : '?experimental=0'));
    xhr.timeout = 27000;
    xhr.responseType = 'json';
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('X-CookWhat-CSRF', '1');
    xhr.setRequestHeader('X-Photo-Sizes', files.map(file => file.size).join(','));
    progress.hidden = false;
    progress.max = files.reduce((total, file) => total + file.size, 0);
    progress.value = 0;
    el('photo-status').textContent = tr('正在上传照片…', 'Uploading photos…');
    xhr.upload.onprogress = event => {
      progress.value = event.loaded;
      if (event.loaded === progress.max) {
        progress.removeAttribute('value');
        el('photo-status').textContent = tr('服务器正在接收照片…', 'Server is receiving photos…');
      }
    };
    xhr.onload = () => xhr.status === 202 ? resolve(xhr.response) : reject(Error(xhr.response?.error?.code));
    xhr.onerror = xhr.onabort = xhr.ontimeout = () => reject(Error('upload_interrupted'));
    xhr.send(new Blob(files));
  }).finally(() => { uploadRequest = null; });
}

function updatePhotoJob(job) {
  const phases = {
    queued: tr('排队中', 'Queued'),
    preprocessing: tr('正在处理照片', 'Preparing photo'),
    inference: tr('正在识别食材', 'Recognizing ingredients'),
    regional: tr('正在检查照片局部', 'Checking photo regions'),
    organizing: tr('正在整理候选', 'Organizing candidates'),
    complete: tr('识别完成', 'Recognition complete'),
  };
  if (!phases[job.status]) return;
  let message = phases[job.status] + ' · ' + job.completed + '/' + job.total;
  if (job.queue_position) message += tr(' · 队列位置 ', ' · Queue position ') + job.queue_position;
  if (job.estimated_wait_seconds != null) {
    const estimate = Math.max(5, Math.ceil(job.estimated_wait_seconds / 5) * 5);
    message += tr(' · 预计约 ', ' · About ') + estimate + tr(' 秒', ' s');
  }
  if (el('photo-status').textContent !== message) el('photo-status').textContent = message;
  const progress = el('photo-progress');
  progress.removeAttribute('value');
  if (job.completed) {
    progress.max = job.total;
    progress.value = job.completed;
  }
  let changed = false;
  for (const photo of job.photos) {
    for (const item of photo.candidates || []) {
      if (selected.has(item.id) || reviewedCandidates.has(item.id)
          || (item.tier === 'experimental' && !el('photo-experimental-opt-in').checked)) continue;
      const existing = photoCandidates.get(item.id);
      if (!existing || existing.name !== item.name || (existing.tier === 'review' && item.tier === 'high') ||
          (existing.tier === 'experimental' && item.tier !== 'experimental') ||
          (existing.tier === item.tier && item.alternatives?.length && !existing.alternatives?.length)) {
        photoCandidates.set(item.id, item);
        changed = true;
      }
    }
  }
  if (changed) showPhotoCandidates();
}

async function startPhotoJob() {
  if (photoBusy || !pendingPhotos.length) return;
  el('photo-feedback-consent').checked = false;
  const generation = ++photoGeneration;
  photoBusy = true;
  photoCancelled = false;
  photoPollStop = new AbortController();
  reviewedCandidates.clear();
  const previousCandidates = new Set(photoCandidates.keys());
  renderPhotos();
  try {
    let job = await createPhotoJob();
    if (generation !== photoGeneration) return;
    photoTask = job.id;
    while (!['complete', 'cancelled', 'timeout'].includes(job.status) && !photoCancelled) {
      updatePhotoJob(job);
      await new Promise(resolve => setTimeout(resolve, 750));
      if (photoCancelled || generation !== photoGeneration) break;
      job = await api('vision/jobs/' + job.id, {
        signal: AbortSignal.any([photoPollStop.signal, AbortSignal.timeout(4000)]),
      });
    }
    if (!photoCancelled && generation === photoGeneration) {
      updatePhotoJob(job);
      if (job.status === 'timeout') throw Error('vision_timeout');
      if (job.status === 'complete') {
        pendingPhotos = pendingPhotos.filter((item, index) => {
          if (job.photos[index].error) return true;
          URL.revokeObjectURL(item.url);
          return false;
        });
        const errors = {
          photo_resolution: tr('照片超过 2500 万像素。请缩小后重试。', 'Photo exceeds 25 megapixels. Resize it and retry.'),
          invalid_image: tr('无法解码照片。请重新导出为 JPG、PNG 或 WebP。', 'Cannot decode photo. Re-export it as JPG, PNG, or WebP.'),
          vision_failed: tr('识别处理失败。请重试或手动添加。', 'Recognition failed. Retry or add ingredients manually.'),
        };
        const problems = job.photos.flatMap((photo, index) => photo.error
          ? [tr('照片 ', 'Photo ') + (index + 1) + ' · ' + (errors[photo.error] || errors.vision_failed)] : []);
        if (problems.length) el('photo-status').textContent = problems.join(' ');
        else if (job.photos.every(photo => photo.outcome === 'no_confident_candidates')) {
          el('photo-status').textContent = tr('已完成识别，未找到足够可信的支持食材。可近拍或手动添加。',
            'Recognition finished with no reliable candidates. Try a closer photo or add ingredients manually.');
        } else if (![...photoCandidates.keys()].some(id => !previousCandidates.has(id))) {
          el('photo-status').textContent = tr('没有新的候选食材。', 'No new ingredient candidates.');
        }
      }
    }
  } catch (error) {
    if (!photoCancelled && generation === photoGeneration) {
      const messages = {
        vision_timeout: tr('识别超时，可重试或手动添加。', 'Recognition timed out. Retry or add ingredients manually.'),
        vision_owner_busy: tr('上一次识别正在结束，请稍后重试。', 'The previous job is finishing. Retry in a moment.'),
        vision_busy: tr('识别暂时繁忙，请稍后重试。', 'Photo recognition is busy. Retry in a moment.'),
      };
      el('photo-status').textContent = messages[error.message] ||
        tr('照片识别暂无法完成，可重试或手动添加。', 'Recognition could not finish. Retry or add ingredients manually.');
    }
  } finally {
    if (!photoCancelled && generation === photoGeneration) finishPhotoJob();
  }
}

function finishPhotoJob() {
  photoTask = null;
  photoBusy = false;
  el('photo-progress').hidden = true;
  el('photo-cancel').disabled = false;
  renderPhotos();
}

el('photo-start').onclick = startPhotoJob;
el('photo-cancel').onclick = async () => {
  photoCancelled = true;
  photoGeneration++;
  el('photo-cancel').disabled = true;
  const id = photoTask;
  uploadRequest?.abort();
  photoPollStop?.abort();
  try {
    if (id) await api('vision/jobs/' + id + '/cancel', {method: 'POST', headers: {'X-CookWhat-CSRF': '1'}, signal: AbortSignal.timeout(4000)});
    el('photo-status').textContent = tr('已取消识别。', 'Recognition cancelled.');
  } catch {
    el('photo-status').textContent = tr('未能确认服务器已取消。', 'Server cancellation could not be confirmed.');
  } finally {
    finishPhotoJob();
  }
};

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
for (const id of ['photo-files','camera']) el(id).onchange = event => visionLimits ? stagePhotos(event.target) : uploadPhotos(event.target);
el('photo-experimental-opt-in').addEventListener('change', event => {
  try { localStorage.setItem('cookwhat-beta-recognition', event.target.checked ? '1' : '0'); } catch {}
  if (event.target.checked) return;
  for (const [id, item] of photoCandidates) {
    if (item.tier === 'experimental') photoCandidates.delete(id);
  }
  showPhotoCandidates();
});
el('locale').addEventListener('change', () => { loadVisionStatus(); showPhotoCandidates(); });
loadVisionStatus();

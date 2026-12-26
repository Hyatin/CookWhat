let accountSession = null;
let accountsAvailable = false;
let siteAuthority = false;
let registrationOpen = true;
let favoriteItems = [];
let pendingEmail = '';
let resendDeadline = 0;
let countdownTimer = null;
let kitchenLabels = new Map();
let kitchenFoods = {};
let savingKitchen = false;
const kitchenGroups = {
  staple_grains: ['常备主食','Staple grains and starches'],
  staple_ingredients: ['常备食材','Staple ingredients'],
  custom_seasonings: ['自定义常备调料','Custom seasonings']
};
const feedback = (zh, en) => { el('account-feedback').textContent = tr(zh, en); };

function accountError(error) {
  const messages = {
    sign_in_required: ['会话已过期，请重新登录。','Your session expired. Sign in again.'],
    invalid_credentials: ['用户名或密码不正确。','Incorrect username or password.'],
    username_unavailable: ['此用户名不可用。','This username is unavailable.'],
    account_rate_limited: ['尝试过多，请稍后再试。','Too many attempts. Try again later.'],
    invalid_request: ['请检查输入格式。','Check the input format.'],
    unknown_identifier: ['部分设置已从食材库移除，请更新后重试。','Some settings are no longer in the catalog. Update them and retry.'],
    registration_closed: ['暂未开放公共注册。','Public registration is closed.'],
    csrf_rejected: ['请求验证失败，请刷新页面。','Request verification failed. Reload the page.'],
    email_not_verified: ['邮箱尚未完成验证，请查收验证码或重新发送。','Your email is not verified yet. Check the code or resend it.'],
    invalid_code: ['验证码不正确。','That verification code is incorrect.'],
    code_expired: ['验证码已过期或已失效，请重新发送。','The code has expired or is no longer valid. Request a new one.'],
    too_many_attempts: ['尝试次数过多，请重新发送验证码。','Too many attempts. Request a new code.'],
    resend_too_soon: ['发送过于频繁，请稍后再试。','Please wait before requesting another code.'],
    mail_unavailable: ['邮件服务暂时不可用，请稍后再试。','Email service is temporarily unavailable. Try again later.'],
    mail_failed: ['验证邮件发送失败，请稍后重试。','The verification email could not be sent. Try again.'],
    mail_rate_limited: ['邮件发送次数已达上限，请稍后再试。','Email sending limit reached. Try again later.'],
    verification_unavailable: ['验证服务暂时不可用，请稍后再试。','Verification is temporarily unavailable. Try again later.'],
    already_verified: ['该邮箱已完成验证，请直接登录。','This email is already verified. Sign in instead.']
  };
  if (error.message === 'sign_in_required') {
    resetPrivateState();
    location.hash = 'sign-in';
    showView();
  }
  feedback(...(messages[error.message] || ['请求失败，请重试。','Request failed. Please try again.']));
}

function accountWrite(action, body) {
  return api('account/' + action, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-CookWhat-CSRF': '1',
      'X-CookWhat-Session': accountSession?.csrf || ''},
    body: JSON.stringify(body || {})
  });
}

function updateAccountNav() {
  const signedIn = Boolean(accountSession?.username);
  el('account-nav').hidden = !accountsAvailable;
  el('signin-link').hidden = signedIn;
  el('register-link').hidden = signedIn || !registrationOpen;
  for (const id of ['kitchen-link','favorites-link','logout']) el(id).hidden = !signedIn;
  el('anonymous-kitchen').hidden = signedIn;
  el('saved-staples').hidden = !signedIn;
  el('signed-in-user').textContent = signedIn && siteAuthority ? tr('站点账户','Site account') : accountSession?.username || '';
}

const AUTH_VIEWS = ['sign-in','register','verify','forgot','reset'];
function showView() {
  let view = location.hash.slice(1);
  const signedIn = Boolean(accountSession?.username);
  if (!accountsAvailable) view = 'cook';
  if (!signedIn && ['kitchen','favorites'].includes(view)) view = 'sign-in';
  if (signedIn && AUTH_VIEWS.includes(view)) view = 'cook';
  if (view === 'register' && !registrationOpen) view = 'sign-in';
  if (!siteAuthority && ['verify','forgot','reset'].includes(view)) view = 'sign-in';
  const register = view === 'register';
  const signIn = view === 'sign-in';
  el('username-label').textContent = siteAuthority ? tr('电子邮件','Email') : tr('用户名','Username');
  el('username').type = siteAuthority ? 'email' : 'text';
  if (siteAuthority) el('username').removeAttribute('pattern');
  el('username').maxLength = siteAuthority ? 254 : 48;
  el('password').minLength = siteAuthority && !register ? 1 : 12;
  const showConfirm = register && siteAuthority;
  el('password-confirm-label').hidden = !showConfirm;
  el('password-confirm').hidden = !showConfirm;
  el('password-confirm').required = showConfirm;
  const auth = register || signIn;
  el('auth-view').hidden = !auth;
  el('verify-view').hidden = view !== 'verify';
  el('forgot-view').hidden = view !== 'forgot';
  el('reset-view').hidden = view !== 'reset';
  el('kitchen-view').hidden = view !== 'kitchen';
  el('favorites-view').hidden = view !== 'favorites';
  el('cook-view').hidden = ['sign-in','register','verify','forgot','reset','kitchen','favorites'].includes(view);
  el('password').autocomplete = register ? 'new-password' : 'current-password';
  el('password-hint').hidden = !register || siteAuthority;
  el('auth-title').textContent = register ? tr('创建账户','Create an account') : tr('登录','Sign in');
  el('auth-submit').textContent = el('auth-title').textContent;
  el('auth-switch-link').textContent = register
    ? tr('已有账户？登录','Already have an account? Sign in')
    : tr('没有账户？注册','No account yet? Register');
  el('auth-switch-link').hash = register ? '#sign-in' : '#register';
  el('auth-switch').hidden = signIn && !registrationOpen;
  el('forgot-row').hidden = !(signIn && siteAuthority);
  if (view === 'verify') {
    const email = (el('verify-email').value || pendingEmail || sessionStorage.getItem('cw_pending_email') || '').trim();
    if (email) el('verify-email').value = email;
  }
  if (view === 'reset') {
    const email = (el('reset-email').value || pendingEmail || sessionStorage.getItem('cw_pending_email') || '').trim();
    if (email) el('reset-email').value = email;
  }
  if (view === 'forgot' && !el('forgot-email').value) el('forgot-email').value = el('username').value.trim();
  for (const link of el('account-nav').querySelectorAll('a')) {
    if (link.hash === '#' + (view || 'cook')) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  if (view === 'favorites') renderFavorites();
  refreshCountdown();
}

function refreshCountdown() {
  const remaining = Math.max(0, Math.ceil((resendDeadline - Date.now()) / 1000));
  if (remaining <= 0 && countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
  const onVerify = location.hash === '#verify';
  const onReset = location.hash === '#reset';
  const btn = onVerify ? el('verify-resend') : onReset ? el('reset-resend') : null;
  const label = onVerify ? el('verify-countdown') : onReset ? el('reset-countdown') : null;
  if (!btn || !label) return;
  if (remaining > 0) {
    btn.disabled = true;
    label.textContent = tr('可在 ' + remaining + ' 秒后重新发送', 'Resend available in ' + remaining + 's');
  } else {
    btn.disabled = false;
    label.textContent = '';
  }
}

function startResendCountdown(seconds) {
  resendDeadline = Date.now() + Math.max(0, Number(seconds) || 0) * 1000;
  if (countdownTimer) clearInterval(countdownTimer);
  countdownTimer = setInterval(refreshCountdown, 500);
  refreshCountdown();
}

function resetPrivateState() {
  accountSession = null;
  savedKitchen = null;
  el('merge-guest-kitchen').hidden = true;
  settings(true).catch(failure);
  kitchenLabels.clear();
  kitchenFoods = {};
  favoriteItems = [];
  excluded.clear();
  selected.clear();
  photoCandidates.clear();
  showPhotoCandidates();
  el('food').value = '';
  el('suggestions').replaceChildren();
  el('kitchen-form').reset();
  for (const id of ['kitchen-foods','kitchen-equipment','kitchen-cuisines','session-staples',
    'now','near','related','status','detail','favorites-list']) el(id).replaceChildren();
  el('related-group').hidden = true;
  if (el('recipe').open) el('recipe').close();
  recommendationGeneration++;
  el('recommend').disabled = false;
  el('locale').value = localStorage.getItem('locale') === 'en' ? 'en' : 'zh-CN';
  applyTheme();
  localeUI();
  chips();
  el('status').textContent = tr('添加食材后，查找适合你的菜谱。','Add ingredients to start finding recipes.');
  updateAccountNav();
}

function applyAppearance() {
  const changed = locale() !== savedKitchen.locale;
  el('locale').value = savedKitchen.locale;
  applyTheme();
  localeUI();
  if (changed) {
    loadVisionStatus();
    showPhotoCandidates();
  }
}

function setKitchenBusy(busy) {
  savingKitchen = busy;
  for (const id of ['theme', 'locale', 'save-kitchen', 'merge-guest-kitchen']) {
    el(id).disabled = busy;
  }
}

async function changeAppearance(change) {
  if (!savedKitchen || savingKitchen) return;
  const owner = accountSession;
  setKitchenBusy(true);
  try {
    const updated = await accountWrite('kitchen', {...savedKitchen, ...change});
    if (accountSession !== owner) return;
    savedKitchen = updated;
    applyAppearance();
    await loadKitchenOptions();
    await loadFavorites();
    showView();
  } catch (error) {
    if (savedKitchen) applyAppearance();
    accountError(error);
  } finally { setKitchenBusy(false); }
}

function renderStaples() {
  const panel = el('session-staples');
  panel.replaceChildren();
  if (!savedKitchen) return;
  const ids = [...new Set([...savedKitchen.staple_grains, ...savedKitchen.staple_ingredients])];
  if (!ids.length) paragraph(tr('还没有常备项。','No saved staples yet.'), panel);
  for (const id of ids) {
    const row = document.createElement('div');
    row.className = 'session-staple';
    const name = kitchenLabels.get(id) || tr('旧食材', 'Legacy ingredient');
    paragraph(name, row, 'span');
    const control = button(excluded.has(id) ? tr('恢复','Restore') : tr('本次排除','Exclude for this session'), () => {
      if (excluded.has(id)) excluded.delete(id);
      else excluded.add(id);
      renderStaples();
      [...panel.querySelectorAll('button')].find(item => item.dataset.food === id)?.focus();
      if (el('now').childElementCount || el('near').childElementCount) recommend();
    });
    control.dataset.food = id;
    control.setAttribute('aria-label', control.textContent + ' · ' + name);
    row.append(control);
    panel.append(row);
  }
}

function buildKitchenPicker(group, title) {
  const fieldset = document.createElement('fieldset');
  paragraph(tr(...title), fieldset, 'legend');
  const label = document.createElement('label');
  label.textContent = tr('搜索食材','Search ingredients');
  const input = document.createElement('input');
  input.type = 'search';
  input.maxLength = 128;
  input.autocomplete = 'off';
  input.id = 'pick-' + group;
  label.htmlFor = input.id;
  const suggestions = document.createElement('div');
  suggestions.className = 'account-picker-results';
  suggestions.setAttribute('aria-live', 'polite');
  const chips = document.createElement('div');
  chips.className = 'account-chips';
  const items = kitchenFoods[group];
  function render() {
    chips.replaceChildren();
    for (const [id, name] of items) {
      const control = button(name + ' ×', () => { items.delete(id); render(); input.focus(); });
      control.setAttribute('aria-label', tr('移除 ','Remove ') + name);
      chips.append(control);
    }
  }
  let timer;
  function pick(item) {
    items.set(item.id, item.name);
    input.value = '';
    suggestions.replaceChildren();
    render();
    input.focus();
  }
  async function lookup(confirm = false) {
    const value = input.value.trim();
    suggestions.replaceChildren();
    if (!value) return;
    try {
      const result = await api('ingredients/search?q=' + encodeURIComponent(value));
      if (input.value.trim() !== value) return;
      if (confirm && result.status === 'exact') return pick(result.items[0]);
      for (const item of result.items) {
        const name = item.name;
        suggestions.append(button(name, () => pick(item)));
      }
      if (!result.items.length) paragraph(tr('未找到食材','No ingredients found'), suggestions);
    } catch (error) { accountError(error); }
  }
  input.oninput = () => { clearTimeout(timer); timer = setTimeout(lookup, 150); };
  input.onkeydown = event => {
    if (event.key === 'Enter') { event.preventDefault(); clearTimeout(timer); lookup(true); }
  };
  fieldset.append(label, input, suggestions, chips);
  render();
  el('kitchen-foods').append(fieldset);
}

async function loadKitchenOptions() {
  const owner = accountSession;
  const [options, equipment] = await Promise.all([api('account/options'), api('equipment')]);
  if (!savedKitchen || owner !== accountSession) return;
  kitchenLabels = new Map(options.ingredients.map(item => [item.id, item.name]));
  el('kitchen-foods').replaceChildren();
  for (const [group, title] of Object.entries(kitchenGroups)) {
    kitchenFoods[group] = new Map(savedKitchen[group].map(id => [id, kitchenLabels.get(id) || tr('旧食材', 'Legacy ingredient')]));
    buildKitchenPicker(group, title);
  }
  equipmentChecks('kitchen-equipment', equipment, savedKitchen.user_equipment);
  checks('kitchen-cuisines', options.cuisines, savedKitchen.cuisines);
  el('kitchen-profile').value = savedKitchen.seasoning_availability;
  el('kitchen-servings').value = savedKitchen.servings;
  el('kitchen-minutes').value = savedKitchen.preferred_minutes ?? '';
  el('kitchen-difficulty').value = savedKitchen.difficulty;
  el('kitchen-fewer').checked = savedKitchen.seasoning_preference === 'PREFER_FEWER';
  el('kitchen-locale').value = savedKitchen.locale;
  el('kitchen-theme').value = savedKitchen.theme;
  renderStaples();
}

el('kitchen-form').onsubmit = async event => {
  event.preventDefault();
  if (!savedKitchen || savingKitchen || !kitchenFoods.staple_grains) return;
  const owner = accountSession;
  setKitchenBusy(true);
  feedback('正在保存…','Saving…');
  try {
    const kitchen = Object.fromEntries(Object.keys(kitchenGroups).map(key => [key, [...kitchenFoods[key].keys()]]));
    const updated = await accountWrite('kitchen', {...kitchen,
      user_equipment: checked('kitchen-equipment'), cuisines: checked('kitchen-cuisines'),
      seasoning_availability: el('kitchen-profile').value,
      servings: el('kitchen-servings').valueAsNumber, preferred_minutes: el('kitchen-minutes').valueAsNumber || null,
      difficulty: el('kitchen-difficulty').value, seasoning_preference: el('kitchen-fewer').checked ? 'PREFER_FEWER' : 'NEUTRAL',
      locale: el('kitchen-locale').value, theme: el('kitchen-theme').value
    });
    if (accountSession !== owner) return;
    savedKitchen = updated;
    applyAppearance();
    await loadKitchenOptions();
    await loadFavorites();
    if (el('now').childElementCount || el('near').childElementCount) recommend();
    feedback('厨房设置已保存。','Kitchen settings saved.');
  } catch (error) { accountError(error); }
  finally { setKitchenBusy(false); }
};

function renderFavorites() {
  const node = el('favorites-list');
  node.replaceChildren();
  if (!favoriteItems.length) paragraph(tr('还没有收藏。','No favorites yet.'), node);
  for (const item of favoriteItems) {
    const row = document.createElement('div');
    row.className = 'favorite-row';
    row.append(button(item.name, () => detail(item.recipe_id)), favoriteButton(item.recipe_id));
    node.append(row);
  }
}

async function loadFavorites() {
  const session = accountSession;
  const result = await api('account/favorites');
  if (session !== accountSession) return;
  favoriteItems = result;
  renderFavorites();
}

function favoriteButton(id) {
  const isSaved = favoriteItems.some(item => item.recipe_id === id);
  const label = isSaved ? tr('取消收藏','Remove favorite') : tr('收藏菜谱','Save favorite');
  const node = button(label, async () => {
    node.disabled = true;
    node.textContent = isSaved ? tr('正在取消收藏…', 'Removing favorite…') : tr('正在收藏…', 'Saving favorite…');
    node.setAttribute('aria-busy', 'true');
    try {
      await accountWrite('favorites', {recipe_id: id, saved: !isSaved});
      await loadFavorites();
      node.replaceWith(favoriteButton(id));
    } catch (error) {
      accountError(error);
      node.textContent = label;
      node.disabled = false;
      node.removeAttribute('aria-busy');
    }
  });
  node.setAttribute('aria-pressed', String(isSaved));
  return node;
}

async function restoreAccount(info) {
  accountSession = info;
  if (info.username) {
    savedKitchen = await api('account/kitchen');
    el('merge-guest-kitchen').hidden = !guestKitchen();
    applyAppearance();
    await Promise.all([loadKitchenOptions(), loadFavorites()]);
  }
  updateAccountNav();
  showView();
}

el('auth-form').onsubmit = async event => {
  event.preventDefault();
  const register = location.hash === '#register' && registrationOpen;
  const email = el('username').value.trim();
  const passwordValue = el('password').value;
  if (register && siteAuthority && passwordValue !== el('password-confirm').value) {
    feedback('两次输入的密码不一致。','The passwords do not match.');
    return;
  }
  el('auth-submit').disabled = true;
  feedback('正在处理…','Please wait…');
  try {
    const action = register ? 'register' : 'login';
    const payload = register && siteAuthority
      ? {username: email, password: el('password').value, password_confirm: el('password-confirm').value}
      : {username: el('username').value, password: el('password').value};
    const info = await accountWrite(action, payload);
    el('auth-form').reset();
    if (info.confirmation_pending) {
      if (siteAuthority) {
        pendingEmail = email.toLowerCase();
        sessionStorage.setItem('cw_pending_email', pendingEmail);
        el('verify-email').value = pendingEmail;
        el('verify-code').value = '';
        el('verify-password').value = passwordValue;
        el('verify-password-confirm').value = passwordValue;
        location.hash = 'verify';
        showView();
        feedback('验证码已发送，请查收邮箱。','Verification code sent — check your email.');
        startResendCountdown(info.resend_after || 60);
      } else {
        location.hash = 'sign-in';
        feedback('请查收验证邮件，再登录。','Check your confirmation email, then sign in.');
      }
      return;
    }
    resetPrivateState();
    await restoreAccount(info);
    location.hash = action === 'register' ? 'kitchen' : 'cook';
    showView();
    feedback('已登录。','Signed in.');
  } catch (error) {
    if (error.message === 'email_not_verified' && siteAuthority) {
      pendingEmail = email.toLowerCase();
      sessionStorage.setItem('cw_pending_email', pendingEmail);
      el('verify-email').value = pendingEmail;
      el('verify-code').value = '';
      el('verify-password').value = passwordValue;
      el('verify-password-confirm').value = passwordValue;
      location.hash = 'verify';
      showView();
      feedback('邮箱尚未完成验证，请查收验证码或重新发送。','Your email is not verified yet. Check the code or resend it.');
      return;
    }
    accountError(error);
  }
  finally { el('password').value = ''; el('password-confirm').value = ''; el('auth-submit').disabled = false; }
};

el('verify-form').onsubmit = async event => {
  event.preventDefault();
  const email = el('verify-email').value.trim().toLowerCase();
  const password = el('verify-password').value;
  if (password !== el('verify-password-confirm').value) {
    feedback('两次输入的密码不一致。','The passwords do not match.');
    return;
  }
  el('verify-submit').disabled = true;
  feedback('正在验证…','Verifying…');
  try {
    await accountWrite('verify-register', {
      username: email, code: el('verify-code').value.trim(),
      password, password_confirm: el('verify-password-confirm').value,
    });
    el('verify-form').reset();
    pendingEmail = '';
    sessionStorage.removeItem('cw_pending_email');
    el('username').value = email;
    location.hash = 'sign-in';
    showView();
    feedback('邮箱验证成功，请登录。','Email verified. Please sign in.');
  } catch (error) { accountError(error); }
  finally { el('verify-submit').disabled = false; }
};

el('forgot-form').onsubmit = async event => {
  event.preventDefault();
  const email = el('forgot-email').value.trim().toLowerCase();
  el('forgot-submit').disabled = true;
  feedback('正在发送…','Sending…');
  try {
    const result = await accountWrite('forgot-password', {username: email});
    pendingEmail = email;
    sessionStorage.setItem('cw_pending_email', email);
    el('reset-email').value = email;
    el('reset-code').value = '';
    el('reset-password').value = '';
    el('reset-password-confirm').value = '';
    location.hash = 'reset';
    showView();
    feedback('如果该邮箱已注册，重置验证码已发送，请查收邮箱。','If this email is registered, a reset code has been sent — check your email.');
    startResendCountdown(result.resend_after || 60);
  } catch (error) { accountError(error); }
  finally { el('forgot-submit').disabled = false; }
};

el('reset-form').onsubmit = async event => {
  event.preventDefault();
  const email = el('reset-email').value.trim().toLowerCase();
  if (el('reset-password').value !== el('reset-password-confirm').value) {
    feedback('两次输入的密码不一致。','The passwords do not match.');
    return;
  }
  el('reset-submit').disabled = true;
  feedback('正在重置…','Resetting…');
  try {
    await accountWrite('reset-password', {
      username: email, code: el('reset-code').value.trim(),
      password: el('reset-password').value, password_confirm: el('reset-password-confirm').value,
    });
    el('reset-form').reset();
    pendingEmail = '';
    sessionStorage.removeItem('cw_pending_email');
    el('username').value = email;
    location.hash = 'sign-in';
    showView();
    feedback('密码已重置，请使用新密码登录。','Password reset. Sign in with your new password.');
  } catch (error) { accountError(error); }
  finally { el('reset-submit').disabled = false; }
};

async function resendCode(purpose, emailInputId, buttonId) {
  const email = el(emailInputId).value.trim().toLowerCase();
  if (!email) { feedback('请填写电子邮件。','Enter your email.'); return; }
  el(buttonId).disabled = true;
  try {
    const result = await accountWrite('resend-code', {username: email, purpose});
    feedback('验证码已重新发送，请查收邮箱。','Verification code resent — check your email.');
    startResendCountdown(result.resend_after || 60);
  } catch (error) {
    if (error.message === 'resend_too_soon') {
      startResendCountdown(error.retryAfter || 60);
      feedback('发送过于频繁，请稍后再试。','Please wait a moment before requesting another code.');
    } else if (error.message === 'mail_rate_limited') {
      feedback('邮件发送次数已达上限，请稍后再试。','Email sending limit reached. Try again later.');
      el(buttonId).disabled = false;
    } else {
      accountError(error);
      el(buttonId).disabled = false;
    }
  }
}
el('verify-resend').onclick = () => resendCode('register', 'verify-email', 'verify-resend');
el('reset-resend').onclick = () => resendCode('reset', 'reset-email', 'reset-resend');
el('logout').onclick = async () => {
  el('logout').disabled = true;
  try {
    await accountWrite('logout');
    resetPrivateState();
    location.hash = 'cook';
    showView();
    feedback('已退出。','Signed out.');
  } catch (error) { accountError(error); }
  finally { el('logout').disabled = false; }
};
window.addEventListener('hashchange', () => {
  showView();
  document.querySelector('.secondary-view:not([hidden]) h1')?.focus();
});
el('locale').addEventListener('change', showView);

async function initAccounts() {
  try {
    const info = await api('account/session');
    accountsAvailable = true;
    siteAuthority = info.authority === 'supabase';
    registrationOpen = info.signup !== false;
    await restoreAccount(info);
  } catch (error) {
    if (error.message !== 'not_found' && error.message !== 'route_error') accountError(error);
  }
}
initAccounts();

el('merge-guest-kitchen').onclick = async () => {
  const guest = guestKitchen();
  if (!savedKitchen || !guest) return;
  const owner = accountSession;
  setKitchenBusy(true);
  try {
    const updated = await accountWrite('kitchen?merge=1', {...savedKitchen, ...guest});
    if (accountSession !== owner) return;
    savedKitchen = updated;
    localStorage.removeItem(guestKitchenKey); el('merge-guest-kitchen').hidden = true;
    await loadKitchenOptions();
  } catch { failure(); }
  finally { setKitchenBusy(false); }
};

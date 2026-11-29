import {api, byId, el, modes, money, platformNames, services, states} from './shared.js';

let token = '', offset = 0, count = 0, prior = [], generation = 0;
const notice = byId('notice');
function lock() {
  ++generation;
  token = '';
  offset = 0;
  count = 0;
  prior = [];
  byId('admin-key').value = '';
  byId('list').replaceChildren();
  byId('dashboard').hidden = true;
  byId('logout').hidden = true;
  byId('sign-in').hidden = false;
  byId('admin-key').focus();
  notice.textContent = '';
}
function errorMessage(error, output) {
  if (error.status === 401 || error.status === 403) {
    lock();
    notice.textContent = error.message;
  } else output.textContent = error.message;
}

// --- Tabs ---
document.querySelectorAll('.admin-tabs .tab').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.admin-tabs .tab').forEach(t => t.classList.remove('active'));
    btn.classList.add('active');
    const tab = btn.dataset.tab;
    byId('tab-orders').hidden = tab !== 'orders';
    byId('tab-tariffs').hidden = tab !== 'tariffs';
    byId('tab-accounts').hidden = tab !== 'accounts';
    if (tab === 'tariffs') loadTariffs();
    if (tab === 'accounts') loadAccounts(0);
  });
});

// --- Orders (existing) ---
function orderRow(order) {
  const details = el('details', undefined, 'admin-order');
  const summary = el('summary');
  const identity = el('span');
  const date = new Date(order.created_at);
  const when = Number.isFinite(date.getTime()) ? date.toLocaleString('ru-RU') : order.created_at;
  identity.append(el('strong', order.id), el('small', when + ' · ' + (platformNames[order.platform] || order.platform)));
  const payment = el('span');
  payment.append(el('strong', states[order.status] || order.status), el('small', money(order.amount, order.currency) + ' · ' + modes[order.mode]));
  const workflow = el('span', services[order.service_status] || order.service_status, 'service');
  summary.append(identity, payment, workflow);
  const form = el('form', undefined, 'stack');
  const stateLabel = el('label', 'Обработка заказа');
  const select = el('select');
  select.id = 'status-' + order.id;
  stateLabel.htmlFor = select.id;
  for (const [value, name] of Object.entries(services)) select.add(new Option(name, value));
  select.value = order.service_status;
  const noteLabel = el('label', 'Заметка для команды');
  const note = el('textarea');
  note.id = 'note-' + order.id;
  noteLabel.htmlFor = note.id;
  note.value = order.note || '';
  note.rows = 3; note.maxLength = 1000;
  const save = el('button', 'Сохранить', 'button dark');
  save.type = 'submit';
  const result = el('p', undefined, 'message');
  result.setAttribute('role','status');
  form.append(stateLabel, select, noteLabel, note, save, result);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const current = generation;
    save.disabled = true;
    result.textContent = '';
    try {
      const saved = await api('/api/admin/orders/' + encodeURIComponent(order.id), {method:'PATCH', token,
        body:{service_status:select.value,note:note.value,revision:order.revision}});
      if (generation !== current) return;
      order.revision = saved.revision;
      workflow.textContent = services[select.value];
      result.textContent = 'Сохранено.';
    } catch (error) {
      if (generation === current) {
        if (error.status === 409) result.textContent = 'Заказ уже изменён. Скопируйте свою заметку и обновите список.';
        else errorMessage(error, result);
      }
    }
    finally { save.disabled = false; }
  });
  details.append(summary, form);
  return details;
}
async function load(start, history) {
  const stamp = ++generation;
  const login = byId('auth').querySelector('button');
  login.disabled = byId('previous').disabled = byId('next').disabled = byId('refresh').disabled = true;
  notice.textContent = '';
  try {
    const data = await api('/api/admin/orders?offset=' + start, {token});
    if (stamp !== generation) return;
    offset = start; count = data.orders.length; prior = history;
    byId('dashboard').hidden = false;
    byId('sign-in').hidden = true;
    byId('logout').hidden = false;
    byId('admin-key').value = '';
    byId('list').replaceChildren(...data.orders.map(orderRow));
    byId('count').textContent = data.total ?
      'Показаны ' + (start + 1) + '–' + (start + count) + ' из ' + data.total : 'Заказов пока нет.';
    byId('next').hidden = !count || start + count >= data.total;
    byId('previous').hidden = !prior.length;
  } catch (error) { if (generation === stamp) errorMessage(error, notice); }
  finally {
    if (generation === stamp || !token) {
      login.disabled = byId('previous').disabled = byId('next').disabled = byId('refresh').disabled = false;
    }
  }
}

// --- Tariffs ---
async function loadTariffs() {
  const list = byId('tariff-list');
  list.replaceChildren(el('p', 'Загрузка…', 'muted'));
  try {
    const tariffs = await api('/api/admin/license/tariffs', {token});
    list.replaceChildren();
    if (!tariffs.length) { list.append(el('p', 'Тарифов пока нет.', 'muted')); return; }
    tariffs.forEach(t => list.append(tariffRow(t)));
  } catch (error) { errorMessage(error, notice); }
}

function tariffRow(t) {
  const row = el('div', undefined, 'tariff-row');
  const info = el('div', undefined, 'info');
  const credits = t.credits === -1 ? 'безлимит' : t.credits + ' кредит(ов)';
  info.append(
    el('strong', t.name + ' (' + t.id + ')'),
    el('small', credits + ' · ' + t.price + ' ₽ · порядок: ' + t.sort_order)
  );
  const actions = el('div', undefined, 'actions');
  const badge = el('span', t.active ? 'Активен' : 'Выключен', 'badge ' + (t.active ? 'active' : 'frozen'));
  const toggleBtn = el('button', t.active ? 'Выключить' : 'Включить', 'button outline');
  toggleBtn.style.fontSize = '13px';
  toggleBtn.style.padding = '4px 10px';
  toggleBtn.addEventListener('click', async () => {
    toggleBtn.disabled = true;
    try {
      await api('/api/admin/license/tariffs/' + encodeURIComponent(t.id), {
        method: 'PATCH', token, body: {active: !t.active}
      });
      loadTariffs();
    } catch (error) { errorMessage(error, notice); toggleBtn.disabled = false; }
  });
  actions.append(badge, toggleBtn);
  row.append(info, actions);
  return row;
}

byId('refresh-tariffs').addEventListener('click', loadTariffs);
byId('add-tariff').addEventListener('submit', async event => {
  event.preventDefault();
  const result = byId('tariff-add-notice');
  result.textContent = '';
  const body = {
    id: byId('new-tariff-id').value.trim(),
    name: byId('new-tariff-name').value.trim(),
    credits: parseInt(byId('new-tariff-credits').value, 10),
    price: byId('new-tariff-price').value.trim()
  };
  try {
    await api('/api/admin/license/tariffs', {method: 'POST', token, body});
    byId('add-tariff').reset();
    result.textContent = 'Тариф создан.';
    loadTariffs();
  } catch (error) { errorMessage(error, result); }
});

// --- Accounts ---
let accOffset = 0;
async function loadAccounts(start) {
  const list = byId('account-list');
  list.replaceChildren(el('p', 'Загрузка…', 'muted'));
  byId('account-count').textContent = '';
  try {
    const data = await api('/api/admin/license/accounts?offset=' + start, {token});
    accOffset = start;
    list.replaceChildren();
    if (!data.accounts.length) { list.append(el('p', 'Аккаунтов пока нет.', 'muted')); return; }
    byId('account-count').textContent = 'Показаны ' + (start + 1) + '–' + (start + data.accounts.length) + ' из ' + data.total;
    data.accounts.forEach(a => list.append(accountRow(a)));
  } catch (error) { errorMessage(error, notice); }
}

function accountRow(a) {
  const details = el('details', undefined, 'account-row');
  const summary = el('summary');
  const meta = el('div', undefined, 'meta');
  const date = new Date(a.created);
  const when = Number.isFinite(date.getTime()) ? date.toLocaleString('ru-RU') : a.created;
  meta.append(
    el('strong', a.email || '(нет email)'),
    el('small', a.id + ' · ' + when)
  );
  const badges = el('span');
  if (a.frozen) badges.append(el('span', 'Заблокирован', 'badge frozen'));
  if (a.unlimited) badges.append(el('span', 'Безлимит', 'badge unlimited'));
  else badges.append(el('span', a.credits + ' кредитов', 'badge active'));
  summary.append(meta, badges);

  const form = el('form', undefined, 'stack');
  form.style.padding = '12px';

  const freezeBtn = el('button', a.frozen ? 'Разблокировать' : 'Заблокировать', 'button ' + (a.frozen ? 'dark' : 'outline'));
  freezeBtn.type = 'button';
  freezeBtn.addEventListener('click', async () => {
    freezeBtn.disabled = true;
    try {
      await api('/api/admin/license/accounts/' + encodeURIComponent(a.id), {
        method: 'PATCH', token, body: {frozen: !a.frozen}
      });
      loadAccounts(accOffset);
    } catch (error) { errorMessage(error, notice); freezeBtn.disabled = false; }
  });

  const credLabel = el('label', 'Установить кредиты');
  const credInput = el('input');
  credInput.type = 'number';
  credInput.min = '-1';
  credInput.value = a.credits;
  credInput.style.width = '100px';
  const credBtn = el('button', 'Применить', 'button outline');
  credBtn.type = 'button';
  credBtn.style.fontSize = '13px';
  credBtn.style.padding = '4px 10px';
  const credResult = el('p', undefined, 'message');
  credResult.setAttribute('role', 'status');
  credBtn.addEventListener('click', async () => {
    credBtn.disabled = true;
    credResult.textContent = '';
    const val = parseInt(credInput.value, 10);
    try {
      await api('/api/admin/license/accounts/' + encodeURIComponent(a.id), {
        method: 'PATCH', token, body: {credits: val, unlimited: val === -1}
      });
      credResult.textContent = 'Обновлено.';
      loadAccounts(accOffset);
    } catch (error) { errorMessage(error, credResult); credBtn.disabled = false; }
  });

  const credRow = el('div');
  credRow.style.display = 'flex';
  credRow.style.gap = '8px';
  credRow.style.alignItems = 'center';
  credRow.append(credLabel, credInput, credBtn);

  const fpLabel = el('small', 'Fingerprint: ' + (a.fingerprint_hash || '—').slice(0, 16) + '…');
  fpLabel.style.color = 'var(--muted, #666)';

  form.append(freezeBtn, credRow, credResult, fpLabel);
  details.append(summary, form);
  return details;
}

byId('refresh-accounts').addEventListener('click', () => loadAccounts(accOffset));

// --- Auth & init ---
byId('auth').addEventListener('submit', event => { event.preventDefault(); token = byId('admin-key').value.trim(); load(0, []); });
byId('refresh').addEventListener('click', () => load(offset, prior));
byId('previous').addEventListener('click', () => load(prior[prior.length - 1], prior.slice(0, -1)));
byId('next').addEventListener('click', () => load(offset + count, [...prior, offset]));
byId('logout').addEventListener('click', lock);

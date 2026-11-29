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
byId('auth').addEventListener('submit', event => { event.preventDefault(); token = byId('admin-key').value.trim(); load(0, []); });
byId('refresh').addEventListener('click', () => load(offset, prior));
byId('previous').addEventListener('click', () => load(prior[prior.length - 1], prior.slice(0, -1)));
byId('next').addEventListener('click', () => load(offset + count, [...prior, offset]));
byId('logout').addEventListener('click', lock);

import {api, byId, confirmationURL, copyCode, legalLinks, money, platformNames, platforms, readSession, saveSession, states} from './shared.js';

const notice = byId('notice');
const queryID = new URLSearchParams(location.search).get('id');
let active = '', config = null;

async function display(order) {
  byId('lookup').hidden = true;
  byId('result').hidden = false;
  byId('state').textContent = states[order.status] || order.status;
  byId('summary').textContent = [platformNames[order.platform], money(order.amount, order.currency),
    order.mode === 'demo' ? 'демонстрационный заказ' : order.mode === 'test' ? 'тестовый заказ' : ''].filter(Boolean).join(' · ');
  byId('active-code').textContent = active;
  byId('pending').hidden = order.status !== 'pending';
  byId('demo-confirm').hidden = order.mode !== 'demo';
  const payment = confirmationURL(order.confirmation_url);
  const provider = byId('provider');
  provider.hidden = !(order.mode !== 'demo' && payment && new URL(payment).origin !== location.origin);
  if (!provider.hidden) provider.href = payment;
  else provider.removeAttribute('href');
  byId('pending-info').textContent = order.mode === 'demo' ? 'Тест откроет загрузку без списания денег.' :
    'После оплаты проверьте статус, чтобы получить сборку.';
  byId('again').hidden = !['canceled','refunded'].includes(order.status);
  byId('delivery').hidden = order.status !== 'succeeded';
  byId('paid-refresh').hidden = order.status !== 'succeeded';
  if (order.status === 'succeeded') {
    byId('get-file').disabled = true;
    config = await api('/api/config');
    legalLinks(config.links);
    const any = platforms(byId('download-platform'), config.platforms, order.platform);
    byId('get-file').disabled = !any;
    if (!any) notice.textContent = 'Сборки временно недоступны. Вы можете вернуться с тем же кодом позже.';
  }
}

async function lookup(token, fromReturn = false) {
  if (!token) return;
  const order = await api('/api/order', {token});
  if (fromReturn && queryID && order.id !== queryID) throw new Error('Введите код заказа, оплату которого вы хотите проверить.');
  active = token;
  saveSession('order', active);
  await display(order);
}

async function run(button, task) {
  button.disabled = true;
  notice.textContent = '';
  try { await task(); }
  catch (error) { notice.textContent = error.message; }
  finally { button.disabled = false; }
}
byId('lookup').addEventListener('submit', event => {
  event.preventDefault();
  run(event.currentTarget.querySelector('button'), () => lookup(byId('order-code').value.trim()));
});
byId('demo-confirm').addEventListener('click', event => run(event.currentTarget, async () => {
  const order = await api('/api/demo/confirm', {method:'POST', token:active, body:{}});
  await display(order);
}));
byId('paid-refresh').addEventListener('click', event => run(event.currentTarget, () => lookup(active)));
byId('refresh').addEventListener('click', event => run(event.currentTarget, () => lookup(active)));
byId('delivery').addEventListener('submit', event => {
  event.preventDefault();
  run(byId('get-file'), async () => {
    const result = await api('/api/download', {method:'POST', token:active, body:{platform:byId('download-platform').value}});
    const url = new URL(result.url, location.origin);
    if (url.origin !== location.origin || !url.pathname.startsWith('/files/')) throw new Error('Ссылка на файл недоступна. Повторите загрузку.');
    location.assign(url.href);
    notice.textContent = 'Запрос на загрузку отправлен.';
  });
});
byId('switch').addEventListener('click', () => {
  active = '';
  saveSession('order', '');
  byId('active-code').textContent = '';
  byId('result').hidden = true;
  byId('lookup').hidden = false;
  byId('order-code').value = '';
  byId('order-code').focus();
  notice.textContent = '';
});
byId('copy-code').addEventListener('click', () => copyCode(active, notice));
api('/api/config').then(data => legalLinks(data.links)).catch(() => {});
const previouslyOpened = readSession('order');
if (previouslyOpened) run(byId('lookup').querySelector('button'), () => lookup(previouslyOpened, true));

import {api, byId, el, icon, releaseCount, states, platformNames, money} from './shared.js';

const query = new URLSearchParams(location.search);
const selected = query.get('app');
const sections = ['catalog','guide','status'];
let groups = [];

function showTab(id) {
  if (!sections.includes(id)) id = 'catalog';
  for (const tab of sections) {
    byId(tab + '-section').hidden = id !== tab;
    document.querySelector('[data-tab="' + tab + '"]').setAttribute('aria-pressed', String(id === tab));
  }
}
for (const button of document.querySelectorAll('[data-tab]')) button.addEventListener('click', () => showTab(button.dataset.tab));
// Guests using the web catalogue should not load Telegram's SDK.
const launch = new URLSearchParams(location.hash.slice(1));
if (launch.has('tgWebAppPlatform') || launch.has('tgWebAppData') || window.TelegramWebviewProxy) {
  const sdk = document.createElement('script');
  sdk.src = 'https://telegram.org/js/telegram-web-app.js';
  sdk.addEventListener('load', () => window.Telegram?.WebApp?.ready());
  document.head.append(sdk);
}
showTab(query.get('tab'));

function searchable(group) {
  return [group.title, group.aliases, ...group.releases.flatMap(item => [item.title, item.id, item.aliases])]
    .join(' ').toLocaleLowerCase('ru-RU').replaceAll('ё','е');
}
function draw() {
  const search = byId('search').value.trim().toLocaleLowerCase('ru-RU').replaceAll('ё','е');
  const matches = groups.filter(group => searchable(group).includes(search));
  const results = byId('results');
  results.replaceChildren();
  for (const group of matches) {
    const detail = el('details', undefined, 'app-row');
    detail.open = (!search && group.key === selected) || (!!search && matches.length === 1);
    const summary = el('summary');
    const title = el('span', undefined, 'app-name');
    title.append(el('strong', group.title), el('small', releaseCount(group.releases.length)));
    summary.append(icon(group), title);
    const list = el('ul', undefined, 'releases');
    for (const release of group.releases) {
      const li = el('li');
      li.append(el('span', release.title), el('code', release.id));
      list.append(li);
    }
    detail.append(summary, list);
    results.append(detail);
  }
  byId('catalog-message').textContent = matches.length ? '' : 'По этому запросу ничего не найдено.';
}
async function load() {
  try {
    const config = await api('/api/config');
    groups = config.catalog;
    byId('catalog-snapshot').textContent = 'На ' + config.catalog_checked_on + ' этих выпусков не было в российском App Store.';
    draw();
  }
  catch (error) {
    const output = byId('catalog-message');
    const retry = el('button', 'Повторить', 'text-link');
    retry.type = 'button';
    retry.onclick = () => { output.replaceChildren(); load(); };
    output.textContent = error.message + ' '; output.append(retry);
  }
}
byId('search').addEventListener('input', draw);
byId('status-form').addEventListener('submit', async event => {
  event.preventDefault();
  const button = event.currentTarget.querySelector('button');
  button.disabled = true;
  byId('mini-order').hidden = true;
  byId('order-message').textContent = 'Проверяем заказ…';
  try {
    const order = await api('/api/order', {token:byId('status-code').value.trim()});
    byId('mini-state').textContent = states[order.status] || order.status;
    byId('mini-summary').textContent = [platformNames[order.platform], money(order.amount, order.currency)].join(' · ');
    byId('mini-order').hidden = false;
    byId('order-message').textContent = '';
  } catch (error) { byId('order-message').textContent = error.message; }
  finally { button.disabled = false; }
});
load();

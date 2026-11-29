import {api, byId, money, platforms, legalLinks, newOrderCode, releaseCount, el, icon, copyCode, confirmationURL, saveSession, readSession} from './shared.js';

const form = byId('checkout-form');
const message = byId('checkout-message');
const select = byId('platform');
let config, activeToken = '', draft = null;

function showFeatured(groups) {
  const list = byId('featured');
  list.replaceChildren();
  for (const group of groups) {
    const link = el('a', undefined, 'feature');
    link.href = '/mini?app=' + encodeURIComponent(group.key);
    const name = el('span');
    name.append(el('strong', group.title), el('small', releaseCount(group.releases.length)));
    link.append(icon(group), name);
    list.append(link);
  }
}

async function init() {
  try {
    config = await api('/api/config');
    showFeatured(config.catalog);
    legalLinks(config.links);
    const any = platforms(select, config.platforms, 'windows');
    byId('price').textContent = money(config.amount, config.currency);
    byId('create').disabled = !any;
    byId('email-field').hidden = !config.receipt_email_required;
    byId('email').required = !!config.receipt_email_required;
    byId('mode').textContent = config.mode === 'demo' ? 'Демонстрационный заказ. Списания денег не будет.' :
      config.mode === 'test' ? 'Тестовая касса ЮKassa. Используйте тестовую карту.' : 'Оплата через ЮKassa.';
    if (!any) message.textContent = 'Сборки временно недоступны. Оформление откроется, когда появятся файлы.';
  } catch (error) {
    message.textContent = error.message;
    const retry = el('button', 'Повторить', 'text-link');
    retry.type = 'button';
    retry.onclick = () => { message.replaceChildren(); init(); };
    message.append(' ', retry);
    select.replaceChildren(new Option('Версии временно недоступны'));
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!config || byId('create').disabled) return;
  byId('create').disabled = true;
  select.disabled = true;
  byId('email').readOnly = true;
  message.textContent = 'Оформляем заказ…';
  try {
    // Keep the same intent even after a timeout/reload. No email is kept in storage.
    if (!draft || draft.platform !== select.value) {
      const key = 'draft.' + select.value;
      draft = {platform: select.value, key, token: readSession(key) || newOrderCode()};
      saveSession(key, draft.token);
    }
    const body = {platform:select.value};
    if (config.receipt_email_required) body.email = byId('email').value.trim();
    const order = await api('/api/orders', {method:'POST', token:draft.token, body});
    activeToken = draft.token;
    saveSession('order', activeToken);
    saveSession(draft.key, '');
    byId('created-code').textContent = activeToken;
    const pay = byId('pay-link');
    const target = confirmationURL(order.confirmation_url);
    pay.href = order.status === 'pending' && target ? target : '/order';
    pay.textContent = order.status === 'pending' && config.mode !== 'demo' && target ? 'Перейти в ЮKassa' : 'Открыть заказ';
    form.hidden = true;
    byId('created').hidden = false;
    message.textContent = '';
    pay.focus();
  } catch (error) {
    message.textContent = error.message;
    if (error.status === 409 && draft) { saveSession(draft.key, ''); draft = null; }
  } finally {
    select.disabled = false;
    byId('create').disabled = false;
    byId('email').readOnly = false;
  }
});
byId('copy-code').addEventListener('click', () => copyCode(activeToken, message));
init();

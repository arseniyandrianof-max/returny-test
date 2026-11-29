export const byId = id => document.getElementById(id);

export async function api(path, {method = 'GET', token, body} = {}) {
  const headers = {Accept:'application/json'};
  if (token) headers.Authorization = 'Bearer ' + token;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const controller = new AbortController();
  const deadline = setTimeout(() => controller.abort(), 35000);
  let response;
  try {
    response = await fetch(path, {method, headers, body: body === undefined ? undefined : JSON.stringify(body),
      cache:'no-store', credentials:'omit', redirect:'error', signal:controller.signal});
  } catch {
    throw new Error('Сервер не ответил. Проверьте подключение и попробуйте снова.');
  } finally { clearTimeout(deadline); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.error || 'Не удалось выполнить запрос. Попробуйте снова.');
    error.status = response.status;
    throw error;
  }
  return data;
}

export const money = (value, currency = 'RUB') => new Intl.NumberFormat('ru-RU', {
  style:'currency', currency, minimumFractionDigits:Number(value) % 1 ? 2 : 0
}).format(Number(value));

export const states = {pending:'Ожидает оплаты', succeeded:'Оплачен', canceled:'Отменён', refunded:'Возвращён'};
export const services = {new:'Новый', in_progress:'В работе', done:'Обработан'};
export const modes = {demo:'Демо', test:'Тест', live:'ЮKassa'};
export const platformNames = {windows:'Windows x64','mac-arm':'Mac с Apple Silicon','mac-intel':'Mac с Intel'};

export function platforms(select, entries, preferred) {
  select.replaceChildren();
  for (const entry of entries) {
    const option = new Option(entry.label + (entry.available ? '' : ' — временно недоступно'), entry.id);
    option.disabled = !entry.available;
    select.add(option);
  }
  const choice = entries.find(item => item.available && item.id === preferred) || entries.find(item => item.available);
  if (choice) select.value = choice.id;
  select.disabled = !choice;
  return !!choice;
}

export function releaseCount(n) {
  const mod = n % 100;
  const form = mod >= 11 && mod <= 14 ? 'выпусков' :
    n % 10 === 1 ? 'выпуск' : n % 10 >= 2 && n % 10 <= 4 ? 'выпуска' : 'выпусков';
  return n + ' ' + form;
}

export function el(tag, text, cls) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}

const iconKeys = new Set(['sber','max','vk','alfa','tbank','avito','yandex-pay','mail']);
export function icon(group) {
  if (iconKeys.has(group.key)) {
    const img = el('img', undefined, 'tile');
    img.src = '/assets/group-' + group.key + '.png';
    img.alt = '';
    img.width = img.height = 48;
    return img;
  }
  const fallback = el('span', group.title.slice(0, 2).toUpperCase(), 'tile fallback');
  fallback.setAttribute('aria-hidden', 'true');
  return fallback;
}

// Only navigation destinations expected from this backend can become links.
export function confirmationURL(raw) {
  if (!raw) return null;
  try {
    const target = new URL(raw, location.href);
    if (target.origin === location.origin && target.pathname === '/order') return target.href;
    if (target.protocol === 'https:' && !target.username && !target.password &&
        (target.hostname === 'yookassa.ru' || target.hostname.endsWith('.yookassa.ru') ||
         target.hostname === 'yoomoney.ru' || target.hostname.endsWith('.yoomoney.ru'))) return target.href;
  } catch {}
  return null;
}

export function readSession(key) {
  try { return sessionStorage.getItem('returny.' + key) || ''; } catch { return ''; }
}
export function saveSession(key, value) {
  try {
    if (value) sessionStorage.setItem('returny.' + key, value);
    else sessionStorage.removeItem('returny.' + key);
  } catch {}
}
export async function copyCode(code, output) {
  try { await navigator.clipboard.writeText(code); output.textContent = 'Код скопирован.'; }
  catch { output.textContent = 'Выделите код и скопируйте его вручную.'; }
}

export function legalLinks(links) {
  const nav = byId('legal-links');
  nav.replaceChildren();
  for (const [key, label] of Object.entries({support:'Поддержка', terms:'Условия покупки', privacy:'Конфиденциальность'})) {
    const raw = links?.[key];
    if (!raw) continue;
    try {
      const url = new URL(raw);
      if (url.protocol !== 'https:' || url.username || url.password) continue;
      const link = el('a', label);
      link.href = url.href;
      nav.append(link);
    } catch {}
  }
  nav.hidden = !nav.childElementCount;
}

export function newOrderCode() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  if (!globalThis.crypto?.getRandomValues) throw new Error('Для защищённого заказа откройте сайт в обновлённом браузере.');
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-');
}

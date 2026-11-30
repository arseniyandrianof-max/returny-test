const CATALOG = [
  {key:"sber",title:"Сбер",aliases:"Сбербанк Sber Sberbank Онлайн Online",color:"#21A038",letter:"С",
   releases:[{id:"6769745089",title:"Семейный Онлайн"},{id:"6749261529",title:"Финансы Онлайн"},
     {id:"6742457200",title:"Активы Онлайн"},{id:"6636482626",title:"Бюджет Онлайн"},
     {id:"6478108541",title:"Умный Онлайн"},{id:"6473541769",title:"Учёт Онлайн"},
     {id:"6443619924",title:"СБОЛ · октябрь 2022"},{id:"1631810724",title:"СБОЛ · август 2022"},
     {id:"492224193",title:"СберБанк Онлайн"}]},
  {key:"tbank",title:"Т-Банк",aliases:"Тинькофф T-Bank Tinkoff",color:"#FFDD2D",letter:"Т",
   releases:[{id:"6760469916",title:"Drive Transit"},{id:"6748913132",title:"EasyCatch Sounder"},
     {id:"6743628763",title:"Freelance Case"},{id:"6451046063",title:"DocStorage"},
     {id:"455652438",title:"Тинькофф"}]},
  {key:"alfa",title:"Альфа-Банк",aliases:"Альфа Банк Alfa Bank",color:"#EF3124",letter:"А",
   releases:[{id:"6755534634",title:"Альфото"},{id:"6739035108",title:"Делим вместе"},
     {id:"353127685",title:"Альфа-Банк"}]},
  {key:"vk",title:"ВКонтакте",aliases:"VK ВК",color:"#0077FF",letter:"VK",
   releases:[{id:"564177498",title:"ВКонтакте"}]},
  {key:"max",title:"MAX",aliases:"Макс",color:"#FF4444",letter:"M",
   releases:[{id:"6739530834",title:"MAX"}]},
  {key:"sovcombank",title:"Совкомбанк",aliases:"Халва Sovcombank",color:"#E31E25",letter:"Х",
   releases:[{id:"1208055056",title:"Халва — Совкомбанк"}]},
  {key:"vtb",title:"ВТБ",aliases:"VTB",color:"#009FDF",letter:"В",
   releases:[{id:"472951966",title:"ВТБ Онлайн"}]},
  {key:"gazprombank",title:"Газпромбанк",aliases:"ГПБ",color:"#003399",letter:"Г",
   releases:[{id:"1406492297",title:"Телекард 2.0"}]},
  {key:"avito",title:"Авито",aliases:"Avito",color:"#00AAFF",letter:"A",
   releases:[{id:"417281773",title:"Авито"}]},
  {key:"yandex-pay",title:"Яндекс Пэй",aliases:"Яндекс Пей Yandex Pay",color:"#FC3F1D",letter:"Я",
   releases:[{id:"1634422317",title:"Яндекс Пэй"}]},
  {key:"mail",title:"Почта Mail",aliases:"Mail.ru",color:"#005FF9",letter:"@",
   releases:[{id:"511310430",title:"Почта Mail.ru"}]},
  {key:"kuper",title:"Купер",aliases:"Сбермаркет Kuper",color:"#21A038",letter:"К",
   releases:[{id:"6446631659",title:"Купер"}]}
];

let sessionToken = null;
let currentGroup = null;

const $ = id => document.getElementById(id);

async function api(path, body) {
  const opts = {method: body !== undefined ? 'POST' : 'GET',
    headers: {'Accept':'application/json'}, cache:'no-store', credentials:'omit'};
  if (sessionToken) opts.headers['Authorization'] = 'Bearer ' + sessionToken;
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 60000);
  opts.signal = controller.signal;
  let resp;
  try { resp = await fetch(path, opts); }
  catch { throw new Error('Сервер не ответил. Проверьте подключение.'); }
  finally { clearTimeout(timer); }
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || 'Ошибка. Попробуйте снова.');
  return data;
}

function goToStep(id) {
  document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
  $(id).classList.add('active');
  const steps = ['s-login','s-code','s-select','s-download','s-install'];
  const idx = steps.indexOf(id);
  document.querySelectorAll('.step-dot').forEach((dot, i) => {
    dot.classList.toggle('done', i < idx);
    dot.classList.toggle('active', i === idx);
  });
  window.scrollTo(0, 0);
}
window.goToStep = goToStep;

function showError(boxId, msg) {
  const box = $(boxId);
  box.textContent = msg;
  box.classList.add('visible');
}
function hideError(boxId) {
  $(boxId).classList.remove('visible');
}

function normalize(s) {
  return s.toLowerCase().replace(/ё/g, 'е');
}

function renderApps(query) {
  const list = $('app-list');
  list.innerHTML = '';
  const q = normalize(query.trim());
  const matches = CATALOG.filter(g => {
    const haystack = normalize([g.title, g.aliases, ...g.releases.map(r => r.title)].join(' '));
    return !q || haystack.includes(q);
  });
  if (!matches.length) {
    list.innerHTML = '<p style="color:var(--muted);text-align:center">Ничего не найдено</p>';
    return;
  }
  for (const group of matches) {
    const btn = document.createElement('button');
    btn.className = 'app-btn';
    btn.type = 'button';
    const count = group.releases.length;
    const form = count === 1 ? 'выпуск' : count < 5 ? 'выпуска' : 'выпусков';
    btn.innerHTML = `<span class="app-icon" style="background:${group.color}">${group.letter}</span>
      <span><strong>${group.title}</strong><br><span class="meta">${count} ${form}</span></span>`;
    btn.onclick = () => startProbe(group);
    list.appendChild(btn);
  }
}

async function startProbe(group) {
  currentGroup = group;
  $('probe-app-name').textContent = group.title + ' — ищем доступный выпуск…';
  goToStep('s-probe');
  hideError('select-error');

  for (const release of group.releases) {
    try {
      const result = await api('/api/online/probe', {id: release.id});
      if (result.available) {
        startDownload(group, release, result.version);
        return;
      }
    } catch (err) {
      if (err.message.includes('не доступен') || err.message.includes('недоступен') || err.message.includes('license') || err.message.includes('unavailable')) continue;
      showFail(group.title, err.message);
      return;
    }
  }
  showFail(group.title, 'Ни один из известных выпусков ' + group.title + ' не доступен для вашего аккаунта. Возможно, приложение не было скачано с этого Apple ID.');
}

async function startDownload(group, release, version) {
  $('dl-title').textContent = 'Загружаем ' + group.title;
  $('dl-status').textContent = release.title + (version ? ' · ' + version : '');
  $('dl-progress').style.width = '0%';
  $('dl-spinner').style.display = '';
  goToStep('s-download');

  let progress = 0;
  const timer = setInterval(() => {
    progress = Math.min(progress + 2, 90);
    $('dl-progress').style.width = progress + '%';
  }, 1000);

  try {
    const result = await api('/api/online/download', {id: release.id, title: release.title});
    clearInterval(timer);
    $('dl-progress').style.width = '100%';
    $('dl-spinner').style.display = 'none';

    const origin = location.origin;
    const manifestUrl = origin + '/api/online/manifest/' + result.download_token;
    const installUrl = 'itms-services://?action=download-manifest&url=' + encodeURIComponent(manifestUrl);

    $('install-title').textContent = group.title + ' готов';
    $('install-sub').textContent = release.title + (version ? ' · версия ' + version : '');
    $('install-btn').href = installUrl;
    goToStep('s-install');
  } catch (err) {
    clearInterval(timer);
    showFail(group.title, err.message);
  }
}

function showFail(title, reason) {
  $('fail-title').textContent = title + ' — не удалось';
  $('fail-reason').textContent = reason;
  goToStep('s-fail');
}

// --- Init ---
async function initSession() {
  try {
    const result = await api('/api/online/session', {});
    sessionToken = result.token;
  } catch (err) {
    showError('login-error', 'Не удалось запустить сервис: ' + err.message);
    $('login-btn').disabled = true;
  }
}

$('login-form').addEventListener('submit', async e => {
  e.preventDefault();
  hideError('login-error');
  const btn = $('login-btn');
  btn.disabled = true;
  btn.textContent = 'Входим…';
  try {
    if (!sessionToken) await initSession();
    const result = await api('/api/online/login', {
      account: $('apple-id').value.trim(),
      password: $('apple-pw').value
    });
    if (result.needs_code) {
      goToStep('s-code');
    } else {
      goToStep('s-select');
      renderApps('');
    }
  } catch (err) {
    showError('login-error', err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Войти';
  }
});

$('code-form').addEventListener('submit', async e => {
  e.preventDefault();
  hideError('code-error');
  const btn = $('code-btn');
  btn.disabled = true;
  btn.textContent = 'Проверяем…';
  try {
    const result = await api('/api/online/code', {code: $('verify-code').value.trim()});
    if (result.needs_code) {
      showError('code-error', 'Неверный код. Попробуйте ещё раз.');
    } else {
      goToStep('s-select');
      renderApps('');
    }
  } catch (err) {
    showError('code-error', err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Подтвердить';
  }
});

$('app-search').addEventListener('input', e => renderApps(e.target.value));

const params = new URLSearchParams(location.search);
const preselect = params.get('app');
if (preselect) {
  const match = CATALOG.find(g => g.key === preselect);
  if (match) {
    $('app-search').value = match.title;
  }
}

initSession();

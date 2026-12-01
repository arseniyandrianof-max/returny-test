const CATALOG = [
  {key:"sber",title:"Сбер",aliases:"Сбербанк Sber Sberbank Онлайн Online",icon:"/assets/icons/sber.png",top:true,
   releases:[{id:"6769745089",title:"Семейный Онлайн"},{id:"6749261529",title:"Финансы Онлайн"},
     {id:"6742457200",title:"Активы Онлайн"},{id:"6636482626",title:"Бюджет Онлайн"},
     {id:"6478108541",title:"Умный Онлайн"},{id:"6473541769",title:"Учёт Онлайн"},
     {id:"6443619924",title:"СБОЛ · октябрь 2022"},{id:"1631810724",title:"СБОЛ · август 2022"},
     {id:"492224193",title:"СберБанк Онлайн"}]},
  {key:"tbank",title:"Т-Банк",aliases:"Тинькофф T-Bank Tinkoff",icon:"/assets/icons/tbank.webp",top:true,
   releases:[{id:"6760469916",title:"Drive Transit"},{id:"6748913132",title:"EasyCatch Sounder"},
     {id:"6743628763",title:"Freelance Case"},{id:"6451046063",title:"DocStorage"},
     {id:"455652438",title:"Тинькофф"}]},
  {key:"alfa",title:"Альфа-Банк",aliases:"Альфа Банк Alfa Bank",icon:"/assets/icons/alfa.png",top:true,
   releases:[{id:"6755534634",title:"Альфото"},{id:"6739035108",title:"Делим вместе"},
     {id:"353127685",title:"Альфа-Банк"}]},
  {key:"vk",title:"ВКонтакте",aliases:"VK ВК",icon:"/assets/icons/vk.png",top:true,
   releases:[{id:"564177498",title:"ВКонтакте"}]},
  {key:"max",title:"MAX",aliases:"Макс MTS МТС",icon:"/assets/icons/max.png",top:true,
   releases:[{id:"6739530834",title:"MAX"}]},
  {key:"avito",title:"Авито",aliases:"Avito",icon:"/assets/icons/avito.png",top:true,
   releases:[{id:"417281773",title:"Авито"}]},
  {key:"yandex-pay",title:"Яндекс Пэй",aliases:"Яндекс Пей Yandex Pay",icon:"/assets/icons/yandex-pay.webp",top:true,
   releases:[{id:"1634422317",title:"Яндекс Пэй"}]},
  {key:"vtb",title:"ВТБ",aliases:"VTB",icon:"/assets/icons/vtb.jpg",top:true,
   releases:[{id:"472951966",title:"ВТБ Онлайн"}]},
  {key:"sovcombank",title:"Совкомбанк",aliases:"Халва Sovcombank",icon:"/assets/icons/sovcombank.png",top:true,
   releases:[{id:"1208055056",title:"Халва — Совкомбанк"}]},
  {key:"gazprombank",title:"Газпромбанк",aliases:"ГПБ",icon:"/assets/icons/gazprombank.png",top:true,
   releases:[{id:"1406492297",title:"Телекард 2.0"}]},
  {key:"mail",title:"Почта Mail",aliases:"Mail.ru",icon:"/assets/icons/mail.png",top:true,
   releases:[{id:"511310430",title:"Почта Mail.ru"}]},
  {key:"kuper",title:"Купер",aliases:"Сбермаркет Kuper",icon:"/assets/icons/kuper.png",top:true,
   releases:[{id:"6446631659",title:"Купер"}]},
  {key:"ok",title:"Одноклассники",aliases:"OK Одноклассники Odnoklassniki",icon:"/assets/icons/ok.png",
   releases:[{id:"398465498",title:"Одноклассники"}]},
  {key:"vk-video",title:"ВК Видео",aliases:"VK Video ВК Видео",icon:"/assets/icons/vk-video.png",
   releases:[{id:"6451255697",title:"ВК Видео"}]},
  {key:"vk-music",title:"VK Музыка",aliases:"ВК Музыка VK Music Boom",icon:"/assets/icons/vk-music.jpg",
   releases:[{id:"1620951213",title:"VK Музыка"}]},
  {key:"vk-messenger",title:"VK Мессенджер",aliases:"ВК Мессенджер VK Messenger",icon:"/assets/icons/vk-messenger.png",
   releases:[{id:"1304720183",title:"VK Мессенджер"}]},
  {key:"dzen",title:"Дзен",aliases:"Дзен Zen Yandex Zen",icon:"/assets/icons/dzen.jpg",
   releases:[{id:"1588584698",title:"Дзен"}]},
  {key:"yandex-music",title:"Яндекс Музыка",aliases:"Yandex Music Яндекс Музыка",icon:"/assets/icons/yandex-music.jpg",
   releases:[{id:"522797858",title:"Яндекс Музыка"}]},
  {key:"rutube",title:"Рутуб",aliases:"Rutube RUTUBE",icon:"/assets/icons/rutube.png",
   releases:[{id:"1049797596",title:"Рутуб"}]},
  {key:"okko",title:"Окко",aliases:"Okko",icon:"/assets/icons/okko.jpg",
   releases:[{id:"1105485221",title:"Окко"}]},
  {key:"wink",title:"Wink",aliases:"Винк Ростелеком",icon:"/assets/icons/wink.webp",
   releases:[{id:"1479274914",title:"Wink"}]},
  {key:"sberzvuk",title:"СберЗвук",aliases:"Звук Zvuk SberZvuk",icon:"/assets/icons/sberzvuk.webp",
   releases:[{id:"1182877840",title:"СберЗвук"}]},
  {key:"marusya",title:"Маруся",aliases:"Marusya VK Маруся",icon:"/assets/icons/marusya.jpg",
   releases:[{id:"1494801817",title:"Маруся"}]},
  {key:"oblako-mail",title:"Облако Mail",aliases:"Облако Mail.ru Cloud",icon:"/assets/icons/oblako-mail.png",
   releases:[{id:"465768498",title:"Облако Mail.ru"}]},
  {key:"dgis",title:"2ГИС",aliases:"2GIS Дубль ГИС DGis",icon:"/assets/icons/2gis.png",
   releases:[{id:"481627348",title:"2ГИС"}]},
  {key:"aeroflot",title:"Аэрофлот",aliases:"Aeroflot",icon:"/assets/icons/aeroflot.png",
   releases:[{id:"455285185",title:"Аэрофлот"}]},
  {key:"s7",title:"S7 Airlines",aliases:"S7 Сибирь",icon:"/assets/icons/s7.jpg",
   releases:[{id:"540014990",title:"S7 Airlines"}]},
  {key:"rzd",title:"РЖД",aliases:"RZD Железные дороги ЖД",icon:"/assets/icons/rzd.png",
   releases:[{id:"1163754386",title:"РЖД Пассажирам"}]},
  {key:"promsvyazbank",title:"Промсвязьбанк",aliases:"ПСБ PSB Promsvyazbank",icon:"/assets/icons/promsvyazbank.png",
   releases:[{id:"388523468",title:"Промсвязьбанк"}]},
  {key:"mkb",title:"МКБ",aliases:"Московский Кредитный Банк MKB",icon:"/assets/icons/mkb.png",
   releases:[{id:"897498917",title:"МКБ Онлайн"}]},
  {key:"rosselkhozbank",title:"Россельхозбанк",aliases:"РСХБ RSHB Россельхозбанк",icon:"/assets/icons/rosselkhozbank.jpg",
   releases:[{id:"603478826",title:"Россельхозбанк"}]},
  {key:"renaissance",title:"Ренессанс",aliases:"Ренессанс банк Renaissance",icon:"/assets/icons/renaissance.jpg",
   releases:[{id:"1252616434",title:"Ренессанс Кредит"}]},
  {key:"t-invest",title:"Т-Инвестиции",aliases:"Тинькофф Инвестиции T-Investments",icon:"/assets/icons/t-invest.png",
   releases:[{id:"1375567428",title:"Т-Инвестиции"}]},
  {key:"bks",title:"БКС",aliases:"БКС Инвестиции BCS",icon:"/assets/icons/bks.png",
   releases:[{id:"951379462",title:"БКС Мир инвестиций"}]},
  {key:"sber-business",title:"СберБизнес",aliases:"Сбер Бизнес SberBusiness",icon:"/assets/icons/sber-business.jpg",
   releases:[{id:"1227092102",title:"СберБизнес"}]},
  {key:"vtb-business",title:"ВТБ Бизнес",aliases:"VTB Business",icon:"/assets/icons/vtb-business.jpg",
   releases:[{id:"1142144723",title:"ВТБ Бизнес"}]},
  {key:"gazpromneft",title:"Газпромнефть",aliases:"ГПН AZS GPN",icon:"/assets/icons/gazpromneft.png",
   releases:[{id:"945498498",title:"АЗС Газпромнефть"}]},
  {key:"lukoil",title:"Лукойл",aliases:"Lukoil ЛУКОЙЛ",icon:"/assets/icons/lukoil.jpg",
   releases:[{id:"1081498268",title:"ЛУКОЙЛ"}]},
  {key:"sbermarket",title:"Сбермаркет",aliases:"СберМаркет Sbermarket Мегамаркет",icon:"/assets/icons/sbermarket.png",
   releases:[{id:"1116631498",title:"Сбермаркет"}]}
];

let showAll = false;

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
  const isSearch = q.length > 0;
  const matches = CATALOG.filter(g => {
    const haystack = normalize([g.title, g.aliases, ...g.releases.map(r => r.title)].join(' '));
    return !q || haystack.includes(q);
  });
  if (!matches.length) {
    list.innerHTML = '<p style="color:var(--muted);text-align:center">Ничего не найдено</p>';
    return;
  }
  const visible = isSearch || showAll ? matches : matches.filter(g => g.top);
  const hidden = isSearch || showAll ? 0 : matches.length - visible.length;
  for (const group of visible) {
    const btn = document.createElement('button');
    btn.className = 'app-btn';
    btn.type = 'button';
    const count = group.releases.length;
    const form = count === 1 ? 'выпуск' : count < 5 ? 'выпуска' : 'выпусков';
    const iconHtml = group.icon
      ? `<img class="app-icon" src="${group.icon}" alt="" width="44" height="44">`
      : `<span class="app-icon" style="background:${group.color || '#666'}">${group.letter || '?'}</span>`;
    btn.innerHTML = `${iconHtml}
      <span><strong>${group.title}</strong><br><span class="meta">${count} ${form}</span></span>`;
    btn.onclick = () => startProbe(group);
    list.appendChild(btn);
  }
  if (hidden > 0) {
    const more = document.createElement('button');
    more.className = 'btn btn-outline mt';
    more.type = 'button';
    more.textContent = `Ещё ${hidden} приложений`;
    more.onclick = () => { showAll = true; renderApps(query); };
    list.appendChild(more);
  }
}

async function startProbe(group) {
  currentGroup = group;
  goToStep('s-probe');
  hideError('select-error');
  const total = group.releases.length;

  for (let i = 0; i < total; i++) {
    const release = group.releases[i];
    $('probe-app-name').textContent = group.title + ' — проверяем ' + release.title + (total > 1 ? ' (' + (i + 1) + ' из ' + total + ')' : '') + '…';
    try {
      const result = await api('/api/online/probe', {id: release.id});
      if (result.available) {
        startDownload(group, release, result.version);
        return;
      }
    } catch (err) {
      const fatal = ['сети', 'подключение', 'не ответил', 'не завершилась'];
      if (fatal.some(s => err.message.includes(s))) {
        showFail(group.title, err.message);
        return;
      }
      continue;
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
      renderApps($('app-search').value);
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
      renderApps($('app-search').value);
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

$('btn-choose-other').addEventListener('click', () => {
  goToStep('s-select');
  renderApps($('app-search').value);
});
$('btn-restart').addEventListener('click', () => location.reload());
$('btn-back-to-list').addEventListener('click', () => {  goToStep('s-select');  renderApps($('app-search').value);});

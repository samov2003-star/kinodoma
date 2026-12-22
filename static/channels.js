/* Channels: the list by section, one channel's videos, search inside it, the user's own channels.
   Shared by the PC page and the phone page: Channels.init({el, play(x), toast}), Channels.open(cat), Channels.back() */
const Channels = (() => {
  const E = encodeURIComponent, esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const CN = {film: 'Фильмы', series: 'Сериалы', anime: 'Аниме', manga: 'Манга'};
  const css = document.createElement('style');css.textContent = `.chx .cc{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px}.chx .cc button.on{background:#7b4dff;border-color:#7b4dff;color:#fff}
.chx .cl{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}.chx .cl button{display:block;text-align:left;padding:12px 14px;min-height:58px;height:auto;white-space:normal;overflow-wrap:anywhere}
.chx small{display:block;opacity:.65;font-size:12px;margin-top:3px;font-weight:400}.chx .cf{display:flex;gap:8px;margin:12px 0;flex-wrap:wrap}.chx .cf input{flex:1;min-width:180px;min-height:44px;border-radius:12px;background:#18122b;color:#ece8ff;border:1px solid #3a2f5c;padding:0 14px;font:inherit;-webkit-appearance:none}body.phone .chx .cf input{min-height:52px;font-size:16px}
.chx .cv{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px;align-items:start}.chx .cv button{display:block;text-align:left;padding:0;border:0;background:none;height:auto;min-width:0;white-space:normal}
.chx .th{position:relative;aspect-ratio:16/9;border-radius:12px;background:#1b1430 center/cover no-repeat}.chx .th i{position:absolute;right:6px;bottom:6px;background:#000b;color:#fff;font-style:normal;font-size:12px;padding:2px 6px;border-radius:6px}
.chx .tt{margin-top:7px;font-size:14px;line-height:1.35;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}.chx .no{padding:26px 4px;opacity:.75}.chx h4{margin:6px 0 2px;font-size:19px;overflow-wrap:anywhere}
body.phone .chx .cl,body.phone .chx .cv{grid-template-columns:1fr 1fr}body.phone .chx .cl button{font-size:15px}@media(min-width:700px){body.phone .chx .cl,body.phone .chx .cv{grid-template-columns:repeat(3,1fr)}}`;document.head.appendChild(css);
  const api = async (u, b) => {try {return await (await fetch(u, b ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)} : {})).json()} catch (e) {return {error: 'нет связи с программой'}}};
  const dur = s => {const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = String(s % 60).padStart(2, '0');return s ? (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + x : ''};
  let A = {}, L = null, cat = 'film', cur = null, tok = 0;
  async function open(c, force) {
    if (c) cat = c;cur = null;const my = ++tok;if (!L || force) {if (!L) A.el.innerHTML = '<div class="chx"><div class="no">Загружаю список…</div></div>';const r = await api('/api/channels');if (my !== tok) return;L = Array.isArray(r) ? r : []}
    const l = L.map((x, i) => ({x, i})).filter(o => o.x.cat === cat);
    A.el.innerHTML = `<div class="chx"><div class="cc">${Object.keys(CN).map(k => `<button data-c="${k}" class="${k === cat ? 'on' : ''}">${CN[k]} · ${L.filter(x => x.cat === k).length}</button>`).join('')}</div>
      <div class="cl">${l.map(({x, i}) => `<button data-i="${i}">${esc(x.name)}<small>${x.site}${x.own ? ' · добавлен вами' : ''}</small></button>`).join('')}</div>
      <div class="cf"><input data-u type="text" placeholder="Ссылка на свой канал: YouTube, Rutube, Телеграм" aria-label="Ссылка на канал"><button data-add>+ Добавить в «${CN[cat]}»</button></div></div>`;
    A.el.querySelectorAll('[data-c]').forEach(b => {b.onclick = () => open(b.dataset.c)});A.el.querySelectorAll('[data-i]').forEach(b => {b.onclick = () => channel(L[+b.dataset.i])});
    const u = A.el.querySelector('[data-u]'), add = A.el.querySelector('[data-add]');
    add.onclick = async () => {if (!u.value.trim()) return u.focus();add.disabled = true;add.textContent = 'Проверяю канал…';const r = await api('/api/channels/add', {link: u.value, cat});
      if (r.error) {A.toast(r.error);add.disabled = false;add.textContent = `+ Добавить в «${CN[cat]}»`;return}A.toast('Добавлен: ' + r.name);if (!cur) open(cat, true);else L = null}}
  async function channel(c, q) {
    cur = c;const my = ++tok;
    A.el.innerHTML = `<div class="chx"><div class="cf" style="margin-top:0"><button data-b>← Все каналы</button>${c.own ? '<button data-del>Убрать канал</button>' : ''}</div><h4>${esc(c.name)}</h4>
      <div class="cf"><input data-q type="search" enterkeyhint="search" placeholder="Найти на этом канале" aria-label="Найти на этом канале" value="${esc(q || '')}"><button data-s>Найти</button></div><div data-v><div class="no">Смотрю, что есть на канале…</div></div></div>`;
    const $ = s => A.el.querySelector(s), go = () => channel(c, $('[data-q]').value.trim());
    $('[data-b]').onclick = () => open();$('[data-s]').onclick = go;$('[data-q]').onkeydown = e => {if (e.key === 'Enter') go()};
    if (c.own) $('[data-del]').onclick = async () => {await api('/api/channels/remove', {site: c.site, id: c.id});open(cat, true)};
    const r = await api(`/api/channel?site=${E(c.site)}&id=${E(c.id)}&q=${E(q || '')}`);if (my !== tok) return;
    const l = r.items || [];
    if (!l.length) {$('[data-v]').innerHTML = `<div class="no">${r.error ? 'Не открылось: ' + esc(r.error) : q ? 'На этом канале такого не нашлось' : 'Открытых видео сейчас нет'}</div>`;return}
    $('[data-v]').innerHTML = `<div class="cv">${l.map((x, i) => `<button data-p="${i}"><div class="th">${x.duration ? `<i>${dur(x.duration)}</i>` : ''}</div><div class="tt">${esc(x.title)}</div></button>`).join('')}</div>`;
    A.el.querySelectorAll('[data-p]').forEach(b => {const x = l[+b.dataset.p];if (x.thumb) b.firstChild.style.backgroundImage = `url("${x.thumb.replace(/["\\\n]/g, '')}")`;b.onclick = () => A.play(x)})}
  return {init(a) {A = a}, open, back() {if (!cur) return false;open();return true}}
})();

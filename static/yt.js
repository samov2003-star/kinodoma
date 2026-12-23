/* The "YouTube and links" tab: search for videos, search for channels, a link from any site. Shared by the PC page and the phone page:
   Yt.init({el, toast, play(x), said(r), phone, link(url|null)}), Yt.open(), Yt.back(). On the PC `link` shows the page's own link panel. */
const Yt = (() => {
  const E = encodeURIComponent, esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const css = document.createElement('style');css.textContent = `.ytx button{height:auto}.ytx .sg3{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:12px}.ytx .sg3 button,.ytx .fl button{white-space:normal;line-height:1.2}
.ytx button.on{background:#7b4dff;border-color:#7b4dff;color:#fff;font-weight:600}.ytx .sf{display:flex;gap:8px;margin-bottom:10px}.ytx .sf input,.ytx textarea{flex:1;min-width:0;width:100%;min-height:46px;border-radius:12px;background:#18122b;color:#ece8ff;border:1px solid #3a2f5c;padding:0 14px;font:inherit;-webkit-appearance:none}
.ytx textarea{padding:12px 14px;min-height:92px;resize:vertical;display:block}.ytx .fl{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:12px}.ytx .fl button{padding:8px 14px;min-height:0}.ytx select{min-height:40px;border-radius:12px;background:#18122b;color:#ece8ff;border:1px solid #3a2f5c;padding:0 10px;font:inherit}
.ytx .no{padding:24px 4px;opacity:.75}.ytx h4{margin:4px 0 12px;font-size:20px;overflow-wrap:anywhere}.ytx .vl{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:18px 14px}.ytx .vi{min-width:0;display:flex;flex-direction:column}
.ytx .th{position:relative;aspect-ratio:16/9;border-radius:12px;background:#1b1430 center/cover no-repeat;cursor:pointer}.ytx .th i{position:absolute;right:6px;bottom:6px;background:#000c;color:#fff;font-style:normal;font-size:12px;padding:2px 6px;border-radius:6px}.ytx .vi.sel .th{outline:3px solid #7b4dff}
.ytx .tt{margin-top:7px;font-size:14px;line-height:1.35;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.ytx .wh{background:none;border:0;padding:3px 0;min-height:0;font-size:13px;opacity:.7;text-align:left;align-self:flex-start;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ytx .ac{display:flex;gap:6px;margin-top:auto;padding-top:6px}.ytx .ac button{padding:8px 10px;min-height:0}.ytx .ac .d{flex:1}.ytx .cl{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}.ytx .cl button{display:flex;gap:12px;align-items:center;text-align:left;padding:10px;white-space:normal;min-width:0}
.ytx .cl b{display:block;font-weight:600;overflow-wrap:anywhere}.ytx .cl small{display:block;opacity:.65;font-size:12px;margin-top:3px;overflow-wrap:anywhere}.ytx .th img,.ytx .av img{width:100%;height:100%;object-fit:cover;border-radius:inherit;display:block}.ytx .av{width:52px;height:52px;border-radius:50%;background:#1b1430 center/cover;flex:none}.ytx .mr{width:100%;margin-top:16px}
.ytx .bar2{position:sticky;bottom:10px;z-index:5;display:flex;gap:8px;margin-top:14px;background:#18122bf2;border:1px solid #7b4dff;border-radius:14px;padding:10px}.ytx .bar2 button{flex:1}.ytx .bar2 [data-un]{flex:none}.ytx .go{background:linear-gradient(135deg,#ff3dce,#8b5cff 55%,#4062ff);border:0;color:#fff;font-weight:700}
body.phone .ytx .vl{grid-template-columns:1fr 1fr;gap:18px 12px}body.phone .ytx .cl{grid-template-columns:1fr}body.phone .ytx .sf input,body.phone .ytx select{min-height:52px;font-size:16px}body.phone .ytx .sg3 button{padding:0 6px;font-size:15px;min-height:54px}body.phone .ytx .fl button{min-height:46px;font-size:15px}
body.phone .ytx .ac button{min-height:46px;font-size:15px;padding:0 10px}body.phone .ytx .bar2 button{min-height:52px;font-size:16px}@media(min-width:700px){body.phone .ytx .vl{grid-template-columns:repeat(3,1fr)}body.phone .ytx .cl{grid-template-columns:1fr 1fr}}`;document.head.appendChild(css);
  const api = async (u, b) => {try {return await (await fetch(u, b ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)} : {})).json()} catch (e) {return {error: 'нет связи с программой'}}};
  const dur = s => {const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = String(Math.floor(s % 60)).padStart(2, '0');return s ? (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + x : ''};
  const num = n => n >= 1e6 ? (n / 1e6).toFixed(1).replace('.0', '').replace('.', ',') + ' млн' : n >= 1000 ? Math.round(n / 1000) + ' тыс.' : String(n);
  const store = (k, v) => {try {if (v === undefined) return JSON.parse(localStorage.getItem(k));localStorage.setItem(k, JSON.stringify(v))} catch (e) {return null}};
  const LEN = [['', 'Любой длины'], ['short', 'Короткие'], ['mid', '4–20 минут'], ['long', 'Длинные']], TABS = [['videos', 'Видео'], ['shorts', 'Shorts'], ['streams', 'Эфиры'], ['playlists', 'Плейлисты']];
  let A = {}, mode = 'video', q = '', len = '', stack = [], view = null, tok = 0, sel = new Map(), qual = null;
  const quals = () => A.phone ? [['1080', '1080p'], ['720', '720p'], ['480', '480p'], ['audio', 'Только звук']] : [['best', 'Лучшее качество'], ['1080', '1080p'], ['720', '720p'], ['480', '480p'], ['audio', 'Только звук (MP3)']];
  const opts = sub => qual === 'audio' ? {mode: 'audio', ...sub} : {mode: 'video', quality: qual, ...sub};
  const $ = s => A.el.querySelector(s), $$ = s => A.el.querySelectorAll(s), bg = (e, u) => {if (!u) return;const i = new Image();i.referrerPolicy = 'no-referrer';i.loading = 'lazy';i.alt = '';let n = 0;i.onerror = () => {if (n++) return i.remove();setTimeout(() => {i.src = u + (u.includes('?') ? '&' : '?') + 'r=1'}, 1500)};i.src = u;e.prepend(i)};
  const urls = s => s.split(/\s+/).filter(x => /^https?:\/\/\S+\.\S/i.test(x));

  /* a YouTube channel or playlist in the link -> what to open; anything else -> null */
  function ytPlace(u) {
    let m = /[?&]list=((?:PL|UU|FL|OL)[\w-]+)/.exec(u);if (/youtube\.com|youtu\.be/.test(u) && m && !/[?&]v=|youtu\.be\/[\w-]{11}/.test(u)) return {id: m[1], list: true};
    m = /youtube\.com\/(?:channel\/(UC[\w-]{22})|(@[^/?#\s]+)|((?:c|user)\/[^/?#\s]+))/.exec(u);return m ? {id: m[1] || decodeURIComponent(m[2] || m[3])} : null}

  function frame(body) {
    const link = mode === 'link';
    A.el.innerHTML = `<div class="ytx"><div class="sg3">${[['video', 'Видео на YouTube'], ['channel', 'Каналы YouTube'], ['link', A.phone ? 'По ссылке' : 'Ссылка с любого сайта']].map(([k, t]) => `<button data-m="${k}" class="${k === mode ? 'on' : ''}">${t}</button>`).join('')}</div>
      ${link ? '' : `<div class="sf"><input data-q type="search" enterkeyhint="search" autocomplete="off" placeholder="${mode === 'channel' ? 'Название канала' : 'Что найти на YouTube'}" aria-label="Поиск на YouTube" value="${esc(q)}"><button data-s>Найти</button></div>`}${body || ''}</div>`;
    $$('[data-m]').forEach(b => {b.onclick = () => {mode = b.dataset.m;stack = [];view = null;open()}});
    if (A.link) A.link(link ? '' : null);
    if (link) return;
    const go = () => {const s = $('[data-q]').value.trim(), l = urls(s);if (!s) return $('[data-q]').focus();
      if (l.length) return byLink(l.join('\n'));q = s;stack = [];search()};
    $('[data-s]').onclick = go;$('[data-q]').onkeydown = e => {if (e.key === 'Enter') {go();e.target.blur()}}}

  const qualHtml = () => `<select data-ql aria-label="Качество">${quals().map(([k, t]) => `<option value="${k}"${k === qual ? ' selected' : ''}>${t}</option>`).join('')}</select>`;
  const bindQual = () => {const s = $('[data-ql]');if (s) s.onchange = () => {qual = s.value;store('ytQ', qual)}};

  function open() {
    if (view) return view();
    if (mode === 'link') return A.link ? frame() : linkBox('');
    if (q) return search();
    const rec = store('ytCh') || [];
    frame(mode === 'channel' && rec.length ? `<div class="no" style="padding:6px 4px 12px">Вы недавно открывали</div><div class="cl">${rec.map(chan).join('')}</div>` :
      `<div class="no">${mode === 'channel' ? 'Напишите название канала. Внутри будут все его видео, Shorts, эфиры и плейлисты — можно скачать одно или сразу несколько.' : 'Напишите, что найти. Скачать можно любое видео кнопкой ⬇ под ним. Ссылку тоже можно вставить сюда.'}</div>`);
    bindChans(rec)}

  const chan = (c, i) => `<button data-c="${i}"><span class="av"></span><span style="min-width:0"><b>${esc(c.name)}</b><small>${[c.subs ? num(c.subs) + ' подписчиков' : '', c.handle].filter(Boolean).map(esc).join(' · ')}</small></span></button>`;
  function bindChans(l) {$$('[data-c]').forEach(b => {const c = l[+b.dataset.c];bg(b.firstChild, c.thumb);b.onclick = () => push(() => channel(c))})}
  function push(f) {stack.push([view, window.scrollY]);sel.clear();view = f;f();window.scrollTo(0, 0)}

  async function search(n = 40) {
    const my = ++tok, ch = mode === 'channel', again = n > 40;view = () => search(n);if (!again) sel.clear();
    if (!again) frame('<div class="no">Ищу на YouTube…</div>');
    const r = await api(`/api/yt?q=${E(q)}&kind=${ch ? 'channel' : 'video'}&len=${ch ? '' : len}&n=${n}`);if (my !== tok) return;
    const l = r.items || [];
    const fl = `<div class="fl">${LEN.map(([k, t]) => `<button data-l="${k}" class="${k === len ? 'on' : ''}">${t}</button>`).join('')}</div>`;
    frame((ch ? '' : fl) + (!l.length ? `<div class="no">${r.error ? 'YouTube не ответил: ' + esc(r.error) : 'Ничего не нашлось'}</div>` : ch ? `<div class="cl">${l.map(chan).join('')}</div>${more(r)}` : list(l, r)));
    $$('[data-l]').forEach(b => {b.onclick = () => {len = b.dataset.l;search()}});
    if (ch) bindChans(l);else bindList(l);bindMore(() => search(n + 40))}

  async function channel(c, tab = 'videos', cq = '', n = 40) {
    const my = ++tok, again = n > 40;view = () => channel(c, tab, cq, n);if (!again) sel.clear();
    const head = `<div class="fl"><button data-b>← Назад</button></div><h4>${esc(c.name || 'Канал')}</h4>` + (c.list ? '' : `<div class="fl">${TABS.map(([k, t]) => `<button data-t="${k}" class="${k === tab && !cq ? 'on' : ''}">${t}</button>`).join('')}</div>
      <div class="sf"><input data-cq type="search" enterkeyhint="search" placeholder="Найти на этом канале" aria-label="Найти на этом канале" value="${esc(cq)}"><button data-cs>Найти</button></div>`);
    const draw = b => {frame(head + b);$('[data-b]').onclick = back;$$('[data-t]').forEach(x => {x.onclick = () => channel(c, x.dataset.t)});
      const i = $('[data-cq]'), go = () => channel(c, tab, i.value.trim());if (i) {$('[data-cs]').onclick = go;i.onkeydown = e => {if (e.key === 'Enter') go()}}};
    if (!again) draw('<div class="no">Смотрю, что там есть…</div>');
    const r = await api(`/api/yt/open?id=${E(c.id)}&tab=${tab}&q=${E(cq)}&n=${n}`);if (my !== tok) return;
    if (r.name && !c.name) return c.name = r.name, channel(c, tab, cq, n);
    const l = r.items || [];
    if (!c.list && c.name && !r.error) store('ytCh', [{id: c.id, name: c.name, handle: c.handle || '', thumb: c.thumb || '', subs: c.subs || 0}, ...(store('ytCh') || []).filter(x => x.id !== c.id)].slice(0, 12));
    if (l.length && l[0].list) {
      draw(`<div class="vl">${l.map((x, i) => `<div class="vi"><div class="th" data-pl="${i}"></div><div class="tt">${esc(x.title)}</div><div class="ac"><button class="d" data-pl="${i}">Открыть</button></div></div>`).join('')}</div>${more(r)}`);
      $$('[data-pl]').forEach(b => {const x = l[+b.dataset.pl];if (b.className === 'th') bg(b, x.thumb);b.onclick = () => push(() => channel({id: x.list, name: x.title, list: true, sub: c.name}))})}
    else {draw(l.length ? list(l, r) : `<div class="no">${r.error ? 'Не открылось: ' + esc(r.error) : cq ? 'На этом канале такого не нашлось' : 'Здесь пусто'}</div>`);bindList(l, c.name)}
    bindMore(() => channel(c, tab, cq, n + 40))}

  const more = r => r.more ? '<button class="mr" data-more>Показать ещё</button>' : '';
  const bindMore = f => {const b = $('[data-more]');if (b) b.onclick = () => {b.disabled = true;b.textContent = 'Загружаю…';f()}};
  const list = (l, r) => `<div class="fl"><span>Качество</span>${qualHtml()}<button data-all>Выбрать все (${l.length})</button></div><div class="vl">${l.map((x, i) => `<div class="vi" data-v="${i}"><div class="th" title="Смотреть">${x.duration ? `<i>${dur(x.duration)}</i>` : ''}</div><div class="tt" title="${esc(x.title)}">${esc(x.title)}</div>
      ${x.channel ? `<button class="wh" data-w>${esc(x.channel)}</button>` : ''}<div class="ac"><button class="d" aria-label="Скачать">⬇ Скачать</button><button class="k" aria-label="Выбрать" aria-pressed="false">☐</button></div></div>`).join('')}</div>${more(r)}<div data-bar></div>`;
  function bindList(l, sub) {
    bindQual();
    const mark = () => {$$('[data-v]').forEach(b => {const on = sel.has(l[+b.dataset.v].url), k = b.querySelector('.k');b.classList.toggle('sel', on);k.textContent = on ? '☑' : '☐';k.setAttribute('aria-pressed', on)});
      const all = $('[data-all]');if (all) all.textContent = l.every(x => sel.has(x.url)) ? 'Снять выбор' : `Выбрать все (${l.length})`;
      const bar = $('[data-bar]');if (!bar) return;bar.innerHTML = sel.size ? `<div class="bar2"><button data-un>✕</button><button class="go" data-go>⬇ Скачать выбранные (${sel.size})</button></div>` : '';
      if (sel.size) {bar.style.cssText = 'position:sticky;bottom:10px;z-index:5';$('[data-un]').onclick = () => {sel.clear();mark()};$('[data-go]').onclick = async () => {const it = [...sel.values()];sel.clear();mark();await load(it, it.length > 1 && sub ? {subdir: sub} : {})}}else bar.style.cssText = ''};
    $$('[data-v]').forEach(b => {const x = l[+b.dataset.v];bg(b.firstChild, x.thumb);b.firstChild.onclick = () => A.play(x);b.querySelector('.d').onclick = () => load([x]);
      b.querySelector('.k').onclick = () => {sel.has(x.url) ? sel.delete(x.url) : sel.set(x.url, x);mark()};
      const w = b.querySelector('[data-w]');if (w) w.onclick = () => {if (x.cid) push(() => channel({id: x.cid, name: x.channel}))}});
    const all = $('[data-all]');if (all) all.onclick = () => {const on = l.every(x => sel.has(x.url));l.forEach(x => on ? sel.delete(x.url) : sel.set(x.url, x));mark()};
    mark()}
  async function load(items, sub) {
    const r = await api('/api/download', {opts: opts(A.phone ? {} : sub), items: items.map(x => ({url: x.url, title: x.title || '', thumb: x.thumb || ''}))});A.said(r, items)}

  /* ---- a link from any site ---- */
  function byLink(text) {
    const l = urls(text), p = l.length === 1 && ytPlace(l[0]);
    if (p) {if (mode === 'link') mode = p.list ? 'video' : 'channel';return push(() => channel({id: p.id, name: '', list: p.list}))}
    mode = 'link';stack = [];view = null;
    if (A.link) {frame();return A.link(l.join('\n'))}
    linkBox(l.join('\n'));look()}
  function linkBox(text) {
    frame(`<textarea data-u placeholder="Вставьте ссылку на видео. Можно несколько — каждая с новой строки" aria-label="Ссылка" autocapitalize="off" spellcheck="false">${esc(text)}</textarea>
      <div class="fl" style="margin-top:10px">${window.Android && Android.clip ? '<button data-paste>Вставить</button>' : ''}${qualHtml()}<button class="go" data-look style="flex:1">Найти видео</button></div>
      <div data-r><div class="no">Подходят YouTube, VK Видео, Rutube, Одноклассники, TikTok, X и сотни других сайтов. Закрытые видео, где нужен вход, скачать нельзя.</div></div>`);
    bindQual();$('[data-look]').onclick = look;
    const p = $('[data-paste]');if (p) p.onclick = () => {const t = Android.clip() || '', l = urls(t);if (!l.length) return A.toast('В буфере нет ссылки — сначала скопируйте её');$('[data-u]').value = l.join('\n');look()}}
  async function look() {
    const l = urls($('[data-u]').value), box = $('[data-r]'), my = ++tok;if (!l.length) return A.toast('Вставьте ссылку: она начинается с https://');
    if (l.length === 1 && ytPlace(l[0])) return byLink(l[0]);
    if (l.length > 1) {box.innerHTML = `<button class="go" style="width:100%" data-many>⬇ Скачать все ссылки (${l.length})</button>`;$('[data-many]').onclick = () => {load(l.map(url => ({url})));$('[data-u]').value = '';box.innerHTML = ''};return}
    box.innerHTML = '<div class="no">Смотрю ссылку…</div>';const r = await api('/api/analyze', {url: l[0]});if (my !== tok || !$('[data-r]')) return;
    if (r.kind === 'video') {const x = {url: l[0], title: r.title, thumb: r.thumb, duration: r.duration || 0, channel: r.uploader || '', site: r.site};
      $('[data-r]').innerHTML = `<div class="vi"><div class="th" style="max-width:420px">${x.duration ? `<i>${dur(x.duration)}</i>` : ''}</div><div class="tt" style="font-size:16px">${esc(x.title)}</div><small style="opacity:.7;margin-top:4px">${[x.site, x.channel, r.heights && r.heights.length ? 'до ' + r.heights[0] + 'p' : ''].filter(Boolean).map(esc).join(' · ')}</small>
        <div class="ac"><button class="d go" data-dl>⬇ Скачать</button><button data-pv>▶ Смотреть</button></div></div>`;
      bg($('[data-r] .th'), x.thumb);$('[data-r] .th').onclick = $('[data-pv]').onclick = () => A.play(x);$('[data-dl]').onclick = () => load([x]);return}
    if (r.kind === 'playlist' && (r.entries || []).length) {const es = r.entries.filter(e => e.url).slice(0, 200).map(e => ({url: e.url, title: e.title, duration: e.duration || 0}));
      $('[data-r]').innerHTML = `<h4>${esc(r.title)}</h4><button class="go" style="width:100%;margin-bottom:12px" data-many>⬇ Скачать все (${es.length})</button>${es.map((e, i) => `<div style="display:flex;gap:10px;align-items:center;margin-bottom:8px"><span style="flex:1;min-width:0;overflow-wrap:anywhere">${esc(e.title)} <small style="opacity:.65">${dur(e.duration)}</small></span><button data-e="${i}" aria-label="Скачать">⬇</button></div>`).join('')}`;
      $('[data-many]').onclick = () => {if (es.length < 6 || confirm(`Скачать ${es.length} видео?`)) load(es)};$$('[data-e]').forEach(b => {b.onclick = () => load([es[+b.dataset.e]])});return}
    $('[data-r]').innerHTML = `<div class="no">${esc(r.error || 'Видео по этой ссылке не нашлось')}</div>`}

  function back() {
    if (!stack.length) return false;
    tok++;sel.clear();const [f, y] = stack.pop();view = f;Promise.resolve(f ? f() : open()).then(() => window.scrollTo(0, y));return true}
  return {init(a) {A = a;qual = store('ytQ');if (!quals().some(x => x[0] === qual)) qual = a.phone ? '720' : 'best'}, open, back, byLink}
})();

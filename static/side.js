/* Side panel of the player (hidden behind the ⚙ button) and subtitles — shared by the PC page and the phone page.
   The page gives an adapter: Side.init({video, box, btn, ctx(), setAudio, pickSource, pickDub, setQuality, download, web, toast})
   ctx() describes what is playing: {id, imdb, title, year, s, e, runtime, page, al, audio, sources, src, dubs, dub,
   heights, height, base (seconds to add to subtitle times), total (length of the whole film), canDl} */
const Side = (() => {
  const AL = [['ru', 'Русский'], ['en', 'English'], ['orig', 'Оригинал']], SL = [['', 'Нет'], ['ru', 'Рус'], ['en', 'Англ']];
  const LN = {en: 'английский', ru: 'русский', fr: 'французский', de: 'немецкий', it: 'итальянский', es: 'испанский', ja: 'японский', ko: 'корейский',
    zh: 'китайский', hi: 'хинди', tr: 'турецкий', pl: 'польский', uk: 'украинский', cs: 'чешский', sv: 'шведский', da: 'датский', no: 'норвежский',
    fi: 'финский', nl: 'нидерландский', pt: 'португальский', fa: 'персидский', ar: 'арабский', th: 'тайский', he: 'иврит'};
  const get = (k, d) => {try {return localStorage.getItem(k) ?? d} catch (e) {return d}}, put = (k, v) => {try {localStorage.setItem(k, v)} catch (e) {}};
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  let A = null, v = null, el = null, on = false, sub = get('subl', ''), size = get('subsize', '1'), rate = 1, busy = '';
  let S = {key: '', list: null, i: {ru: 0, en: 0}, shift: 0, track: null, state: ''}, sleepT = 0, sleepAt = 0, sleepEnd = false;

  const css = document.createElement('style');
  css.textContent = `
  #side{position:absolute;top:0;right:0;bottom:0;width:min(360px,88%);z-index:12;overflow:auto;overscroll-behavior:contain;padding:14px 16px 20px;text-align:left;
    background:rgba(13,10,23,.95);border-left:1px solid var(--line2);transform:translateX(105%);visibility:hidden;transition:transform .22s,visibility .22s;color:#ece8ff}
  #side.on{transform:none;visibility:visible}
  #side h5{margin:16px 0 7px;font:400 12px var(--mono);letter-spacing:.12em;text-transform:uppercase;color:#a59bcb}
  #side .hd{display:flex;align-items:center;justify-content:space-between;font-weight:700;font-size:16px}
  .sgm{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:6px;min-width:0}
  #side{scrollbar-width:thin;scrollbar-color:#3a2f66 transparent}
  .sgm button,#side .o,#side .x{min-height:40px;padding:4px 8px;border-radius:10px;border:1px solid var(--line2);background:#18122b;color:#ece8ff;font-size:14px;cursor:pointer}
  .sgm button.on,#side .o.on{border-color:#2fe6d3;color:#2fe6d3;font-weight:700}
  .sgm button.wait{opacity:.6}
  #side .o{display:block;width:100%;text-align:left;margin-bottom:6px;padding:8px 12px;line-height:1.3;overflow-wrap:anywhere}
  #side .o small,#side .n{display:block;color:#a59bcb;font-size:12.5px;font-weight:400}
  #side .n{margin-top:6px}
  #side .x{min-width:44px}
  #side select{width:100%;min-height:42px;border-radius:10px;background:#18122b;color:#ece8ff;border:1px solid var(--line2);padding:0 10px;font-size:14px}
  body.phone #side{padding-top:calc(14px + var(--st,0px));font-size:16px} body.phone .sgm button,body.phone #side .o,body.phone #side .x{min-height:50px;font-size:16px}
  .lng{display:grid;gap:10px;margin-top:14px}.lng .r{display:grid;grid-template-columns:92px minmax(0,1fr);align-items:center;gap:10px}.lng .r>span{color:#a59bcb;font-size:14px}
  @media(max-width:560px){.lng .r{grid-template-columns:minmax(0,1fr);gap:6px}.sgm button{padding:4px 2px}body.phone .sgm button{font-size:15px}}`;
  document.head.appendChild(css);
  const cue = document.createElement('style');document.head.appendChild(cue);
  const cueCss = () => {cue.textContent = `video::cue{font-size:${size}em;background:rgba(0,0,0,.62);color:#fff;line-height:1.3}`};cueCss();

  /* ---- subtitles ---- */
  const keyOf = c => c ? [c.id, c.s || '', c.e || '', c.page || ''].join('|') : '';
  function dropTrack() {if (S.track) {S.track.track.mode = 'disabled';S.track.remove();S.track = null}}
  async function load() {               // the list for what is playing now
    const c = A.ctx();if (!c) return;const key = keyOf(c);
    if (S.key === key && (S.list || S.state === 'load')) return;
    dropTrack();S = {key, list: null, i: {ru: 0, en: 0}, shift: +get('shift:' + key, 0), track: null, state: 'load'};draw();
    const d = Math.round(c.total || (isFinite(v.duration) ? v.duration : 0) || 0);
    const p = new URLSearchParams({imdb: c.imdb || '', title: c.imdb ? '' : c.title || '', year: c.year || '', s: c.e ? c.s || 1 : '', e: c.e || '', d, runtime: c.runtime || '', page: c.page || ''});
    let r = null;try {r = c.local ? {ru: [{src: '/sub.vtt?f=' + encodeURIComponent(c.local), label: 'Рядом с видео', site: true}], en: []} : await (await fetch('/api/subs?' + p)).json()} catch (e) {}
    if (S.key !== key) return;
    S.list = r && !r.error ? r : {ru: [], en: []};S.state = '';show()}
  const lg = () => sub && (A.ctx() || {}).local ? 'ru' : sub;        // a downloaded file has one .srt
  const cur = () => sub && S.list && (S.list[lg()] || [])[S.i[lg()]];
  async function show() {               // puts the chosen file on the video
    dropTrack();draw();const x = cur(), key = S.key;if (!x) {if (sub && S.list && !S.said) {S.said = 1;A.toast((sub === 'ru' ? 'Русских' : 'Английских') + ' субтитров к этому видео не нашлось')}return}
    const t = document.createElement('track');t.kind = 'subtitles';t.label = sub === 'ru' ? 'Русские' : 'English';t.srclang = sub;
    t.src = x.src;S.track = t;S.base = (A.ctx() || {}).base || 0;
    t.onload = () => {if (S.track === t && S.key === key) {move(S.base + S.shift);place()}};
    v.appendChild(t);t.track.mode = 'showing'}
  function move(d) {if (!S.track || !S.track.track.cues || !d) return;for (const c of [...S.track.track.cues]) {
    if (d > 0) {c.endTime += d;c.startTime += d} else {c.startTime = Math.max(0, c.startTime + d);c.endTime = Math.max(0, c.endTime + d)}}}
  function place() {if (A.line && S.track && S.track.track.cues) for (const c of S.track.track.cues) c.line = A.line}
  function setSub(l) {sub = l;put('subl', l);S.said = 0;if (!l) {dropTrack();return draw()}
    if (A.ctx() && v.readyState > 0 && S.key === keyOf(A.ctx()) && S.list) show();else if (A.ctx() && v.readyState > 0) load();draw()}
  function shift(d) {S.shift = Math.round((S.shift + d) * 100) / 100;put('shift:' + S.key, S.shift);if (S.shift < 0 || d < 0) show();else move(d);draw()}

  /* ---- sleep timer ---- */
  function sleep(m) {clearTimeout(sleepT);sleepEnd = m === 'end';sleepAt = 0;if (m > 0) {sleepAt = Date.now() + m * 60000;sleepT = setTimeout(() => {v.pause();sleepAt = 0;A.toast('Таймер сна: видео остановлено');draw()}, m * 60000)}
    A.toast(m === 'end' ? 'Остановлюсь после этой серии' : m > 0 ? `Остановлю видео через ${m} мин` : 'Таймер сна выключен');draw()}

  /* ---- drawing ---- */
  const seg = (name, items, val) => `<div class="sgm" data-g="${name}">${items.map(([k, t]) => `<button data-v="${k}" class="${String(k) === String(val) ? 'on' : ''} ${busy === name + k ? 'wait' : ''}">${esc(t)}</button>`).join('')}</div>`;
  /* 1080, 816, 720, 544… -> the usual ones, at most four */
  const hs = h => {const u = h.filter(x => [2160, 1440, 1080, 720, 480, 360, 240].includes(x));return (u.length > 1 ? u : h).slice(0, 4)};
  const origName = c => c && c.olang && LN[c.olang] ? 'Оригинал — ' + LN[c.olang] : '';
  /* the two rows for the film card / under the player */
  function rows(c) {return `<div class="lng">${c.audio === false ? '' : `<div class="r"><span>Озвучка</span>${seg('al', AL, c.al || 'ru')}</div>`}
    <div class="r"><span>Субтитры</span>${seg('sub', SL, sub)}</div></div>`}
  function bind(root) {root.querySelectorAll('.sgm button').forEach(b => b.onclick = e => {e.stopPropagation();const g = b.parentNode.dataset.g, k = b.dataset.v;
    if (g === 'al') A.setAudio(k);else if (g === 'sub') setSub(k);else if (g === 'rate') {rate = +k;v.playbackRate = rate;draw()}
    else if (g === 'size') {size = k;put('subsize', k);cueCss();draw()} else if (g === 'sleep') sleep(k === 'end' ? k : +k);else if (g === 'q') A.setQuality(+k)})}
  function draw() {if (A && A.rows) A.rows();if (!on || !el) return;const c = A.ctx() || {}, top = el.scrollTop, L = S.list;
    const list = L && sub ? L[lg()] || [] : [], x = cur();
    const src = (c.sources || []).map((s, i) => `<button class="o ${i === c.src ? 'on' : ''}" data-src="${i}">${esc(s.label)}<small>${esc(s.sub)}</small></button>`).join('');
    el.innerHTML = `<div class="hd"><span>Настройки видео</span><button class="x" data-x="close" aria-label="Закрыть">✕</button></div>`
      + (c.dubs && c.dubs.length ? `<h5>Озвучка</h5><select data-x="dub">${c.dubs.map((d, i) => `<option value="${i}" ${i === c.dub ? 'selected' : ''}>${esc(d)}</option>`).join('')}</select>` : '')
      + (c.audio === false ? '' : `<h5>${c.dubs && c.dubs.length ? 'Язык' : 'Озвучка'}</h5>${seg('al', AL, c.al || 'ru')}${origName(c) ? `<div class="n">${esc(origName(c))}</div>` : ''}`)
      + `<h5>Субтитры</h5>${c.local && !c.localSub ? '<div class="n">К этому файлу субтитров нет</div>' : seg('sub', c.local ? [['', 'Нет'], ['ru', 'Есть']] : SL, lg())}`
      + (sub && S.state === 'load' ? '<div class="n">Ищу субтитры…</div>' : '')
      + (sub && L && !list.length ? '<div class="n">Для этого видео не нашлись</div>' : '')
      + (x ? `${list.length > 1 ? `<select data-x="subf" style="margin-top:8px">${list.map((s, i) => `<option value="${i}" ${i === S.i[lg()] ? 'selected' : ''}>${esc((i + 1) + '. ' + s.label)}</option>`).join('')}</select>` : ''}
        ${x.fits === false ? '<div class="n">Эти субтитры длиннее видео — могут не совпадать</div>' : ''}
        <div class="n" style="margin:10px 0 6px">Если не совпадают со звуком, сдвиньте: <b style="color:#ece8ff">${S.shift > 0 ? '+' : ''}${S.shift} с</b></div>
        <div class="sgm"><button class="x" data-sh="-1">−1 с</button><button class="x" data-sh="-0.25">−¼</button><button class="x" data-sh="0.25">+¼</button><button class="x" data-sh="1">+1 с</button></div>
        <div class="n">«−» — показывать раньше, «+» — позже</div><h5>Размер субтитров</h5>${seg('size', [['0.8', 'Мелкий'], ['1', 'Обычный'], ['1.35', 'Крупный']], size)}` : '')
      + (src ? `<h5>Источник видео</h5>${src}` : '')
      + ((c.heights || []).length > 1 ? `<h5>Качество</h5>${seg('q', [...(c.auto ? [[0, 'Авто']] : []), ...hs(c.heights).map(h => [h, h + 'p'])], c.height || 0)}` : '')
      + `<h5>Скорость</h5>${seg('rate', [[0.75, '0,75'], [1, '1'], [1.25, '1,25'], [1.5, '1,5'], [2, '2']], rate)}
      <h5>Таймер сна</h5>${seg('sleep', [[0, 'Нет'], [30, '30 мин'], [60, '1 час'], ...(c.e ? [['end', c.film ? 'Конец фильма' : 'Конец серии']] : [])], sleepEnd ? 'end' : sleepAt ? (sleepAt - Date.now() > 31 * 60000 ? 60 : 30) : 0)}<h5>Ещё</h5>`
      + (c.canDl ? `<button class="o" data-x="dl">⬇ Скачать ${c.e && !c.film ? 'эту серию' : 'фильм'}<small>${esc([c.audio === false ? '' : (AL.find(a => a[0] === (c.al || 'ru')) || [])[1], sub && !(L && !list.length) ? 'субтитры: ' + (sub === 'ru' ? 'русские' : 'английские') : sub ? 'субтитров нет' : 'без субтитров'].filter(Boolean).join(' · '))}</small></button>` : '')
      + (document.pictureInPictureEnabled && !A.phone ? '<button class="o" data-x="pip">⧉ Маленькое окно поверх других</button>' : '')
      + (A.web && !c.local ? '<button class="o" data-x="web">🔎 Поискать на других сайтах</button>' : '');
    el.scrollTop = top;bind(el);
    el.querySelectorAll('[data-src]').forEach(b => b.onclick = () => A.pickSource(+b.dataset.src));
    el.querySelectorAll('[data-sh]').forEach(b => b.onclick = () => shift(+b.dataset.sh));
    el.querySelectorAll('[data-x]').forEach(b => {const k = b.dataset.x;
      if (k === 'close') b.onclick = close;else if (k === 'dl') b.onclick = A.download;else if (k === 'web') b.onclick = A.web;
      else if (k === 'pip') b.onclick = () => v.requestPictureInPicture().catch(() => A.toast('Сначала включите видео'));
      else if (k === 'dub') b.onchange = () => A.pickDub(+b.value);
      else if (k === 'subf') b.onchange = () => {S.i[lg()] = +b.value;show()}})}
  function open() {on = true;el.classList.add('on');draw();if (v.readyState > 0) load()}
  function close() {on = false;el.classList.remove('on')}

  document.addEventListener('pointerdown', e => {if (on && !A.phone && !(A.btn && A.btn.contains(e.target)) && !e.target.closest('#side,#sideB,[onclick*="Side.toggle"]')) close()});

  return {
    init(a) {A = a;v = a.video;el = document.createElement('aside');el.id = 'side';a.box.appendChild(el);
      ['click', 'dblclick', 'touchend', 'pointerdown'].forEach(n => el.addEventListener(n, e => e.stopPropagation()));
      v.addEventListener('loadedmetadata', () => {v.playbackRate = rate;const c = A.ctx();if (!c) return;
        if (keyOf(c) !== S.key) {dropTrack();S = {key: '', list: null, i: {ru: 0, en: 0}, shift: 0, track: null, state: ''}}
        if (sub || on) {if (S.key && S.list) show();else load()}draw()})},
    toggle() {on ? close() : open()}, open, close, draw, rows, bind, isOpen: () => on,
    setBusy(k) {busy = k || '';draw()},
    sub: () => sub,
    /* true once: the video must stop at the end of this episode */
    stopHere() {const r = sleepEnd;if (r) {sleepEnd = false;draw()}return r},
    /* what to add to a download: {lang, id, shift, …} */
    subFor(c) {if (!sub) return null;const same = c && S.list && keyOf(A.ctx()) === S.key && c.page === (A.ctx() || {}).page, x = same && cur();
      return {lang: sub, id: x ? x.id : '', shift: (c.base || 0) + (x ? S.shift : 0), imdb: c.imdb || '', title: c.imdb ? '' : c.title || '', year: c.year || '',
        s: c.e ? c.s || 1 : '', e: c.e || '', d: c.total || 0, runtime: c.runtime || '', page: c.page || ''}},
  };
})();

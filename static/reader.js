/* Full-screen manga reader. Stands alone: it knows nothing about the page it is opened from.
   Reader.init({phone, simple, toast, save(x, last), full(on), download(list), closed()})
   Reader.open({title, src, chapters, ci, pg, group, lang, langs, sources, seen, pick})  — see the notes at open().
   GET /api/manga/pages?ch=…&size=1 -> [[url, width, height]] */
const Reader = (() => {
  const get = (k, d) => {try {return localStorage.getItem('rd:' + k) ?? d} catch (e) {return d}}, put = (k, v) => {try {localStorage.setItem('rd:' + k, v)} catch (e) {}};
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const BG = {dark: ['#07060c', '#ece8ff'], black: ['#000', '#ddd'], sepia: ['#e9dcc3', '#3b2f1e'], white: ['#fff', '#222']};
  const WIDTHS = [40, 55, 70, 85, 100];
  const chn = n => n + (n % 10 === 1 && n % 100 !== 11 ? ' глава' : n % 10 > 1 && n % 10 < 5 && (n % 100 < 10 || n % 100 > 20) ? ' главы' : ' глав');
  let A = {}, el = null, box, on = false, B = null;            // B = the open book
  let mode, dir, width, bg, dim, gap, zoom = 1, idleT = 0, saveT = 0, autoT = 0, auto = 0, lock = null, pins = null, token = 0, sideOn = '';
  const segs = [];                                             // chapters on the screen now: [{ci, ver, pages}]
  const $$ = s => el.querySelector(s);

  const css = `
  #rdr{position:fixed;inset:0;z-index:200;display:none;background:var(--rbg);color:var(--rfg);font:15px/1.4 system-ui,"Segoe UI",Roboto,sans-serif;user-select:none;-webkit-user-select:none}
  #rdr.on{display:block}
  #rdr .scr{position:absolute;inset:0;overflow:auto;overscroll-behavior:contain;outline:none;scrollbar-width:thin;scrollbar-color:#6c649388 transparent;touch-action:pan-x pan-y}
  #rdr.paged .scr{scrollbar-width:none}
  #rdr .scr::-webkit-scrollbar{width:9px;height:9px}#rdr.paged .scr::-webkit-scrollbar{display:none}#rdr .scr::-webkit-scrollbar-thumb{background:#6c649388;border-radius:9px}
  body.phone #rdr .scr{scrollbar-width:none}body.phone #rdr .scr::-webkit-scrollbar{display:none}
  #rdr .dimmer{position:absolute;inset:0;background:#000;opacity:0;pointer-events:none;z-index:2}
  #rdr .strip{margin:0 auto;display:flex;flex-direction:column;align-items:center;gap:var(--rgap)}
  #rdr .pg{position:relative;width:100%;display:grid;place-items:center;aspect-ratio:var(--ar,.7);color:inherit}
  #rdr .pg.ok{aspect-ratio:auto}
  #rdr .pg img{display:block;width:100%;height:auto}
  #rdr .pg:not(.ok) img{position:absolute;inset:0;height:100%;opacity:0}
  #rdr .pg .st{display:none;opacity:.55;font-size:14px}#rdr .pg:not(.ok) .st{display:block}
  #rdr .pg.bad{aspect-ratio:auto;min-height:220px;padding:20px;text-align:center}#rdr .pg.bad .st{opacity:1}
  #rdr .sheet2{min-width:100%;min-height:100%;width:max-content;display:flex;align-items:center;justify-content:center}
  #rdr .sheet2.rtl{flex-direction:row-reverse}
  #rdr .sheet2 .pg{width:auto;aspect-ratio:auto;min-width:200px;min-height:60vh}#rdr .sheet2 .pg.ok{min-width:0;min-height:0}
  #rdr .sheet2 .pg img{width:auto;height:calc(100dvh*var(--z));max-width:calc(var(--mw)*var(--z));object-fit:contain}
  #rdr .sheet2.fitw .pg img{height:auto;width:calc(var(--mw)*var(--z))}
  #rdr .sheet2 .pg.tall img{height:auto;width:min(calc(var(--mw)*var(--z)),calc(760px*var(--z)))}
  #rdr .brk{padding:34px 20px;text-align:center;width:100%;font-weight:700;font-size:17px}#rdr .brk small{display:block;font-weight:400;opacity:.65;margin-top:4px}
  #rdr button{font:inherit;color:#ece8ff;background:#18122b;border:1px solid rgba(160,130,255,.34);border-radius:12px;min-height:44px;padding:6px 14px;cursor:pointer}
  #rdr button:hover{border-color:#8b5cff}#rdr button:disabled{opacity:.35;cursor:default}
  #rdr button.on{border-color:#2fe6d3;color:#2fe6d3;font-weight:700}
  #rdr button.main{background:linear-gradient(135deg,#ff3dce,#8b5cff 55%,#4062ff);border:0;color:#fff;font-weight:700}
  #rdr .bar{margin:0;height:auto;border-radius:0;overflow:visible;position:absolute;left:0;right:0;z-index:5;display:flex;align-items:center;gap:10px;padding:10px 14px;background:rgba(9,7,17,.93);color:#ece8ff;transition:transform .2s,visibility .2s}
  #rdr .top{top:0;padding-top:calc(10px + env(safe-area-inset-top,0px));border-bottom:1px solid rgba(160,130,255,.2)}
  #rdr .bot{bottom:0;padding-bottom:calc(10px + env(safe-area-inset-bottom,0px));border-top:1px solid rgba(160,130,255,.2)}
  #rdr.clean .top{transform:translateY(-105%);visibility:hidden}#rdr.clean .bot{transform:translateY(105%);visibility:hidden}
  #rdr.clean.still{cursor:none}
  #rdr .ti{flex:1;min-width:0}#rdr .ti b,#rdr .ti span{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#rdr .ti span{font-size:13px;color:#a59bcb}
  #rdr .ic{min-width:46px;padding:0;font-size:19px;flex:none}
  #rdr input[type=range]{flex:1;min-width:0;height:34px;accent-color:#ff3dce;cursor:pointer}
  #rdr .no{min-width:76px;text-align:center;font-variant-numeric:tabular-nums}
  #rdr .mini{position:absolute;right:12px;bottom:calc(8px + env(safe-area-inset-bottom,0px));z-index:3;font-size:12px;padding:2px 8px;border-radius:8px;background:rgba(0,0,0,.55);color:#ddd;pointer-events:none;opacity:0;transition:opacity .2s}
  #rdr.clean .mini{opacity:.8}
  #rdr .pan{position:absolute;top:0;right:0;bottom:0;z-index:8;width:min(380px,90%);overflow:auto;overscroll-behavior:contain;padding:calc(14px + env(safe-area-inset-top,0px)) 16px 24px;background:rgba(13,10,23,.97);color:#ece8ff;border-left:1px solid rgba(160,130,255,.34);transform:translateX(105%);visibility:hidden;transition:transform .2s,visibility .2s;scrollbar-width:thin;scrollbar-color:#3a2f66 transparent}
  #rdr .pan.on{transform:none;visibility:visible}
  #rdr .pan h5{margin:17px 0 7px;font:400 12px Consolas,"Roboto Mono",monospace;letter-spacing:.12em;text-transform:uppercase;color:#a59bcb}
  #rdr .pan .hd{display:flex;align-items:center;justify-content:space-between;gap:10px;font-weight:700;font-size:16px}
  #rdr .g{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:6px}#rdr .g button{padding:4px;font-size:14px}
  #rdr .pan select{width:100%;min-height:44px;border-radius:12px;background:#18122b;color:#ece8ff;border:1px solid rgba(160,130,255,.34);padding:0 10px;font:inherit}
  #rdr .pan .o{display:flex;width:100%;justify-content:space-between;gap:10px;text-align:left;margin-bottom:6px;align-items:center}#rdr .pan .o small{color:#a59bcb;font-weight:400}
  #rdr .pan .hint{background:none;padding:0;font-size:12.5px;color:#a59bcb;margin-top:6px}
  #rdr .cl button{display:block;width:100%;text-align:left;margin-bottom:5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#rdr .cl .seen{opacity:.55}
  #rdr .pan input[type=search]{width:100%;min-height:44px;border-radius:12px;background:#0d0a17;color:#ece8ff;border:1px solid rgba(160,130,255,.34);padding:0 12px;font:inherit;margin:10px 0;user-select:text;-webkit-user-select:text}
  #rdr .msg{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:30px;z-index:1}#rdr .msg div{max-width:440px}#rdr .msg button{margin:14px 4px 0}
  #rdr .spin2{display:inline-block;width:26px;height:26px;border-radius:50%;border:3px solid #8b5cff55;border-top-color:#ff3dce;animation:rsp .8s linear infinite}@keyframes rsp{to{transform:rotate(1turn)}}
  @media(max-width:620px){#rdr .bar{padding-left:10px;padding-right:10px;gap:8px}#rdr .bot .w{display:none}#rdr .no{min-width:62px}}
  #rdr.easy .bot{justify-content:space-between}#rdr.easy .bot input{display:none}#rdr.easy .bot .w{display:inline}#rdr.easy .bot button{white-space:nowrap;min-height:52px;font-size:17px}
  @media(prefers-reduced-motion:reduce){#rdr *{transition:none!important}}`;

  function build() {
    const st = document.createElement('style');st.textContent = css;document.head.appendChild(st);
    el = document.createElement('div');el.id = 'rdr';el.setAttribute('role', 'dialog');el.setAttribute('aria-label', 'Читалка');
    el.innerHTML = `<div class="scr" tabindex="0"></div><div class="dimmer"></div><div class="mini"></div>
      <div class="bar top"><button class="ic" data-a="close" aria-label="Закрыть" title="Закрыть (Esc)">←</button><div class="ti"><b></b><span></span></div>
        <button class="ic" data-a="list" aria-label="Список глав" title="Главы">☰</button>
        <button class="ic setb" data-a="set" aria-label="Настройки" title="Настройки">⚙</button>
        <button class="ic pc" data-a="full" aria-label="На весь экран" title="На весь экран (F)">⛶</button></div>
      <div class="bar bot"><button data-a="prev" aria-label="Предыдущая глава" title="Предыдущая глава">◀<span class="w"> Глава</span></button>
        <input type="range" min="1" value="1" aria-label="Страница"><div class="no"></div>
        <button data-a="next" aria-label="Следующая глава" title="Следующая глава"><span class="w">Глава </span>▶</button></div>
      <div class="pan"></div>`;
    document.body.appendChild(el);box = $$('.scr');
    if (A.simple) {$$('.setb').remove();el.classList.add('easy')}
    if (A.phone) $$('.pc').remove();
    el.addEventListener('click', e => {const b = e.target.closest('[data-a]');if (b) act(b.dataset.a, b)});
    const r = $$('input[type=range]');
    r.oninput = () => {$$('.no').textContent = r.value + ' / ' + r.max;clearTimeout(idleT)};
    r.onchange = () => {goto(+r.value - 1);box.focus();wake()};
    box.addEventListener('scroll', () => {if (mode === 'strip' && on) {track();if (!pins && Math.abs(box.scrollTop - lastY) > 60) {if (!sideOn && !quiet) bars(false);lastY = box.scrollTop}}}, {passive: true});
    ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(n => box.addEventListener(n, () => {pins = null}, {passive: true}));
    el.addEventListener('mousemove', e => {if (e.movementX || e.movementY) {el.classList.remove('still');clearTimeout(idleT);if (e.clientY < 70 || e.clientY > innerHeight - 70) bars(true);else idleT = setTimeout(idle, 2500)}});
    touch();
    document.addEventListener('keydown', keys, true);
    addEventListener('resize', () => {if (on && mode !== 'strip') draw()});
    addEventListener('pagehide', () => {if (on) save(true)});
    document.addEventListener('visibilitychange', () => {if (on) document.hidden ? save(true) : awake()});
    document.addEventListener('fullscreenchange', () => {if (on) $$('.pc')?.classList.toggle('on', !!document.fullscreenElement)})}
  let lastY = 0, quiet = false;
  const idle = () => {if (on && !sideOn && !el.matches(':has(.bar:hover)')) {bars(false);el.classList.add('still')}};
  const bars = v => el.classList.toggle('clean', !v), barsOn = () => !el.classList.contains('clean');
  const wake = () => {bars(true);clearTimeout(idleT);idleT = setTimeout(idle, 3500)};
  async function awake() {try {if (navigator.wakeLock && !(lock && !lock.released)) lock = await navigator.wakeLock.request('screen')} catch (e) {}}

  /* what is being read now */
  const seg = () => segs.find(s => s.ci === B.ci) || segs[0];
  const last = () => B.chapters.length - 1;
  const chName = c => (c.vol && c.vol !== '0' ? 'Том ' + c.vol + ' · ' : '') + 'Глава ' + c.n;
  const version = c => c.versions.find(x => x.group === B.group) || c.versions[0];

  /* open({title, chapters:[{n,vol,title,versions:[{id,group}]}], ci, pg, group, seen:[n],
           lang, langs:[[code,name]], sources:[{name,count,on}], pick:{lang(code), source(i)}})
     pick.* belong to the page: it loads other chapters and calls open() again. */
  function open(b) {
    if (!el) build();
    const fresh = !on;B = {...b, ci: b.ci || 0, pg: b.pg || 0};on = true;el.classList.add('on');
    mode = get('mode:' + (B.long ? 'l' : 'p'), B.long || A.phone ? 'strip' : 'page');if (A.simple) mode = 'strip';
    dir = get('dir', 'ltr');width = +get('width', A.phone || innerWidth < 800 ? 100 : 55);bg = get('bg', 'dark');dim = +get('dim', 0);gap = +get('gap', 0);look();
    if (fresh) {document.documentElement.style.overflow = 'hidden';if (A.full) A.full(true);awake();side('')}
    if (sideOn) side(sideOn);
    box.focus();read(B.ci, B.pg);wake()}
  function close() {
    if (!on) return;save();on = false;token++;setAuto(0);el.classList.remove('on');segs.length = 0;box.innerHTML = '';side('');document.documentElement.style.overflow = '';
    if (document.fullscreenElement === el) document.exitFullscreen().catch(() => {});
    if (lock) {lock.release().catch(() => {});lock = null}
    if (A.full) A.full(false);if (A.closed) A.closed()}
  function wait(t) {el.querySelector('.msg')?.remove();segs.length = 0;box.innerHTML = '';const m = document.createElement('div');m.className = 'msg';m.innerHTML = `<div>${t}</div>`;el.appendChild(m)}
  const busy = t => {if (on) {token++;wait(`<span class="spin2"></span><br><br>${esc(t)}`)}};

  function look() {
    const c = BG[bg] || BG.dark;el.style.setProperty('--rbg', c[0]);el.style.setProperty('--rfg', c[1]);el.style.setProperty('--rgap', gap + 'px');
    $$('.dimmer').style.opacity = dim / 100;el.classList.toggle('paged', mode !== 'strip');const s = $$('.strip');if (s) s.style.width = width * zoom + '%'}

  async function pagesOf(ci) {
    const c = B.chapters[ci], ver = version(c);
    if (!ver.list) {const r = await (await fetch('/api/manga/pages?size=1&ch=' + encodeURIComponent(ver.id))).json();
      if (!Array.isArray(r)) throw new Error(r.error || 'нет ответа');if (!r.length) throw new Error('в этой главе нет страниц');ver.list = r}
    return {ci, ver, pages: ver.list}}

  async function read(ci, pg) {
    const my = ++token;ci = Math.max(0, Math.min(last(), ci));save();B.ci = ci;B.pg = pg;zoom = 1;nextSeg = 0;
    wait('<span class="spin2"></span><br><br>Загружаю страницы…');label();
    let s;try {s = await pagesOf(ci)} catch (e) {if (my === token) fail(e.message);return}
    if (my !== token) return;
    el.querySelector('.msg')?.remove();segs.length = 0;segs.push(s);B.pg = pg < 0 ? s.pages.length - 1 : Math.min(pg, s.pages.length - 1);
    draw();label();save();ahead()}
  function fail(t) {
    const more = !A.simple && (B.sources || []).length > 1;
    wait(`<b>Глава не открылась</b><br>${esc(t)}<br><button class="main" data-a="again">Повторить</button>${more ? '<button data-a="other">Другой источник</button>' : ''}${B.ci < last() ? '<button data-a="next">Следующая глава</button>' : ''}`);bars(true)}
  function ahead() {                     // the next chapter's list and first pages are ready before they are needed
    const s = seg();if (!s || B.ci >= last() || B.pg < s.pages.length - 4) return;const c = B.chapters[B.ci + 1], v = version(c);
    if (v.list || v.wait) return;v.wait = 1;pagesOf(B.ci + 1).then(n => n.pages.slice(0, 2).forEach(p => {pre(p[0])})).catch(() => {}).finally(() => {v.wait = 0})}
  const pre = u => {const i = new Image();i.referrerPolicy = 'no-referrer';i.src = u};

  /* ---- drawing ---- */
  function page(s, i, lazy) {
    const p = s.pages[i], d = document.createElement('div');d.className = 'pg';d.dataset.c = s.ci;d.dataset.i = i;if (p[1] && p[2]) d.style.setProperty('--ar', p[1] / p[2]);
    d.innerHTML = `<span class="st">${i + 1}</span>`;const im = new Image();im.referrerPolicy = 'no-referrer';im.alt = `Страница ${i + 1}`;im.draggable = false;if (lazy) im.loading = 'lazy';
    let tries = 0;
    im.onload = () => {p[1] = im.naturalWidth;p[2] = im.naturalHeight;d.classList.add('ok');d.classList.toggle('tall', p[2] > p[1] * 2.3);if (pins) pin();if (mode === 'spread' && p[1] > p[2] && !p.wide) {p.wide = 1;if (d.parentNode) draw()}};
    im.onerror = () => {if (tries++ < 1) {setTimeout(() => {im.src = p[0] + (p[0].includes('?') ? '&' : '?') + 'r=1'}, 1200);return}
      s.bad = (s.bad || 0) + 1;d.classList.add('bad');d.querySelector('.st').innerHTML = `Страница ${i + 1} не загрузилась<br><button data-a="reload" style="margin-top:12px">Повторить</button>${!A.simple && (B.sources || []).length > 1 ? ' <button data-a="other" style="margin-top:12px">Другой источник</button>' : ''}`};
    im.src = p[0];d.appendChild(im);return d}

  function draw() {if (!segs.length) return;const s = seg();
    if (mode === 'strip') {
      segs.length = 0;segs.push(s);box.innerHTML = '';const st = document.createElement('div');st.className = 'strip';zoom = 1;st.style.width = width + '%';box.appendChild(st);
      if (s.ci > 0) st.appendChild(brk(`<button data-a="prevEnd">◀ ${esc(chName(B.chapters[s.ci - 1]))}</button>`));
      s.pages.forEach((_, i) => st.appendChild(page(s, i, Math.abs(i - B.pg) > 3)));tail(st);
      box.scrollTop = 0;pins = {c: s.ci, i: B.pg};pin();const my = pins;setTimeout(() => {if (pins === my) pins = null}, 6000)
    } else {
      const n = mode === 'spread' ? 2 : 1;if (n === 2) B.pg = lead(s, B.pg);
      box.innerHTML = '';const sh = document.createElement('div');sh.className = 'sheet2' + (dir === 'rtl' ? ' rtl' : '') + (get('fit', 'h') === 'w' ? ' fitw' : '');
      const show = n === 2 ? pair(s, B.pg) : [B.pg];sh.style.setProperty('--z', zoom);sh.style.setProperty('--mw', 100 / show.length + 'vw');
      show.forEach(i => sh.appendChild(page(s, i, false)));box.appendChild(sh);box.scrollTop = 0;box.scrollLeft = dir === 'rtl' ? 1e6 : 0;
      for (let k = 1; k <= 3; k++) {const p = s.pages[show[show.length - 1] + k];if (p) pre(p[0])}
    }}
  const brk = h => {const d = document.createElement('div');d.className = 'brk';d.innerHTML = h;return d};
  function tail(st) {st.querySelector('.end')?.remove();const s = segs[segs.length - 1], d = brk(s.ci < last() ? `<button class="main" data-a="next">${esc(chName(B.chapters[s.ci + 1]))} ▶</button>` : 'Это последняя глава<br><button data-a="close" style="margin-top:14px">Закрыть</button>');d.classList.add('end');st.appendChild(d)}
  function pin() {if (!pins || mode !== 'strip') return;const t = el.querySelector(`.pg[data-c="${pins.c}"][data-i="${pins.i}"]`);if (!t) return;
    quiet = true;box.scrollTop = pins.i === 0 ? t.offsetTop : t.offsetTop;lastY = box.scrollTop;setTimeout(() => {quiet = false}, 80)}
  /* two pages side by side: the cover and wide pictures stand alone */
  function pairs(s) {const out = [];for (let i = 0; i < s.pages.length;) {const w = k => s.pages[k][1] > s.pages[k][2];
    if (i === 0 || w(i) || i + 1 >= s.pages.length || w(i + 1)) out.push([i++]);else {out.push([i, i + 1]);i += 2}}return out}
  const pair = (s, i) => pairs(s).find(p => p.includes(i)) || [i], lead = (s, i) => pair(s, i)[0];

  let nextSeg = 0;
  function track() {                    // which page is in the middle; the next chapter is joined on before the end
    const mid = box.scrollTop + box.clientHeight / 2;let hit = null;
    for (const d of box.querySelectorAll('.pg')) {if (d.offsetTop <= mid) hit = d;else break}
    if (hit) {const c = +hit.dataset.c, i = +hit.dataset.i;if (c !== B.ci || i !== B.pg) {if (c !== B.ci) save();B.ci = c;B.pg = i;label();clearTimeout(saveT);saveT = setTimeout(() => save(), 900)}}
    const s = segs[segs.length - 1];
    if (box.scrollHeight - box.scrollTop - box.clientHeight < box.clientHeight * 1.5 && s && s.ci < last() && nextSeg !== s.ci + 1) {
      const my = token, k = nextSeg = s.ci + 1;
      pagesOf(k).then(n => {if (my !== token || mode !== 'strip') return;const st = $$('.strip');st.querySelector('.end')?.remove();segs.push(n);
        const c = B.chapters[k];st.appendChild(brk(`${esc(chName(c))}${c.title ? `<small>${esc(c.title)}</small>` : ''}`));n.pages.forEach((_, i) => st.appendChild(page(n, i, i > 1)));tail(st)}).catch(() => {})}}

  function label() {
    const c = B.chapters[B.ci], s = segs.find(x => x.ci === B.ci), n = s ? s.pages.length : 0;
    $$('.ti b').textContent = B.title;$$('.ti span').textContent = chName(c) + (c.title ? ' — ' + c.title : '');
    const r = $$('input[type=range]');r.max = Math.max(1, n);r.value = B.pg + 1;r.disabled = n < 2;r.style.direction = mode !== 'strip' && dir === 'rtl' ? 'rtl' : 'ltr';
    $$('.no').textContent = n ? `${B.pg + 1} / ${n}` : '…';$$('.mini').textContent = n ? `гл. ${c.k || c.n} · ${B.pg + 1}/${n}` : '';
    $$('.bot [data-a=prev]').disabled = B.ci <= 0;$$('.bot [data-a=next]').disabled = B.ci >= last()}
  function save(leaving) {clearTimeout(saveT);if (!B || !on) return;const s = segs.find(x => x.ci === B.ci);if (!s) return;const c = B.chapters[B.ci];
    const end = mode === 'spread' ? pair(s, B.pg).slice(-1)[0] : B.pg;
    if (end >= s.pages.length - 1 && B.seen && !B.seen.includes(c.k || String(c.n))) B.seen.push(c.k || String(c.n));
    if (A.save) A.save({n: c.n, vol: c.vol || '', t: end + 1, d: s.pages.length, group: s.ver.group, ci: B.ci}, !!leaving)}

  /* ---- moving ---- */
  function goto(i) {const s = seg();if (!s) return;B.pg = Math.max(0, Math.min(s.pages.length - 1, i));
    if (mode === 'strip') {pins = {c: s.ci, i: B.pg};pin();const my = pins;setTimeout(() => {if (pins === my) pins = null}, 2500);label();save()} else {zoom = 1;draw();label();save();ahead()}}
  function step(d) {
    const s = seg();if (!s) return;
    if (mode === 'strip') {box.scrollBy({top: d * box.clientHeight * .85, behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth'});return}
    let i;if (mode === 'spread') {const ps = pairs(s), k = ps.findIndex(p => p.includes(B.pg)) + d;i = k < 0 ? -1 : k >= ps.length ? s.pages.length : ps[k][0]} else i = B.pg + d;
    if (i < 0) return B.ci > 0 ? read(B.ci - 1, -1) : A.toast && A.toast('Это самое начало');
    if (i >= s.pages.length) return chapter(1);goto(i)}
  function chapter(d) {if (B.ci + d < 0 || B.ci + d > last()) return A.toast && A.toast(d > 0 ? 'Это последняя глава' : 'Это первая глава');read(B.ci + d, 0)}
  function setZoom(z, x, y) {
    if (mode === 'strip' && A.phone) {     // the strip gets wider than the screen and can be moved with a finger
      z = Math.max(1, Math.min(3, z));const st = $$('.strip');if (!st || z === zoom) return;x = x ?? innerWidth / 2;y = y ?? innerHeight / 2;
      const k = z / zoom, r = st.getBoundingClientRect(), fx = (x - r.left) / r.width, l = box.scrollLeft, t = (box.scrollTop + y) * k - y, p = document.elementsFromPoint(x, y).find(q => q.classList.contains('pg')), pr = p && p.getBoundingClientRect(), fy = pr && (y - pr.top) / pr.height;
      pins = null;zoom = z;st.style.width = width * z + '%';box.scrollLeft = l + st.getBoundingClientRect().left + fx * r.width * k - x;box.scrollTop = t;
      if (p) {const q = p.getBoundingClientRect();box.scrollTop += q.top + fy * q.height - y}return}
    if (mode === 'strip') {const i = WIDTHS.findIndex(w => w >= width);width = WIDTHS[Math.max(0, Math.min(WIDTHS.length - 1, i + (z > zoom ? 1 : -1)))];put('width', width);keep(look);if (sideOn === 'set') side('set');return}
    z = Math.max(1, Math.min(4, z));const k = z / zoom, l = (box.scrollLeft + (x ?? innerWidth / 2)) * k - (x ?? innerWidth / 2), t = (box.scrollTop + (y ?? innerHeight / 2)) * k - (y ?? innerHeight / 2);
    zoom = z;$$('.sheet2')?.style.setProperty('--z', z);box.scrollLeft = l;box.scrollTop = t}
  function keep(f) {pins = {c: B.ci, i: B.pg};f();pin();const my = pins;setTimeout(() => {if (pins === my) pins = null}, 1200)}      // stay on the page while the layout changes
  function setAuto(v) {auto = v;cancelAnimationFrame(autoT);if (!v) return;let t0 = 0, rest = 0;
    const f = t => {if (!on || !auto) return;if (t0 && !sideOn && !document.hidden) {rest += Math.min(60, t - t0) * auto / 1000;const px = Math.floor(rest);if (px) {box.scrollTop += px;rest -= px}}t0 = t;autoT = requestAnimationFrame(f)};autoT = requestAnimationFrame(f)}
  function full() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});else el.requestFullscreen().catch(() => A.toast && A.toast('Полный экран: нажмите F11'))}

  /* ---- fingers and mouse ---- */
  function touch() {
    let s = null, tapT = 0, tapAt = null, pinch = null, moved = false;
    const D = e => Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
    box.addEventListener('touchstart', e => {moved = false;if (e.touches.length === 2) {pinch = {d: D(e), z: zoom, w: width};s = null} else if (e.touches.length === 1) s = {x: e.touches[0].clientX, y: e.touches[0].clientY, t: Date.now(), l: box.scrollLeft}}, {passive: true});
    box.addEventListener('touchmove', e => {
      if (pinch && e.touches.length === 2) {e.preventDefault();const k = D(e) / pinch.d, x = (e.touches[0].clientX + e.touches[1].clientX) / 2, y = (e.touches[0].clientY + e.touches[1].clientY) / 2;moved = true;if (mode !== 'strip' || A.phone) setZoom(pinch.z * k, x, y)}
      else if (s && Math.hypot(e.touches[0].clientX - s.x, e.touches[0].clientY - s.y) > 12) moved = true}, {passive: false});
    box.addEventListener('touchend', e => {if (pinch) {if (!e.touches.length) pinch = null;return}
      if (!s || mode === 'strip' || zoom > 1.02) return;const t = e.changedTouches[0], dx = t.clientX - s.x, dy = t.clientY - s.y;
      if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5 && Date.now() - s.t < 700 && Math.abs(box.scrollLeft - s.l) < 8) step((dx < 0 ? 1 : -1) * (dir === 'rtl' ? -1 : 1))}, {passive: true});
    box.addEventListener('click', e => {
      if (e.target.closest('button') || moved) {moved = false;return}
      if (sideOn) return side('');
      const go = () => {tapT = 0;const x = e.clientX / innerWidth;
        if (mode === 'strip' || x > .33 && x < .67) {barsOn() ? bars(false) : wake();return}
        step((x > .5 ? 1 : -1) * (dir === 'rtl' ? -1 : 1))};
      if (mode === 'strip' && !A.phone) return go();
      if (tapT) {clearTimeout(tapT);tapT = 0;setZoom(zoom > 1.02 ? 1 : mode === 'strip' ? 1.8 : 2.2, e.clientX, e.clientY);return}
      const mid = e.clientX / innerWidth;if (mode === 'strip' || mid > .33 && mid < .67 || zoom > 1.02) tapT = setTimeout(go, 260);else go()});
    box.addEventListener('wheel', e => {if (e.ctrlKey) {e.preventDefault();setZoom(zoom * (e.deltaY < 0 ? 1.2 : 1 / 1.2), e.clientX, e.clientY);return}
      if (mode === 'strip') return;const more = e.deltaY > 0 ? box.scrollTop + box.clientHeight < box.scrollHeight - 2 : box.scrollTop > 1;if (more) return;
      e.preventDefault();if (Date.now() - wheelT < 260) return;wheelT = Date.now();step(e.deltaY > 0 ? 1 : -1)}, {passive: false})}
  let wheelT = 0;
  function keys(e) {
    if (!on) return;if (e.target.matches?.('input[type=search],select')) {if (e.key === 'Escape') {side('');box.focus();e.stopPropagation()}return}
    const k = e.key, r = dir === 'rtl' && mode !== 'strip' ? -1 : 1;let ok = true;pins = null;
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (k === 'ArrowRight') mode === 'strip' ? chapter(1) : step(r);else if (k === 'ArrowLeft') mode === 'strip' ? chapter(-1) : step(-r);
    else if (k === 'PageDown' || k === ' ') step(e.shiftKey ? -1 : 1);else if (k === 'PageUp') step(-1);
    else if (k === 'ArrowDown') mode === 'strip' || box.scrollHeight > box.clientHeight + 2 ? box.scrollBy({top: 120}) : step(1);else if (k === 'ArrowUp') mode === 'strip' || box.scrollHeight > box.clientHeight + 2 ? box.scrollBy({top: -120}) : step(-1);
    else if (k === 'Home') goto(0);else if (k === 'End') goto(1e6);
    else if (k === '+' || k === '=') setZoom(zoom * 1.25);else if (k === '-') setZoom(zoom / 1.25);
    else if (k === ']' || k === 'ъ') chapter(1);else if (k === '[' || k === 'х') chapter(-1);
    else if (/^[fа]$/i.test(k) && !A.phone) full();else if (/^[sы]$/i.test(k) && !A.simple) side(sideOn ? '' : 'set');
    else if (k === 'Escape') sideOn ? side('') : document.fullscreenElement ? document.exitFullscreen() : close();else ok = false;
    if (ok) {e.preventDefault();e.stopPropagation()}}

  /* ---- the panel ---- */
  const seg3 = (name, now, list) => `<div class="g">${list.map(([k, t]) => `<button data-a="opt" data-k="${name}" data-v="${k}" class="${String(now) === String(k) ? 'on' : ''}">${t}</button>`).join('')}</div>`;
  function side(w) {
    sideOn = w;const p = $$('.pan'), y = p.scrollTop;p.classList.toggle('on', !!w);if (!w || !B) return;clearTimeout(idleT);bars(true);
    const hd = t => `<div class="hd">${t}<button class="ic" data-a="hide" aria-label="Закрыть">✕</button></div>`;
    if (w === 'list') {
      p.innerHTML = hd(`Главы (${B.chapters.length})`) + (B.chapters.length > 30 ? '<input type="search" placeholder="Номер или название главы" aria-label="Найти главу">' : '<br>') + '<div class="cl"></div>';
      const fill = q => {const n = (q || '').trim().toLowerCase();$$('.cl').innerHTML = B.chapters.map((c, i) => [c, i]).filter(([c]) => !n || String(c.n).startsWith(n) || (c.title || '').toLowerCase().includes(n)).slice(0, 1500)
        .map(([c, i]) => `<button data-a="ch" data-i="${i}" class="${i === B.ci ? 'on' : (B.seen || []).includes(c.k || String(c.n)) ? 'seen' : ''}">${esc(chName(c))}${c.title ? ' — ' + esc(c.title) : ''}</button>`).join('') || '<div class="hint">Такой главы нет</div>'};
      fill();const q = p.querySelector('input');if (q) q.oninput = () => fill(q.value);p.querySelector('.cl .on')?.scrollIntoView({block: 'center'});return}
    const c = B.chapters[B.ci], L = B.langs || [], main = L.filter(l => l[0] === 'ru' || l[0] === 'en'), other = L.filter(l => l[0] !== 'ru' && l[0] !== 'en');
    p.innerHTML = hd('Настройки чтения') +
      (L.length ? `<h5>Язык</h5>${main.length ? seg3('lang', B.lang, main) : ''}${other.length ? `<select data-s="lang" style="margin-top:6px"><option value="">Другой язык…</option>${other.map(l => `<option value="${esc(l[0])}" ${l[0] === B.lang ? 'selected' : ''}>${esc(l[1])}</option>`).join('')}</select>` : ''}` : '') +
      ((B.sources || []).length ? `<h5>Источник</h5>${B.sources.map((s, i) => `<button class="o ${s.on ? 'on' : ''}" data-a="src" data-i="${i}" ${s.count === 0 ? 'disabled' : ''}>${esc(s.name)}<small>${s.count == null ? '…' : s.count ? chn(s.count) : 'пусто'}</small></button>`).join('')}` : '') +
      (c.versions.length > 1 ? `<h5>Перевод этой главы</h5><select data-s="ver">${c.versions.map((v, i) => `<option value="${i}" ${v === version(c) ? 'selected' : ''}>${esc(v.group)}</option>`).join('')}</select>` : '') +
      `<h5>Как листать</h5>${seg3('mode', mode, [['strip', 'Лентой'], ['page', 'По одной'], ...(A.phone && innerWidth < 700 ? [] : [['spread', 'По две']])])}` +
      (mode === 'strip' ? `<h5>Ширина страницы</h5>${seg3('width', width, WIDTHS.map(x => [x, x + '%']))}<h5>Просвет между страницами</h5>${seg3('gap', gap, [[0, 'Нет'], [12, 'Малый'], [32, 'Большой']])}
        <h5>Прокручивать самой</h5>${seg3('auto', auto, [[0, 'Нет'], [40, 'Тихо'], [80, 'Средне'], [150, 'Быстро']])}` :
        `<h5>Направление</h5>${seg3('dir', dir, [['ltr', 'Слева направо'], ['rtl', 'Справа налево']])}<div class="hint">Японскую мангу читают справа налево</div>
        <h5>Размер</h5>${seg3('fit', get('fit', 'h'), [['h', 'Целиком'], ['w', 'По ширине']])}<div class="hint">Двойное нажатие увеличивает</div>`) +
      `<h5>Фон</h5>${seg3('bg', bg, [['dark', 'Тёмный'], ['black', 'Чёрный'], ['sepia', 'Бумага'], ['white', 'Белый']])}
      <h5>Приглушить</h5>${seg3('dim', dim, [[0, 'Нет'], [20, '20%'], [40, '40%'], [60, '60%']])}` +
      (A.download ? '<h5>Скачать</h5><button class="o" data-a="dl1">⬇ Эту главу</button><button class="o" data-a="dlall">⬇ С этой главы до конца</button>' : '') +
      (A.phone ? '' : '<div class="hint">Клавиши: стрелки и пробел листают, [ ] меняют главу, F — весь экран, S — эта панель, Esc — выход</div>');
    p.scrollTop = y;
    p.querySelectorAll('select').forEach(s => {s.onchange = () => {if (s.dataset.s === 'ver') {B.group = c.versions[+s.value].group;read(B.ci, B.pg)} else if (s.value) pickLang(s.value)}})}
  const pickLang = l => {if (l !== B.lang) {save();B.pick.lang(l)}};
  function act(a, b) {
    if (a === 'close') close();else if (a === 'prev') chapter(-1);else if (a === 'next') chapter(1);else if (a === 'prevEnd') read(B.ci - 1, -1);
    else if (a === 'list' || a === 'set') side(sideOn === a ? '' : a);else if (a === 'other') side('set');else if (a === 'hide') {side('');wake()} else if (a === 'full') full();
    else if (a === 'again') read(B.ci, B.pg);else if (a === 'ch') {side('');read(+b.dataset.i, 0)}
    else if (a === 'src') {if (!B.sources[+b.dataset.i].on) {save();B.pick.source(+b.dataset.i)}}
    else if (a === 'reload') {const d = b.closest('.pg'), s = segs.find(x => x.ci === +d.dataset.c);d.replaceWith(page(s, +d.dataset.i, false))}
    else if (a === 'dl1' || a === 'dlall') {const l = (a === 'dl1' ? [B.chapters[B.ci]] : B.chapters.slice(B.ci)).map(c => ({id: version(c).id, n: c.n}));A.download(l)}
    else if (a === 'opt') {const k = b.dataset.k, v = b.dataset.v;
      if (k === 'lang') return pickLang(v);
      if (k === 'auto') {setAuto(+v);side(+v ? '' : 'set');return}
      if (k === 'mode') {mode = v;put('mode:' + (B.long ? 'l' : 'p'), v);zoom = 1;setAuto(0);look();draw();label()}
      else if (k === 'width' || k === 'gap') {if (k === 'width') width = +v;else gap = +v;put(k, v);keep(look)}
      else if (k === 'dir') {dir = v;put('dir', v);draw();label()} else if (k === 'fit') {put('fit', v);draw()}
      else if (k === 'bg') {bg = v;put('bg', v);look()} else if (k === 'dim') {dim = +v;put('dim', v);look()}
      side('set')}}

  return {init: a => {A = a}, open, close, busy, isOpen: () => on, back() {if (!on) return false;if (sideOn) side('');else close();return true},
    update(x) {if (on && B) {Object.assign(B, x);if (sideOn === 'set') side('set')}}, state: () => B && {ci: B.ci, pg: B.pg, mode, dir, zoom, width, segs: segs.map(s => s.ci), side: sideOn, bars: el && barsOn()}}
})();

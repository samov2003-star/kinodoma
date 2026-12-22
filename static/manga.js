/* Manga: finds the sites a title can be read from, picks the fullest one in the chosen language, opens the Reader.
   Shared by the PC page and the phone page: Manga.init({toast, last(id), save(x, leaving), seen(id), change(), download(list), langs}) */
const Manga = (() => {
  const LN = {ru: 'Русский', en: 'English', uk: 'Українська', ja: '日本語', 'ja-ro': 'Японский латиницей', es: 'Español', 'es-la': 'Español (LA)', 'pt-br': 'Português (BR)', pt: 'Português',
    fr: 'Français', de: 'Deutsch', pl: 'Polski', it: 'Italiano', id: 'Indonesia', vi: 'Tiếng Việt', tr: 'Türkçe', ar: 'العربية', th: 'ไทย', ko: '한국어', zh: '中文', 'zh-hk': '中文 (HK)',
    cs: 'Čeština', hu: 'Magyar', ro: 'Română', nl: 'Nederlands', ka: 'ქართული', fa: 'فارسی', he: 'עברית', bg: 'Български', el: 'Ελληνικά', mn: 'Монгол', kk: 'Қазақша', hi: 'हिन्दी'};
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  /* k = how a chapter is called in lists: webtoon seasons start their numbers anew, so the season is added there */
  const keys = c => {const s = c.some((x, i) => i && +x.n < +c[i - 1].n);c.forEach(x => {x.k = s && x.vol ? x.vol + '·' + x.n : String(x.n)});return c};
  const css = document.createElement('style');css.textContent = `.lng select{width:100%;min-height:42px;border-radius:10px;background:#18122b;color:#ece8ff;border:1px solid var(--line2);padding:0 10px;font:inherit;font-size:14px;min-width:0}body.phone .lng select{min-height:50px;font-size:16px}.pk{margin-top:14px}.pk .r{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.pk .r span{color:var(--mute,#9a93b8);font-size:13px}.pks{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px;max-height:240px;overflow:auto}.pks button{min-height:42px;padding:0 14px}.pks button.ok{border-color:#3fbf8f;color:#7ee2b8}.pks small{display:block;font-size:11px;opacity:.75}.pkh{margin-top:8px;font-size:12px;opacity:.7}body.phone .pks button{min-height:50px;font-size:16px}`;document.head.appendChild(css);
  const get = async u => {try {return await (await fetch(u)).json()} catch (e) {return {error: 'нет связи с программой'}}}, E = encodeURIComponent;
  const pref = v => {try {if (v) localStorage.setItem('mlang', v);return localStorage.getItem('mlang') || 'ru'} catch (e) {return 'ru'}};
  const chn = n => n + (n % 10 === 1 && n % 100 !== 11 ? ' глава' : n % 10 > 1 && n % 10 < 5 && (n % 100 < 10 || n % 100 > 20) ? ' главы' : ' глав');
  let A = {}, M = null, LOC = null, PK = 20, DLD = null;
  const has = (s, l) => (s.langs || []).includes(l), N = l => {if (!LN[l]) {try {LN[l] = new Intl.DisplayNames(['ru'], {type: 'language'}).of(l)} catch (e) {}if (LN[l]) LN[l] = LN[l][0].toUpperCase() + LN[l].slice(1)}return LN[l] || l};

  async function open(a) {
    const my = M = {meta: {...a, cat: 'manga'}, sources: [], src: null, lang: '', chs: [], ci: 0, pg: 0, group: '', state: 'load', msg: 'Ищу главы на восьми сайтах…'};A.change();
    const d = await get(`/api/manga/info?id=${E(a.id)}&name=${E(a.name || '')}&russian=${E(a.russian || '')}`);if (M !== my) return;
    if (d.error) {M.state = 'err';M.msg = 'Ошибка: ' + d.error;A.change();return}
    M.meta = {...a, ...d, cat: 'manga', id: a.id};M.sources = (d.sources || []).map(s => ({...s, chs: {}}));
    const last = A.last(a.id), all = langs();
    const want = last && last.lang && all.includes(last.lang) ? last.lang : A.simple ? 'ru' : all.includes(pref()) ? pref() : all.includes('ru') ? 'ru' : all.includes('en') ? 'en' : all[0];
    await load(want, last)}
  const langs = () => {const o = ['ru', 'en'], l = [...new Set(M.sources.flatMap(s => s.langs || []))];return [...o.filter(x => l.includes(x)), ...l.filter(x => !o.includes(x)).sort((a, b) => N(a).localeCompare(N(b)))]};
  function chapters(s, l) {              // one request per site and language
    if (!s.chs[l]) s.chs[l] = get(`/api/manga/chapters?id=${E(s.id)}&lang=${E(l)}`).then(r => {const c = keys(Array.isArray(r) ? r : []);s['n:' + l] = c.length;if (M && M.sources.includes(s)) {if (M.lang === l) panel();A.change()}return c});
    return s.chs[l]}
  /* the site read last time if it answers, otherwise the one with the most chapters */
  async function load(lang, last, only) {
    const my = M, old = {src: M.src, lang: M.lang, chs: M.chs, ci: M.ci, pg: M.pg};
    M.state = 'load';M.msg = `Собираю главы: ${N(lang)}…`;M.lang = lang;A.change();
    const list = only ? [only] : M.sources.filter(s => has(s, lang)), keep = !only && last && last.lang === lang && list.find(s => s.id === last.srcid);
    const best = {s: null, c: []}, take = (s, c) => {if (c.length > best.c.length * 1.03) {best.s = s;best.c = c}};
    if (keep) {const c = await chapters(keep, lang);if (c.length) take(keep, c)}
    if (!best.s && list.length) {
      const all = list.map(s => chapters(s, lang));
      await Promise.race([Promise.all(all), new Promise(r => {let n = 0;const t = setInterval(() => {n++;if (n > 9 && list.some(s => s['n:' + lang] > 0) || n > 40) {clearInterval(t);r()}}, 500)})]);
      for (const s of list) if (s['n:' + lang] > 0) take(s, await s.chs[lang])}
    if (M !== my || M.lang !== lang) return false;
    if (!best.s) {
      const t = only ? 'На этом сайте глав нет' : `Глав на языке «${N(lang)}» не нашлось`;
      if (old.chs.length) {Object.assign(M, old, {state: 'ok'});A.toast(t + ' — оставляю как было');A.change();return false}
      const next = A.simple ? null : langs().find(l => l !== lang && (l === 'en' || l === 'ru') && !M.tried?.includes(l));
      if (next && !only) {(M.tried = M.tried || []).push(lang);return load(next, null)}
      M.state = 'none';M.msg = M.sources.length ? t + (A.simple ? '.' : '. Выберите другой язык или источник.') : 'Этой манги нет ни в одном источнике.';A.change();return false}
    M.src = best.s;M.chs = best.c;M.ci = 0;M.pg = 0;M.group = (last && last.group) || '';M.cont = false;
    if (last && last.n != null) {const k = at(best.c, last.n, last.vol);
      if (k >= 0) {const done = last.d && last.t >= last.d;M.cont = true;if (done && k < best.c.length - 1) M.ci = k + 1;else {M.ci = k;M.pg = done ? 0 : Math.max(0, (last.t || 1) - 1)}}}
    M.state = 'ok';M.msg = '';A.change();if (!A.simple) M.sources.filter(s => has(s, lang)).forEach(s => chapters(s, lang));return true}
  function at(chs, n, vol) {             // the same chapter on another site; when missing, the nearest one before it
    let k = chs.findIndex(c => String(c.n) === String(n) && vol && String(c.vol) === String(vol));if (k < 0) k = chs.findIndex(c => String(c.n) === String(n));
    if (k < 0 && isFinite(n)) for (let i = 0; i < chs.length; i++) if (+chs[i].n <= +n) k = i;return k}

  const here = () => {const c = M.chs[M.ci];return c ? {n: c.n, vol: c.vol, t: M.pg + 1, d: 0, lang: M.lang, group: M.group} : null};
  const fresh = (c, was) => {if (!c && !was && M && M.cont) {M.cont = false;A.change()}};      // nothing was read yet: the button must not say "continue"
  async function setLang(l) {pref(l);const h = here(), was = Reader.isOpen(), c = M.cont;if (was) Reader.busy('Ищу главы: ' + N(l));const ok = await load(l, h && {...h, lang: '', group: ''});fresh(c, was);if (was) read(M.ci, M.pg);return ok}
  async function setSource(i) {const s = M.sources[i], was = Reader.isOpen();if (!s) return;const h = here(), c = M.cont;if (was) Reader.busy(s.name);await load(has(s, M.lang) ? M.lang : s.langs[0], h && {...h, group: ''}, s);fresh(c, was);if (was) read(M.ci, M.pg)}
  const srcs = () => M.sources.map((s, i) => ({s, i})).filter(x => has(x.s, M.lang));
  const forReader = () => ({langs: A.simple ? [] : langs().map(l => [l, N(l)]), lang: M.lang, sources: A.simple ? [] : srcs().map(({s, i}) => ({name: s.name, count: s['n:' + M.lang], on: s === M.src, i}))});
  function panel() {if (Reader.isOpen()) Reader.update(forReader())}
  function read(ci, pg) {
    LOC = null;
    if (!M || !M.chs.length) return;if (ci != null) {M.ci = ci;M.pg = pg || 0}
    Reader.open({title: M.meta.russian || M.meta.name, chapters: M.chs, ci: M.ci, pg: M.pg, group: M.group, seen: A.seen(M.meta.id), long: /манхва|маньхуа|вебтун|webtoon|руманга|рукомикс/i.test(M.meta.kind || ''), ...forReader(),
      pick: {lang: setLang, source: k => setSource(srcs()[k].i)}})}
  /* chapters already on the disk are read without internet; the place is kept apart from the history */
  function readLocal(title, chs, ci) {
    LOC = title;let p = {};try {p = JSON.parse(localStorage.getItem('lm:' + title) || '{}')} catch (e) {}
    const same = ci == null || ci === p.ci;if (ci == null) ci = Math.min(p.ci || 0, chs.length - 1);
    Reader.open({title, chapters: chs.map(c => ({...c, title: '', versions: [{id: 'file:' + c.f, group: ''}]})), ci, pg: same ? p.pg || 0 : 0, group: '', seen: [], long: false, langs: [], lang: '', sources: [], pick: {}})}
  /* packs of 20 or 50 chapters for the title card */
  const send = l => ({title: M.meta.russian || M.meta.name, thumb: M.meta.thumb || M.meta.poster || '', lang: M.lang, sources: srcs().filter(x => x.s !== M.src).map(x => x.s.id),
    chapters: l.map(c => {const v = c.versions.find(x => x.group === M.group) || c.versions[0];return {id: v.id, n: c.n, k: c.k, vol: c.vol || '', alts: c.versions.filter(x => x !== v).map(x => x.id)}})});
  async function packs(box, force) {
    if (!M || !M.chs.length || M.state !== 'ok') {box.innerHTML = '';return}
    const my = M, t = M.meta.russian || M.meta.name;
    if (!DLD || DLD.t !== t || force) {const r = await get('/api/manga/local?title=' + E(t));if (M !== my) return;DLD = {t, chs: Array.isArray(r) && r[0] ? r[0].chapters : []}}
    const have = new Set(DLD.chs.map(c => c.k)), P = [];for (let i = 0; i < M.chs.length; i += PK) P.push(M.chs.slice(i, i + PK));
    box.innerHTML = `<div class="pk"><div class="r"><span>Скачать подборкой</span><div class="sgm">${[20, 50].map(n => `<button data-pk="${n}" class="${PK === n ? 'on' : ''}">по ${n} глав</button>`).join('')}</div></div><div class="pks">${P.map((l, i) => {const h = l.filter(c => have.has(c.k)).length;
      return `<button data-pi="${i}" class="${h === l.length ? 'ok' : ''}">${h === l.length ? '✓' : '⬇'} ${esc(l[0].k)}${l.length > 1 ? '–' + esc(l[l.length - 1].k) : ''}${h && h < l.length ? `<small>${h} из ${l.length}</small>` : ''}</button>`}).join('')}</div>${have.size ? '<div class="pkh">✓ — уже скачано, откроется без интернета</div>' : ''}</div>`;
    box.querySelectorAll('[data-pk]').forEach(b => {b.onclick = () => {PK = +b.dataset.pk;packs(box)}});
    box.querySelectorAll('[data-pi]').forEach(b => {b.onclick = async () => {
      const l = P[+b.dataset.pi];if (l.every(c => have.has(c.k))) return readLocal(t, DLD.chs, DLD.chs.findIndex(c => c.k === l[0].k));
      b.disabled = true;A.sendPack(send(l), chn(l.length))}})}
  function save(x, leaving) {if (LOC) {try {localStorage.setItem('lm:' + LOC, JSON.stringify({ci: x.ci, pg: x.t - 1}))} catch (e) {}return}
    if (!M || !M.src) return;M.ci = x.ci;M.pg = x.t - 1;M.group = x.group;M.cont = true;const m = M.meta;
    A.save({id: String(m.id), russian: m.russian, thumb: m.thumb || m.poster, cat: 'manga', kind: m.kind, year: m.year, n: x.n, vol: x.vol, t: x.t, d: x.d, srcid: M.src.id, lang: M.lang, group: x.group, sn: (M.chs[x.ci] || {}).k || ''}, leaving)}

  /* language and source rows for the title card (same look as in the player) */
  function rows() {
    if (!M || A.simple || !M.sources.length) return '';const l = langs(), oth = l.filter(x => x !== 'ru' && x !== 'en'), S = srcs();
    return `<div class="lng"><div class="r"><span>Язык</span><div class="sgm">${['ru', 'en'].map(x => `<button data-ml="${x}" class="${M.lang === x ? 'on' : ''}" ${l.includes(x) ? '' : 'disabled style="opacity:.4"'}>${N(x)}</button>`).join('')}${oth.length ? `<select data-mo aria-label="Другой язык"><option value="">${oth.includes(M.lang) ? '' : 'Другой…'}</option>${oth.map(x => `<option value="${esc(x)}" ${x === M.lang ? 'selected' : ''}>${esc(N(x))}</option>`).join('')}</select>` : ''}</div></div>
      ${S.length ? `<div class="r"><span>Источник</span><select data-ms aria-label="Источник">${S.map(({s, i}) => {const n = s['n:' + M.lang];return `<option value="${i}" ${s === M.src ? 'selected' : ''} ${n === 0 ? 'disabled' : ''}>${esc(s.name)} · ${n == null ? 'считаю главы…' : n ? chn(n) : 'пусто'}</option>`}).join('')}</select></div>` : ''}</div>`}
  function bind(b) {b.querySelectorAll('[data-ml]').forEach(x => {x.onclick = () => {if (x.dataset.ml !== M.lang) setLang(x.dataset.ml)}});
    const o = b.querySelector('[data-mo]'), s = b.querySelector('[data-ms]');if (o) o.onchange = () => o.value && setLang(o.value);if (s) s.onchange = () => setSource(+s.value)}
  const label = () => {if (!M || !M.chs.length) return '▶ Читать';const c = M.chs[M.ci];return M.cont ? `▶ Продолжить: глава ${c.k}${M.pg > 0 ? ', стр. ' + (M.pg + 1) : ''}` : `▶ Читать с ${M.chs[0].k} главы`};
  return {init(a) {A = a;Reader.init({phone: a.phone, simple: a.simple, toast: a.toast, full: a.full, save, download: a.download && (l => LOC ? A.toast('Эти главы уже скачаны') : a.download(l)), closed: () => {LOC = null;A.change();if (a.closed) a.closed()}})},
    open, read, readLocal, packs, send, rows, bind, label, setLang, setSource, chn, get cur() {return M}, stop() {M = null}, version: c => c.versions.find(x => x.group === M.group) || c.versions[0]}
})();

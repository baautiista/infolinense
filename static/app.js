/* InfoLinense Desk 4 — trabajo por fases: 1 Ordenar · 2 Redacción · 3 Revisar · 4 Publicar. */
const $ = s => document.querySelector(s);
let token = localStorage.getItem('infolinense_token') || '';
let view = 'sort', editorId = null, block = null, editorFrom = 'review';
let blobUrls = [];
const polling = {};
const cache = { photos: {}, article: {} };

const PRIO = [['urgent', 'Urgente'], ['today', 'Hoy'], ['this_week', 'Esta semana'], ['future', 'Más adelante']];  // (Mañana = esta semana, día siguiente)
const PRIO_LABEL = Object.fromEntries(PRIO);
const BLOCKS = ['Ayuntamiento', 'Licitaciones y edictos', 'Instituciones y empresas', 'Otros medios', 'Nacionales adaptables', 'Redes sociales'];
const SECTIONS = [['OBRAS', '#0150FE', '#fff'], ['CIUDAD', '#4F9AFC', '#fff'], ['GIBRALTAR', '#7249E0', '#fff'], ['SUCESOS', '#D02132', '#fff'],
  ['CULTURA', '#E72E79', '#fff'], ['DEPORTES', '#00AB4F', '#fff'], ['COMERCIO', '#FF8E1A', '#fff'], ['MEDIO AMBIENTE', '#62DBD1', '#061E5C'],
  ['POLÍTICA', '#08176E', '#fff'], ['SOCIEDAD', '#2756CD', '#fff'], ['PATRIMONIO', '#B9831E', '#fff'], ['AGENDA', '#FDE206', '#061E5C']];
let SEC = Object.fromEntries(SECTIONS.map(s => [s[0], s]));
async function loadSections() { try { const l = await api('/api/sections'); SECTIONS.length = 0; l.forEach(x => SECTIONS.push([x.name, x.background, x.color])); SEC = Object.fromEntries(SECTIONS.map(s => [s[0], s])) } catch (e) { } }
const STATUS = { draft: 'Borrador', review_ready: 'Revisada', approved: 'Aprobada', published: 'Publicada' };
const PHASES = [['sort', 'Ordenar'], ['writing', 'Redacción'], ['review', 'Revisar'], ['publish', 'Publicar']];
const KIND = { queja: 'Queja', propuesta: 'Propuesta', asociacion: 'Asociación' };
/* Medios: InfoLinense, El Cofrade Linense, Carnavalinense. Se filtra todo el panel por el medio elegido arriba. */
let BRANDS = [{ slug: 'infolinense', name: 'InfoLinense', short: 'InfoLinense', color: '#0150FE', text: '#fff', sections: [] }];
let BRAND = (() => { try { return localStorage.getItem('brand') || 'all' } catch (e) { return 'all' } })();
const brandOf = slug => BRANDS.find(b => b.slug === (slug || 'infolinense')) || BRANDS[0];
function brandBadge(slug) { const b = brandOf(slug); return BRANDS.length > 1 ? `<span class="brand" style="background:${b.color};color:${b.text || '#fff'}">${esc(b.short)}</span>` : '' }
function netBrand() { return BRAND === 'all' ? 'infolinense' : BRAND }
function drawBrandBar() {
  const bar = $('#brandBar'); if (!bar) return;
  bar.innerHTML = [{ slug: 'all', short: 'Todos', color: '#061E5C' }, ...BRANDS].map(b => `<button class="bchip ${b.slug === BRAND ? 'on' : ''}" data-b="${b.slug}" style="--c:${b.color}">${esc(b.short)}</button>`).join('');
  bar.querySelectorAll('[data-b]').forEach(x => x.onclick = () => { BRAND = x.dataset.b; try { localStorage.setItem('brand', BRAND) } catch (e) { } drawBrandBar(); block = null; render(); counts() });
}
async function loadBrands() { try { BRANDS = await api('/api/brands') } catch (e) { } if (BRAND !== 'all' && !BRANDS.some(b => b.slug === BRAND)) BRAND = 'all'; drawBrandBar() }

/* ---------- utilidades ---------- */
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m])) }
function safeUrl(s) { try { const u = new URL(s); return ['http:', 'https:'].includes(u.protocol) ? esc(u.href) : '#' } catch { return '#' } }
function jparse(s, d) { try { return JSON.parse(s || '') ?? d } catch { return d } }
function host(u) { try { return new URL(u).hostname.replace('www.', '') } catch { return '' } }
function toast(t) { const el = $('#toast'); el.textContent = t; el.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => el.hidden = true, 3200) }
function ago(iso) {
  if (!iso) return '';
  const d = new Date(iso), now = new Date(), min = Math.round((now - d) / 60000);
  if (/T09:00:00(\.000)?(\+00:00|Z)$/.test(iso)) {  // solo se conoce el día (edictos, licitaciones, boletines)
    return isToday(iso) ? 'hoy' : d.toLocaleDateString('es-ES', { timeZone: 'Europe/Madrid', day: 'numeric', month: 'short', year: d.getFullYear() !== now.getFullYear() ? 'numeric' : undefined });
  }
  if (min < 60) return `hace ${Math.max(1, min)} min`;
  if (min < 600) return `hace ${Math.round(min / 60)} h`;
  const day = d.toLocaleDateString('es-ES', { timeZone: 'Europe/Madrid' }) === now.toLocaleDateString('es-ES', { timeZone: 'Europe/Madrid' }) ? 'hoy'
    : d.toLocaleDateString('es-ES', { timeZone: 'Europe/Madrid', day: 'numeric', month: 'short' });
  return `${day} ${d.toLocaleTimeString('es-ES', { timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit' })}`;
}
function isToday(iso) { return iso && new Date(iso).toLocaleDateString('es-ES', { timeZone: 'Europe/Madrid' }) === new Date().toLocaleDateString('es-ES', { timeZone: 'Europe/Madrid' }) }
function secBadge(name, brand) { if (brand && brand !== 'infolinense') { const b = brandOf(brand); return name ? `<span class="sec" style="background:${b.color};color:${b.text || '#fff'}">${esc(name)}</span>` : '' } const s = SEC[name] || SEC.CIUDAD; return `<span class="sec" style="background:${s[1]};color:${s[2]}">${esc(s[0])}</span>` }
const wait = ms => new Promise(r => setTimeout(r, ms));

const BRANDED = /^\/api\/(sort-queue|drafting|to-publish|review|workflow|candidates|articles)(\?|$)/;
async function request(url, opt = {}) {
  if (BRAND !== 'all' && (!opt.method || opt.method === 'GET') && BRANDED.test(url)) url += (url.includes('?') ? '&' : '?') + 'brand=' + encodeURIComponent(BRAND);
  const headers = { ...(opt.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...(token ? { Authorization: `Bearer ${token}` } : {}) };
  const r = await fetch(url, { ...opt, headers });
  if (r.status === 401 && url !== '/api/auth/login') { logout(); throw new Error('La sesión ha caducado') }
  if (!r.ok) { let d = await r.text(); try { d = JSON.parse(d).detail || d } catch { } const error = new Error(typeof d === 'string' ? d : JSON.stringify(d)); error.status = r.status; throw error }
  return r;
}
async function api(url, opt) { const r = await request(url, opt); return r.headers.get('content-type')?.includes('json') ? r.json() : r.text() }
async function blobUrl(url) { const u = URL.createObjectURL(await (await request(url)).blob()); blobUrls.push(u); return u }
async function download(url, name) { try { const a = document.createElement('a'); a.href = await blobUrl(url); a.download = name; a.click() } catch (e) { toast(e.message) } }

/* ---------- sesión y navegación ---------- */
function logout() { token = ''; localStorage.removeItem('infolinense_token'); $('#app').hidden = true; $('#login').hidden = false }
$('#loginForm').onsubmit = async e => {
  e.preventDefault(); $('#loginError').textContent = '';
  try { token = (await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ password: $('#password').value }) })).token; localStorage.setItem('infolinense_token', token); $('#password').value = ''; start() }
  catch (err) { $('#loginError').textContent = err.message }
};
async function start() {
  $('#login').hidden = true; $('#app').hidden = false;
  await Promise.all([loadBrands(), loadSections()]);
  const h = location.hash.slice(1);
  if (h) return go(h);
  // Al abrir: directamente la bandeja de noticias pendientes de decisión.
  go('inbox')
}
document.querySelectorAll('.tabs button').forEach(b => b.onclick = () => go(b.dataset.view));
$('#settingsBtn').onclick = () => go('settings');
$('#backBtn').onclick = () => go(editorFrom);
window.onhashchange = () => { const h = location.hash.slice(1); if (h && h !== currentHash()) go(h, true) };
let inboxFocus = null;
function currentHash() { return view === 'editor' ? `editor/${editorId}` : view }
function go(target, fromHash) {
  const [v, id] = target.split('/');
  if (view !== 'editor' && v === 'editor') editorFrom = view === 'settings' ? 'review' : view;
  view = ['inbox', 'specials', 'calendar', 'sort', 'writing', 'review', 'publish', 'settings', 'editor', 'upload', 'agenda', 'stats', 'topics', 'efemerides'].includes(v) ? v : 'inbox';
  document.body.classList.toggle('ib-mode', view === 'inbox');
  inboxFocus = view === 'inbox' && id ? Number(id) : null;
  document.body.classList.toggle('wide', view === 'review');
  document.body.classList.toggle('editing', view === 'editor');
  editorId = view === 'editor' ? Number(id) : null;
  if (!fromHash) location.hash = currentHash();
  document.querySelectorAll('.tabs button').forEach(b => b.classList.toggle('on', b.dataset.view === (view === 'editor' ? editorFrom : view === 'agenda' || view === 'topics' ? 'sort' : view === 'stats' ? 'publish' : view === 'calendar' ? 'inbox' : view)));
  $('#title').textContent = { inbox: 'Redacción IA', specials: 'Producciones especiales', calendar: 'Calendario', sort: 'Ordenar', writing: 'Redacción', review: 'Revisar', publish: 'Publicar', settings: 'Ajustes', editor: 'Noticia', upload: 'Subir noticia', agenda: 'Agenda', stats: 'Estadísticas', topics: 'Temas', efemerides: 'Efemérides Linenses' }[view];
  $('#backBtn').hidden = view !== 'editor';
  $('#scanBtn').hidden = view !== 'sort';
  $('#scanBtn').title = BRAND === 'cofrade' ? 'Consulta las fuentes y los resultados de Facebook disponibles. Las extracciones de pago están desactivadas por defecto.' : 'Buscar noticias nuevas';
  render(); counts();
}
async function counts() {
  try {
    const w = await api('/api/workflow');
    let ib = ''; try { ib = (await api('/api/inbox?brand=' + encodeURIComponent(BRAND === 'all' ? '' : BRAND))).items.length } catch { }
    const n = { inbox: ib, sort: w.sort, writing: w.drafting, review: w.review, publish: w.publish };
    document.querySelectorAll('.tabs button').forEach(b => { const c = b.querySelector('.n'); if (c) c.textContent = n[b.dataset.view] || '' });
  } catch { }
}
async function render() {
  blobUrls.forEach(URL.revokeObjectURL); blobUrls = [];
  const v = $('#view'); v.innerHTML = '<p class="empty">Cargando…</p>'; window.scrollTo(0, 0);
  try { await ({ inbox: x => inboxView(x, inboxFocus), specials: specialsView, calendar: calendarView, sort: sortView, writing: writingView, review: reviewView, publish: publishView, settings, editor, upload: uploadView, agenda: agendaView, stats: statsView, topics: topicsView, efemerides: efemView }[view])(v) }
  catch (e) { if (token) v.innerHTML = `<p class="empty">${esc(e.message)}</p>` }
}
function nextPhase(label, target, note = '') { return `<div class="next"><p>${note}</p><button class="btn primary" onclick="go('${target}')">${label}</button></div>` }

/* ---------- Fase 1: Ordenar ---------- */
// Buscar: la búsqueda va en segundo plano y las tarjetas aparecen según llegan (primero Ayuntamiento, edictos y licitaciones)
$('#scanBtn').onclick = async () => {
  const b = $('#scanBtn'); b.disabled = true; b.textContent = 'Buscando…';
  try {
    const r = await api('/api/scan?brand=' + encodeURIComponent(BRAND), { method: 'POST' });
    if (!r.started) toast('Ya hay una búsqueda en marcha: van llegando');
    let shown = 0;
    const tick = async () => {
      let st; try { st = await api('/api/scan/status') } catch (e) { st = { busy: false } }
      if (st.busy) {
        const progress = st.total ? ' · ' + (st.checked || 0) + '/' + st.total + ' fuentes · ' + (st.added || 0) + ' nuevas' : '';
        b.textContent = 'Buscando: ' + (st.phase || '…') + progress;
      }
      if ((st.added || 0) > shown || !st.busy) { shown = st.added || 0; if (view === 'sort' && !document.querySelector('.sheet') && Date.now() - lastAct > 6000) render(); counts() }
      if (st.busy) setTimeout(tick, 3000);
      else {
        b.disabled = false; b.textContent = 'Buscar';
        const failures = st.errors?.length ? ' · ' + st.errors.length + ' fuentes con error' : '';
        toast('Búsqueda terminada: ' + (st.added || 0) + ' nuevas' + failures);
        if (st.errors?.length) toast(st.errors[0]);
      }
    };
    setTimeout(tick, 1500);
  } catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Buscar' }
};
let queue = [], groups = BLOCKS;
let queueSearch = '', newsSearchBusy = false, newsSearchNote = '', newsSearchError = false;
// Cofrade y Carnaval se ordenan por sus fuentes (cada hermandad, cada web…), no por los bloques de InfoLinense.
const ownBrand = () => BRAND !== 'all' && BRAND !== 'infolinense';
async function sortView(v) {
  const [q, srcs] = await Promise.all([api('/api/sort-queue'), ownBrand() ? api('/api/sources').catch(() => []) : Promise.resolve([])]);
  queue = q;
  try {
    const [labels, ag] = await Promise.all([queue.length ? api('/api/topics/labels?ids=' + queue.slice(0, 300).map(n => n.id).join(',')) : {}, api('/api/agenda?days=7')]);
    queue.forEach(n => { n.topics = labels[n.id] || [] }); sortAgenda = ag.items || [];
  } catch (e) { sortAgenda = [] }
  if (ownBrand()) {
    const brandSources = srcs.filter(x => (x.brand || 'infolinense') === BRAND);
    const activeNames = brandSources.filter(x => x.active).map(x => x.name);
    const queuedNames = [...new Set(queue.map(n => n.source_name).filter(name => activeNames.includes(name)))];
    queue.forEach(n => { n.group = queuedNames.includes(n.source_name) ? n.source_name : 'Otras fuentes' });
    groups = [...queuedNames, 'Otras fuentes'];
  } else {
    groups = BLOCKS;
  }
  drawSort(v);
}
let sortAgenda = [], onlyCarousel = false;
// Franja de agenda en Ordenar: lo que llega esta semana (para preparar la previa) y acceso a temas y agenda
function agendaStrip() {
  const items = sortAgenda.slice(0, 6);
  return `<section class="agenda-strip"><div class="as-head"><h2>Esta semana</h2><div class="row"><a class="btn small" href="#topics">Temas que sigues</a><a class="btn small lime" href="#agenda">Agenda</a></div></div>
    ${items.length ? `<div class="as-list">${items.map(e => `<a class="as-item" href="#agenda"><b>${esc(dayTitle(e.day)[0])}${e.time ? ' · ' + esc(e.time) : ''}</b><span>${esc(e.title)}</span></a>`).join('')}</div>` : '<p class="muted small">Nada en la agenda estos días. Se rellena sola con las noticias que anuncian fechas.</p>'}</section>`;
}
function searchFold(value) { return String(value || '').toLocaleLowerCase('es').normalize('NFD').replace(/[\u0300-\u036f]/g, '') }
function searchWidget() {
  return '<section class="sort-search"><form id="newsSearchForm" role="search">'
    + '<label for="newsQuery">Buscar noticias</label>'
    + '<div class="row"><input id="newsQuery" type="search" value="' + esc(queueSearch) + '" placeholder="Tema, titular o medio" autocomplete="off" ' + (newsSearchBusy ? 'disabled' : '') + '>'
    + '<button class="btn small primary" type="submit" ' + (newsSearchBusy || queueSearch.trim().length < 3 ? 'disabled' : '') + '>'
    + (newsSearchBusy ? '<span class="spin"></span> Buscando…' : 'Buscar en la web') + '</button></div>'
    + '<p class="muted small">Al escribir filtras el radar. «Buscar en la web» consulta noticias recientes y añade al radar las que afectan a La Línea. Si pegas el enlace de una noticia, te dice dónde está o la añade.</p>'
    + (newsSearchNote ? '<p class="small ' + (newsSearchError ? 'error' : 'muted') + '">' + esc(newsSearchNote) + '</p>' : '')
    + '</form></section>'
    + (queueSearch.trim() ? '<p class="sort-count muted small">' + filteredQueueCount() + ' noticias coinciden con la búsqueda</p>' : '');
}
// Para ChatGPT: las noticias de Publicar sin publicar ni programar (con su ID). Luego se sube en lote lo redactado.
// Para Canva: un solo diseño con todas las noticias subidas en lote (titular y entradilla, sin imagen).
function gptWidget() {
  return `<section class="gpt-export"><div><b>Para ChatGPT</b><span class="muted small"> · las noticias de Publicar sin publicar ni programar</span></div>
    <div class="row wrap"><button type="button" class="btn small" id="gptCopy">Copiar</button><button type="button" class="btn small" id="gptTxt">Descargar .txt</button>
    <button type="button" class="btn small primary" id="gptUp">Subir lo redactado (en lote)</button></div></section>
    <section class="gpt-export"><div><b>Para Canva</b><span class="muted small"> · un solo diseño con todas las noticias subidas en lote (titular y entradilla, sin imagen)</span></div>
    <div class="row wrap"><button type="button" class="btn small" id="canvaBatch">Crear el diseño en Canva</button><span class="muted small" id="canvaBatchOut"></span></div></section>`;
}
function armGpt(v) {
  const qs = () => `brand=${encodeURIComponent(BRAND)}`;
  v.querySelector('#gptCopy').onclick = async () => {
    try {
      const r = await api('/api/export/chatgpt?' + qs() + '&t=' + Date.now());
      if (!r.count) return toast('No hay noticias en Publicar sin publicar ni programar');
      try { await navigator.clipboard.writeText(r.text) }
      catch (e) { const t = document.createElement('textarea'); t.value = r.text; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove() }
      toast(`Copiadas ${r.count} noticias sin programar` + (r.scheduled ? ` (${r.scheduled} programadas no se copian)` : '') + ': pégalas en ChatGPT');
    } catch (e) { toast(e.message) }
  };
  v.querySelector('#gptTxt').onclick = () => download('/api/export/chatgpt?download=1&t=' + Date.now() + '&' + qs(), `noticias-chatgpt-${new Date().toISOString().slice(0, 10)}.txt`);
  v.querySelector('#gptUp').onclick = () => {
    const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
    sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Subir en lote"><h2>Subir lo que ha redactado ChatGPT</h2>
      <p class="muted small">Pega aquí la respuesta entera (o elige el .txt). Cada noticia se rellena por su ID: medio, sección, titular, entradilla y texto.</p>
      <textarea id="batchText" rows="12" placeholder="ID: 123&#10;MEDIO: InfoLinense&#10;SECCIÓN: …&#10;TITULAR: …&#10;ENTRADILLA: …&#10;TEXTO: …"></textarea>
      <label><input type="checkbox" id="createDrafts"> Crear borradores para ID vacío, NUEVO o fecha con sufijo (20270109-01)</label>
      <p class="muted small">Separa las altas de los cambios en noticias existentes. Reutiliza la misma referencia si reintentas el envío. No se publica nada.</p>
      <input type="file" id="batchFile" accept=".txt,text/plain">
      <div class="row"><button class="btn" id="bNo">Cancelar</button><button class="btn primary" id="bOk">Subir</button></div><div id="bOut"></div></div>`;
    document.body.appendChild(sheet);
    sheet.onclick = e => { if (e.target === sheet) sheet.remove() };
    sheet.querySelector('#bNo').onclick = () => sheet.remove();
    sheet.querySelector('#batchFile').onchange = async e => { const f = e.target.files[0]; if (f) sheet.querySelector('#batchText').value = await f.text() };
    sheet.querySelector('#bOk').onclick = async e => {
      const b = e.target; b.disabled = true; b.textContent = 'Subiendo…';
      try {
        const r = await api('/api/import/chatgpt', { method: 'POST', body: JSON.stringify({ create_new: sheet.querySelector('#createDrafts').checked, text: sheet.querySelector('#batchText').value }) });
        sheet.querySelector('#bOut').innerHTML = `<p><b>${r.created?.length ? 'Borradores creados · ' + r.created.map(esc).join(', ') + '. ' : ''}${r.updated} actualizadas${r.merged && r.merged.length ? `, ${r.merged.length} unidas a otras` : ''}.</b> ${r.ids?.length ? 'Revisa el contenido antes de diseñar.' : 'No se ha guardado ninguna noticia.'}</p>${r.errors.length ? `<p class="error small">${r.errors.map(esc).join('<br>')}</p>` : ''}`;
        b.textContent = r.errors.length ? 'Reintentar' : 'Hecho'; b.disabled = !r.errors.length; counts();
      } catch (er) { toast(er.message); b.disabled = false; b.textContent = 'Subir' }
    };
  };
  v.querySelector('#canvaBatch').onclick = async e => {
    const b = e.target, out = v.querySelector('#canvaBatchOut'); b.disabled = true;
    const show = r => {
      if (r.error) { out.innerHTML = `<span class="error">${esc(r.error)}</span>`; return }
      const x = r.result;
      if (!x) return;
      out.innerHTML = `<a class="btn small primary" href="${safeUrl(x.url)}" target="_blank" rel="noopener">Abrir en Canva (${x.pages} noticias)</a>${r.total && x.pages < r.total ? `<p class="error small">Faltan ${r.total - x.pages} de ${r.total}.</p>` : ''}${x.errors.length ? `<p class="error small">No se pudieron añadir: ${x.errors.map(esc).join('<br>')}</p>` : ''}`;
      window.open(x.url, '_blank', 'noopener');
    };
    try {
      let r = await api('/api/canva/batch?' + qs(), { method: 'POST' });
      while (r.busy) {
        b.textContent = `${r.phase || 'Creando'}… ${r.done}/${r.total}`;
        await new Promise(ok => setTimeout(ok, 3000));
        r = await api('/api/canva/batch');
      }
      show(r);
    } catch (er) { toast(er.message) }
    b.disabled = false; b.textContent = 'Crear el diseño en Canva';
  };
}
function filteredQueueCount() {
  const words = searchFold(queueSearch).trim().split(/\s+/).filter(Boolean);
  return queue.filter(n => {
    const text = searchFold([n.title, n.excerpt, n.source_name, n.outlet, n.local_angle].join(' '));
    return words.every(word => text.includes(word));
  }).length;
}
function drawSort(v = $('#view')) {
  const words = searchFold(queueSearch).trim().split(/\s+/).filter(Boolean);
  const filtered = queue.filter(n => {
    const text = searchFold([n.title, n.excerpt, n.source_name, n.outlet, n.local_angle].join(' '));
    return words.every(word => text.includes(word)) && (!onlyCarousel || n.format === 'carousel');
  });
  const nCar = queue.filter(n => n.format === 'carousel').length;
  const count = g => filtered.filter(n => n.group === g).length;
  if (!block || !groups.includes(block) || !count(block)) block = groups.find(count) || groups[0];
  const items = filtered.filter(n => n.group === block);
  const n = items[0];
  const shown = ownBrand() ? groups.filter(count) : groups;
  v.innerHTML = `<div class="chips scroll blocks"><button class="chip ${onlyCarousel ? 'on' : ''}" id="onlyCar" ${nCar || onlyCarousel ? '' : 'disabled'}>Solo carruseles <b>${nCar}</b></button>${shown.map(g => `<button class="chip ${g === block ? 'on' : ''}" data-g="${esc(g)}" ${count(g) ? '' : 'disabled'}>${esc(g)} <b>${count(g)}</b></button>`).join('')}</div>
    ${n ? `<div class="deck" id="deck">${items[2] ? '<div class="swipe ghost g2"></div>' : ''}${items[1] ? '<div class="swipe ghost"></div>' : ''}${swipeCard(n)}</div>
      <div class="deck-actions"><button class="round no" id="noBtn" aria-label="No sirve" title="No sirve (←)">✕</button>
        <span class="deck-count">${items.length} ${items.length === 1 ? 'queda' : 'quedan'}</span>
        <button class="round yes" id="yesBtn" aria-label="Sirve" title="Sirve (→)">✓</button></div>
      <p class="deck-hint">Desliza a la derecha si sirve y a la izquierda si no.</p>`
    : queue.length ? '' : `<p class="empty">Todo ordenado. Pulsa «Buscar» para traer noticias nuevas.</p>${nextPhase('Ir a Redacción', 'writing', 'Las marcadas te esperan en Redacción para que las rellenes.')}`}`;
  v.insertAdjacentHTML('afterbegin', agendaStrip() + searchWidget() + gptWidget());
  armGpt(v);
  const input = v.querySelector('#newsQuery');
  input.oninput = e => {
    const position = e.target.selectionStart;
    queueSearch = e.target.value;
    drawSort(v);
    const next = v.querySelector('#newsQuery');
    next.focus(); next.setSelectionRange(position, position);
  };
  v.querySelector('#newsSearchForm').onsubmit = async e => {
    e.preventDefault();
    const query = queueSearch.trim();
    if (query.length < 3 || newsSearchBusy) return;
    newsSearchBusy = true; newsSearchError = false; newsSearchNote = 'Buscando «' + query + '» en noticias recientes…'; drawSort(v);
    try {
      const result = await api('/api/news/search', { method: 'POST', body: JSON.stringify({ query }) });
      newsSearchNote = result.note ? result.note : result.added
        ? 'Se añadieron ' + result.added + ' noticias nuevas; ' + result.seen + ' resultados consultados.'
        : 'Se consultaron ' + result.seen + ' resultados; no hay noticias locales nuevas para este tema.';
      await sortView(v);
      if (result.added) toast('Añadidas ' + result.added + ' noticias al radar');
    } catch (e) {
      newsSearchError = true; newsSearchNote = e.message;
    } finally {
      newsSearchBusy = false; drawSort(v);
    }
  };
  v.querySelectorAll('[data-g]').forEach(b => b.onclick = () => { block = b.dataset.g; drawSort(v) });
  const oc = v.querySelector('#onlyCar'); if (oc) oc.onclick = () => { onlyCarousel = !onlyCarousel; drawSort(v) };
  if (!n && queueSearch.trim()) {
    v.querySelectorAll('.empty,.next').forEach(el => el.remove());
    const empty = document.createElement('p'); empty.className = 'empty';
    empty.textContent = 'No hay noticias del radar que coincidan. Cambia las palabras o busca el tema en la web.';
    v.appendChild(empty);
  }
  if (n) armDeck(n);
}
function special(n) { const t = `${n.title} ${n.excerpt || ''} ${n.source_name || ''}`.toLowerCase(); if (n.source_kind === 'procurement' || /licitaci|contrataci|adjudicaci/.test(t)) return 'Licitación'; if (n.source_kind === 'edictos' || n.source_kind === 'bop' || /edicto/.test(t)) return 'Edicto'; if (/exclusiv/.test(t)) return 'Exclusiva'; return '' }
// Nacional adaptable: ficha con el vínculo local, el enfoque, lo comprobado y lo que falta por comprobar
function adaptFicha(n) {
  const c = jparse(n.adapt_json, null); if (!c) return '';
  return `<div class="adapt"><p class="adapt-state ${c.estado}">${c.estado === 'confirmada' ? 'Adaptación confirmada' : 'Pendiente de investigación'}</p>
    <p><b>Por qué se adapta a La Línea:</b> ${esc(c.por_que)}</p>
    ${c.enfoque || c.titular ? `<p><b>Enfoque propuesto:</b> ${esc(c.enfoque || '')}${c.titular ? ` <i>«${esc(c.titular)}»</i>` : ''}</p>` : ''}
    ${c.comprobado && c.comprobado.length ? `<p><b>Datos comprobados:</b></p><ul>${c.comprobado.map(x => `<li>${esc(x.dato)} <a href="${safeUrl(x.fuente)}" target="_blank" rel="noopener">fuente</a></li>`).join('')}</ul>` : ''}
    ${c.comprobar && c.comprobar.length ? `<p><b>Hay que comprobar:</b></p><ul>${c.comprobar.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
    <button type="button" class="btn small primary" onclick="sendAdapt(${n.id})">Enviar a Redacción</button></div>`;
}
window.sendAdapt = id => { flyOut(1); setTimeout(() => decide(id, 'today'), 220) };
// Formato de la noticia: normal, carrusel o vídeo (+ estado de producción del carrusel)
const FMT = { post: 'Normal', carousel: 'Carrusel', video: 'Vídeo' }, CSTATE = { pendiente: 'Pendiente', en_diseno: 'En diseño', terminado: 'Terminado' };
function fmtBadge(r) {
  const f = r.format || 'post'; if (f === 'post') return '';
  return `<span class="fmt ${f}">${FMT[f]}${f === 'carousel' ? ' · ' + (CSTATE[r.carousel_state || 'pendiente']) : ''}</span>`;
}
function formatPicker(cid, r, compact) {
  const f = r.format || 'post';
  return `<div class="fmt-pick" data-fcid="${cid}">${Object.entries(FMT).map(([k, n]) => `<button type="button" class="fchip ${f === k ? 'on' : ''}" data-fmt="${k}">${n}</button>`).join('')}
    ${f === 'carousel' ? `<select class="fstate" aria-label="Estado del carrusel">${Object.entries(CSTATE).map(([k, n]) => `<option value="${k}" ${(r.carousel_state || 'pendiente') === k ? 'selected' : ''}>${n}</option>`).join('')}</select>` : ''}
    ${!compact && r.format_reason && r.format_by !== 'manual' ? `<span class="muted small">${r.format_by === 'ia' ? 'La IA recomienda' : 'Sugerido'}: ${esc(r.format_reason)}</span>` : ''}</div>`;
}
document.addEventListener('click', async e => {
  const b = e.target.closest('.fmt-pick [data-fmt]'); if (!b) return;
  e.stopPropagation(); const box = b.closest('.fmt-pick');
  try { await api(`/api/candidates/${box.dataset.fcid}/format`, { method: 'POST', body: JSON.stringify({ format: b.dataset.fmt }) }); const n = queue.find(x => x.id === +box.dataset.fcid); if (n) { n.format = b.dataset.fmt; n.format_by = 'manual'; if (b.dataset.fmt === 'carousel' && !n.carousel_state) n.carousel_state = 'pendiente' } toast('Formato: ' + FMT[b.dataset.fmt]); view === 'sort' ? drawSort() : render() } catch (er) { toast(er.message) }
}, true);
document.addEventListener('change', async e => {
  const sel = e.target.closest('.fmt-pick .fstate'); if (!sel) return;
  const box = sel.closest('.fmt-pick');
  try { await api(`/api/candidates/${box.dataset.fcid}/format`, { method: 'POST', body: JSON.stringify({ carousel_state: sel.value }) }); const n = queue.find(x => x.id === +box.dataset.fcid); if (n) n.carousel_state = sel.value; toast('Carrusel: ' + CSTATE[sel.value]) } catch (er) { toast(er.message) }
});
// Actualización de algo ya visto; primicia = fuente oficial y ningún medio lo ha publicado todavía
function extraFlags(n) {
  const upd = n.update_of || String(n.local_angle || '').startsWith('ACTUALIZACIÓN');
  const scoop = (n.source_official || /^Primarias|^Ayuntamiento|Licitaciones|Edictos|BOE|BOP/i.test(n.source_name || '')) && !(n.links || []).length;
  return (upd ? '<span class="flag upd">Actualización</span>' : '') + (scoop ? '<span class="flag scoop">Primicia: ningún medio lo ha publicado</span>' : '');
}
function swipeCard(n) {
  const sp = special(n), img = n.image_hint && /^https?:/.test(n.image_hint) ? n.image_hint : '';
  const text = n.local_angle && !n.local_angle.startsWith('ENFOQUE') && !n.local_angle.startsWith('ACTUALIZACIÓN') ? n.local_angle : (n.excerpt && n.excerpt !== n.title ? n.excerpt.slice(0, 280) : '');
  return `<article class="swipe front ${img ? '' : 'noimg'}" id="fc" data-id="${n.id}" tabindex="0" aria-label="${esc(n.title)}">
    <span class="stamp yes">SIRVE</span><span class="stamp no">NO SIRVE</span>
    ${img ? `<div class="pic"><img src="${safeUrl(img)}" alt="" referrerpolicy="no-referrer" draggable="false" onerror="this.parentElement.style.display='none';this.parentElement.nextElementSibling.style.display='flex'"></div>` : ''}
    <div class="band" style="--bc:${brandOf(n.brand).color};${img ? 'display:none' : ''}"><div class="tag">${brandBadge(n.brand)}${sp ? `<span class="flag">${sp}</span>` : ''}${extraFlags(n)}${n.social_type ? `<span class="kind ${n.social_type}">${KIND[n.social_type] || ''}</span>` : ''}</div>
      <b>${esc(n.outlet || n.source_name || host(n.url))}</b><span>${n.date_iso ? ago(n.date_iso) : 'sin fecha'}${(n.links || []).length ? ` · y ${n.links.length} ${n.links.length === 1 ? 'fuente más' : 'fuentes más'}` : ''}</span></div>
    <div class="body">
      ${img ? `<div class="meta">${brandBadge(n.brand)}${extraFlags(n)}${n.social_type ? `<span class="kind ${n.social_type}">${KIND[n.social_type] || ''}</span>` : ''}${sp ? `<span class="flag">${sp}</span>` : ''}<span class="src">${esc(n.outlet || n.source_name || host(n.url))}${(n.links || []).length ? ` +${n.links.length}` : ''}</span><span>${n.date_iso ? ago(n.date_iso) : 'sin fecha'}</span></div>` : ''}
      <h2>${esc(n.title)}</h2>
      ${n.adapt_json ? adaptFicha(n) : text ? `<p class="angle">${esc(text)}</p>` : ''}
      ${formatPicker(n.id, n)}
      ${(n.topics || []).length ? `<p class="topic-tags">${n.topics.map(t => `<span class="topic-tag">Sigues: ${esc(t)}</span>`).join('')}</p>` : ''}
      <div class="foot"><a class="link" href="${safeUrl(n.url)}" target="_blank" rel="noopener noreferrer">Ver la fuente</a><button class="link follow" type="button" onclick="followSheet(${n.id})">Seguir tema</button>
        ${(n.links || []).length ? `<span class="muted small">También: ${n.links.map(l => esc(l.outlet || l.source_name || host(l.url))).join(', ')}</span>` : ''}</div>
    </div></article>`;
}
// Gesto de deslizar: derecha = sirve (y se elige cuándo), izquierda = no sirve.
function armDeck(n) {
  const card = $('#fc'); if (!card) return;
  const yes = card.querySelector('.stamp.yes'), no = card.querySelector('.stamp.no');
  let x0 = null, dx = 0, id = null;
  const paint = () => { card.style.transform = `translateX(${dx}px) rotate(${dx / 18}deg)`; yes.style.opacity = Math.max(0, Math.min(1, dx / 90)); no.style.opacity = Math.max(0, Math.min(1, -dx / 90)) };
  card.onpointerdown = e => { if (e.target.closest('a,button,select')) return; x0 = e.clientX; id = e.pointerId; card.setPointerCapture(id); card.classList.add('dragging') };
  card.onpointermove = e => { if (x0 === null) return; dx = e.clientX - x0; paint() };
  const end = () => {
    if (x0 === null) return; x0 = null; card.classList.remove('dragging');
    if (dx > 100) swipeYes(n); else if (dx < -100) swipeNo(n); else { dx = 0; paint() }
  };
  card.onpointerup = end; card.onpointercancel = end;
  $('#noBtn').onclick = () => swipeNo(n);
  $('#yesBtn').onclick = () => swipeYes(n);
}
function flyOut(dir) { const c = $('#fc'); if (!c) return; c.style.transform = `translateX(${dir * 140}%) rotate(${dir * 18}deg)`; c.style.opacity = '0' }
function resetCard() { const c = $('#fc'); if (!c) return; c.style.transform = ''; c.style.opacity = ''; c.querySelectorAll('.stamp').forEach(s => s.style.opacity = 0) }
function swipeNo(n) { flyOut(-1); setTimeout(() => decide(n.id, 'no_interest'), 220) }
function swipeYes(n) {
  flyOut(1);
  const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
  const opts = [['urgent', 'Urgente', 'ahora mismo'], ['today', 'Hoy', 'en la parrilla de hoy'], ['tomorrow', 'Mañana', ''], ['this_week', 'Esta semana', ''], ['future', 'Más adelante', '']];
  sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="¿Cuándo?"><h2>¿Cuándo la publicamos?</h2><p class="muted small">${esc(n.title)}</p>
    <div class="prio">${opts.map(([k, t, h]) => `<button class="btn ${k === 'urgent' ? 'urgent' : k === 'today' ? 'today' : ''}" data-p="${k}">${t}${h ? `<small>${h}</small>` : ''}</button>`).join('')}</div>
    <div class="row"><button class="btn" id="pCancel">Volver</button></div></div>`;
  document.body.appendChild(sheet);
  const close = () => { sheet.remove(); resetCard() };
  sheet.onclick = e => { if (e.target === sheet) close() };
  sheet.querySelector('#pCancel').onclick = close;
  sheet.querySelectorAll('[data-p]').forEach(b => b.onclick = () => { sheet.remove(); decide(n.id, b.dataset.p) });
  setTimeout(() => sheet.querySelector('[data-p="today"]').focus(), 50);
}
document.addEventListener('keydown', e => {
  if (view !== 'sort' || document.querySelector('.sheet-bg') || /INPUT|TEXTAREA|SELECT/.test((e.target.tagName || ''))) return;
  const n = queue.find(x => x.id === Number(($('#fc') || {}).dataset?.id));
  if (!n) return;
  if (e.key === 'ArrowLeft') swipeNo(n); else if (e.key === 'ArrowRight') swipeYes(n);
});
const PRIO_SAY = { urgent: 'Urgente', today: 'Hoy', tomorrow: 'Mañana', this_week: 'Esta semana', future: 'Más adelante' };
let lastAct = 0;
window.decide = async (id, p) => {
  lastAct = Date.now();
  try {
    await api(`/api/candidates/${id}/triage`, { method: 'POST', body: JSON.stringify({ priority: p }) });
    queue = queue.filter(x => x.id !== id);
    toast(p === 'no_interest' ? 'Descartada' : `${PRIO_SAY[p]}: se redacta sola`);
    drawSort(); counts();
  } catch (e) { toast(e.message); resetCard() }
};

/* ---------- Subir: noticias propias (texto, PDF, foto) ---------- */
let upFiles = [];
let upMode = 'ai';
function uploadView(v) {
  if (upMode === 'quick') return quickView(v);
  if (upMode === 'batch') return launchBatchView(v);
  upFiles = [];
  const brandOpts = BRANDS.map(b => `<label><input type="radio" name="brand" value="${b.slug}" ${b.slug === netBrand() ? 'checked' : ''}><span>${esc(b.name)}</span></label>`).join('');
  const when = [['urgent', 'Urgente'], ['today', 'Hoy'], ['tomorrow', 'Mañana'], ['this_week', 'Esta semana'], ['future', 'Más adelante']]
    .map(([k, t]) => `<label><input type="radio" name="priority" value="${k}" ${k === 'today' ? 'checked' : ''}><span>${t}</span></label>`).join('');
  v.innerHTML = `${modeSwitch()}<form class="up" id="upForm">
    <div><h2>Sube tu noticia</h2><p class="muted small">Pega la información o sube un PDF (nota de prensa, bando, cartel…). Se redacta, se le busca foto y se hace la imagen de Canva igual que las demás.</p></div>
    ${BRANDS.length > 1 ? `<div><p class="small" style="font-weight:700;margin:0 0 6px">Medio</p><div class="seg">${brandOpts}</div></div>` : ''}
    <label>Información de la noticia<textarea name="text" rows="9" placeholder="Pega aquí el texto, los datos o lo que te han contado…"></textarea></label>
    <div class="drop" id="drop" tabindex="0" role="button" aria-label="Añadir PDF o foto"><b>Añadir PDF o foto</b><span class="muted small">Pulsa o arrastra aquí. Si subes una foto, será la de la noticia.</span>
      <input type="file" id="upFile" multiple accept="application/pdf,.pdf,.txt,image/jpeg,image/png,image/webp"></div>
    <div class="files" id="upList"></div>
    <details class="alts"><summary>Título y enlace (opcional)</summary>
      <label>Título orientativo<input name="title" maxlength="200" placeholder="Si lo dejas vacío, lo escribe la IA"></label>
      <label>Enlace de la fuente<input name="link" type="url" placeholder="https://…"></label></details>
    <div><p class="small" style="font-weight:700;margin:0 0 6px">¿Cuándo?</p><div class="seg">${when}</div></div>
    <button class="btn primary" id="upBtn">Redactar noticia</button></form>`;
  const drop = $('#drop'), input = $('#upFile');
  const show = () => { $('#upList').innerHTML = upFiles.map((f, i) => `<span>${esc(f.name)} <button type="button" class="link" data-x="${i}" aria-label="Quitar">✕</button></span>`).join(''); $('#upList').querySelectorAll('[data-x]').forEach(b => b.onclick = () => { upFiles.splice(+b.dataset.x, 1); show() }) };
  const add = list => { upFiles.push(...[...list].slice(0, 6)); show() };
  drop.onclick = () => input.click(); drop.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click() } };
  input.onchange = () => add(input.files);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over') }; drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); add(e.dataTransfer.files) };
  $('#upForm').onsubmit = async e => {
    e.preventDefault();
    const fd = new FormData(e.target); fd.delete('files'); upFiles.forEach(f => fd.append('files', f));
    if ((fd.get('text') || '').trim().length < 40 && !upFiles.length) return toast('Escribe la información o sube un PDF');
    const b = $('#upBtn'); b.disabled = true; b.textContent = 'Enviando…';
    try { const r = await api('/api/manual', { method: 'POST', body: fd }); toast(`Recibida: «${r.title.slice(0, 60)}». Se está redactando`); counts(); go('writing') }
    catch (er) { toast(er.message); b.disabled = false; b.textContent = 'Redactar noticia' }
  };
}

function modeSwitch() {
  return `<div class="seg upmode" role="tablist"><label><input type="radio" name="upmode" value="ai" ${upMode === 'ai' ? 'checked' : ''}><span>Redactar con IA</span></label><label><input type="radio" name="upmode" value="quick" ${upMode === 'quick' ? 'checked' : ''}><span>Lanzadera (ya está escrita)</span></label><label><input type="radio" name="upmode" value="batch" ${upMode === 'batch' ? 'checked' : ''}><span>Lanzadera en lote (txt + imágenes)</span></label></div>`;
}
document.addEventListener('change', e => { if (e.target.name === 'upmode') { upMode = e.target.value; render() } });

// Lanzadera en lote: txt de ChatGPT + zip de imágenes de Canva. Cada noticia con su imagen y botones sencillos.
let launchItems = [];
const QUARTERS = Array.from({ length: 96 }, (_, i) => String(Math.floor(i / 4)).padStart(2, '0') + ':' + String((i % 4) * 15).padStart(2, '0'));
function nextQuarter(addMin = 0) {  // siguiente hora en punto, y cuarto, y media o menos cuarto
  const d = new Date(madridNow() + ':00Z'); d.setUTCMinutes(d.getUTCMinutes() + addMin);
  const m = d.getUTCMinutes(); d.setUTCMinutes(m - (m % 15) + 15); return d.toISOString().slice(0, 16);
}
function whenPicker(id, at) {
  const day = at.slice(0, 10), time = at.slice(11, 16), today = madridDate();
  const days = Array.from({ length: 8 }, (_, i) => addDays(today, i));
  return `<select class="lb-day" id="d-${id}">${days.map((d, i) => `<option value="${d}" ${d === day ? 'selected' : ''}>${i === 0 ? 'Hoy' : i === 1 ? 'Mañana' : dayTitle(d)[0] + ' ' + +d.slice(8, 10)}</option>`).join('')}</select>
    <select class="lb-time" id="t-${id}">${QUARTERS.map(t => `<option ${t === time ? 'selected' : ''}>${t}</option>`).join('')}</select>`;
}
function launchBatchView(v) {
  const b0 = netBrand();
  v.innerHTML = `${modeSwitch()}<form class="up" id="lbForm">
    <div><h2>Lanzadera en lote</h2><p class="muted small">Sube el txt que ha redactado ChatGPT y las imágenes terminadas: la carpeta entera, un .zip o las imágenes sueltas. Cada imagen se une a su noticia por el ID del nombre del archivo o, si no, por el orden (1.png con la primera noticia, 2.png con la segunda…).</p>
      <p class="small"><b>Foto para web y redes:</b> añade la foto sin textos con el número de la noticia y la palabra «foto» en el nombre (por ejemplo <b>12-foto.jpg</b>). Si también subes un diseño terminado, ese diseño se usa en redes.</p></div>
    ${BRANDS.length > 1 ? `<div><p class="small" style="font-weight:700;margin:0 0 6px">Medio (si el txt no lo dice)</p><div class="seg" id="lbBrand">${BRANDS.map(b => `<label><input type="radio" name="brand" value="${b.slug}" ${b.slug === b0 ? 'checked' : ''}><span>${esc(b.name)}</span></label>`).join('')}</div></div>` : ''}
    <label>Texto redactado (.txt)<input type="file" name="txt" accept=".txt,text/plain"></label>
    <label>O pégalo aquí<textarea name="text" rows="5" placeholder="TITULAR: …&#10;ENTRADILLA: …&#10;TEXTO: …&#10;---"></textarea></label>
    <div class="row wrap"><label>Carpeta de imágenes<input type="file" id="lbDir" webkitdirectory directory multiple></label>
      <label>O un .zip / imágenes sueltas<input type="file" id="lbFiles" multiple accept=".zip,application/zip,image/png,image/jpeg,image/webp"></label></div>
    <button class="btn primary" id="lbBtn">Cargar noticias</button></form><div id="lbList"></div>`;
  $('#lbForm').onsubmit = async e => {
    e.preventDefault();
    const fd = new FormData(e.target); fd.set('brand', (document.querySelector('#lbBrand input:checked') || {}).value || b0);
    if (!fd.get('txt').size) fd.delete('txt');
    [...$('#lbDir').files, ...$('#lbFiles').files].filter(f => /\.(png|jpe?g|webp|zip)$/i.test(f.name) && !f.name.startsWith('.')).forEach(f => fd.append('images', f, f.webkitRelativePath || f.name));
    const b = $('#lbBtn'); b.disabled = true; b.textContent = 'Cargando…';
    try { const r = await api('/api/launch/batch', { method: 'POST', body: fd }); launchItems = r.items; toast(`${r.items.length} noticias · ${r.matched} de ${r.images} imágenes unidas${r.web_photos ? ` · ${r.web_matched} de ${r.web_photos} fotos para la web` : ''}${r.ocr ? '' : ' (el servidor aún no sabe leer el texto de las imágenes: unidas por orden)'}`); await drawLaunch() }
    catch (er) { toast(er.message) }
    b.disabled = false; b.textContent = 'Cargar noticias';
  };
  if (launchItems.length) drawLaunch();
}
async function drawLaunch() {
  const box = $('#lbList'); if (!box) return;
  const brands = [...new Set(launchItems.map(it => it.brand || 'infolinense'))];
  const [publishRows, ...netStates] = await Promise.all([
    api('/api/to-publish').catch(() => []),
    ...brands.map(b => api('/api/networks?brand=' + encodeURIComponent(b)).catch(() => ({})))
  ]);
  if (!box.isConnected) return;
  const rowById = new Map((publishRows || []).map(r => [Number(r.id), r]));
  launchItems = launchItems.map(it => Object.assign(it, rowById.get(Number(it.id)) || {}));
  const networkByBrand = Object.fromEntries(brands.map((b, i) => [b, netStates[i] || {}]));
  const start = nextQuarter();
  box.innerHTML = `<section class="panel lb-bar"><h2>${launchItems.length} noticias listas</h2>
      <div class="row wrap"><button class="btn primary" id="lbAllNow">Publicar todas ya</button></div>
      <div class="row wrap"><span class="small" style="font-weight:700">Programar todas desde</span>${whenPicker('all', start)}
        <span class="small">cada</span><select id="lbStep"><option value="15">15 min</option><option value="30">30 min</option><option value="60">1 hora</option></select>
        <button class="btn" id="lbAllSched">Programar todas</button></div></section>
    <div class="list">${launchItems.map((it, i) => `<article class="rv-card lb-item" data-id="${it.id}">
      <div class="lb-img" id="img-${it.id}">${it.has_image || it.has_web_photo ? '' : '<span class="muted small">Sin imagen</span>'}</div>
      <div class="lb-body"><div class="meta">${brandBadge(it.brand)}${it.section ? secBadge(it.section, it.brand) : ''}<span class="muted small" id="st-${it.id}">${it.state || ''}</span></div>
        <h3 class="go" data-go="#editor/${it.id}">${esc(it.headline)}</h3>${it.subtitle ? `<p class="rv-sub">${esc(it.subtitle)}</p>` : ''}
        <label class="small lb-change">Cambiar imagen<input type="file" accept="image/*" data-img="${it.id}"></label>
        <p class="small ${it.has_web_photo ? '' : 'muted'}">${it.has_web_photo ? '✓ Foto subida' : 'Sin foto de portada'}
          <label class="lb-change">${it.has_web_photo ? 'Cambiar' : 'Añadir'} foto<input type="file" accept="image/*" data-web="${it.id}"></label></p>
        <details class="alts"><summary>Carrusel de fotos · hasta 20</summary><div class="stack"><p class="muted small" data-carousel-count>No has subido un carrusel.</p><label>Imágenes JPG, PNG o WEBP<input type="file" accept="image/jpeg,image/png,image/webp" multiple data-carousel-files="${it.id}"></label><button class="btn small" type="button" data-carousel-upload="${it.id}">Subir carrusel</button><p class="muted small">Instagram admite hasta 20 con Buffer; Facebook y TikTok usan las 10 primeras.</p></div></details>
        <div class="row wrap">${whenPicker(it.id, nextQuarter(15 * i))}</div>
        ${networkPicker(it, availableNetworks(networkByBrand[it.brand || 'infolinense']))}
        ${storySummary(it)}
        <div class="rv-actions"><button class="btn small primary" data-now="${it.id}">Publicar ya</button><button class="btn small" data-sched="${it.id}">Programar</button>${storyAction(it)}</div></div></article>`).join('')}</div>`;
  launchItems.forEach(async it => {
    const preview = it.has_image ? `/media/render/${it.id}.png?t=${Date.now()}`
      : it.has_web_photo ? `/api/articles/${it.id}/photo/file` : '';
    if (!preview) return;
    try { const u = await blobUrl(preview); const img = $('#img-' + it.id); if (img) img.innerHTML = `<img src="${u}" alt="">` } catch (e) { }
  });
  const mark = (id, t) => { const it = launchItems.find(x => x.id === id); if (it) it.state = t; const el = $('#st-' + id); if (el) el.textContent = t };
  const pubNow = async id => { mark(id, 'Publicando…'); try { const r = await api(`/api/articles/${id}/publish`, { method: 'POST', body: JSON.stringify(publishTargets(id)) }); const bad = (r.results || []).filter(x => !x.ok && !x.skipped); mark(id, bad.length ? 'Error: ' + bad.map(x => x.message).join(' · ').slice(0, 120) : 'Publicada') } catch (e) { mark(id, 'Error: ' + e.message) } };
  const sched = async (id, at) => { try { const r = await api(`/api/articles/${id}/schedule`, { method: 'POST', body: JSON.stringify({ at, ...publishTargets(id) }) }); mark(id, 'Programada ' + whenText(r.scheduled_at)) } catch (e) { mark(id, 'Error: ' + e.message) } };
  const atOf = id => $('#d-' + id).value + 'T' + $('#t-' + id).value;
  box.querySelectorAll('[data-now]').forEach(b => b.onclick = () => pubNow(+b.dataset.now));
  box.querySelectorAll('[data-sched]').forEach(b => b.onclick = () => { const at = atOf(b.dataset.sched); if (at <= madridNow()) return toast('Elige una hora futura'); sched(+b.dataset.sched, at) });
  box.querySelectorAll('[data-img]').forEach(inp => inp.onchange = async () => {
    const f = inp.files[0]; if (!f) return; const fd = new FormData(); fd.append('photo', f);
    try { const r = await api(`/api/articles/${inp.dataset.img}/final-image`, { method: 'POST', body: fd }); const it = launchItems.find(x => x.id === +inp.dataset.img); it.has_image = true; it.has_web_photo = !!r.has_web_photo; drawLaunch(); toast('Imagen cambiada') } catch (e) { toast(e.message) }
  });
  box.querySelectorAll('[data-web]').forEach(inp => inp.onchange = async () => {
    const f = inp.files[0]; if (!f) return; const fd = new FormData(); fd.append('photo', f);
    try { await api(`/api/articles/${inp.dataset.web}/web-photo`, { method: 'POST', body: fd }); const it = launchItems.find(x => x.id === +inp.dataset.web); it.has_web_photo = true; drawLaunch(); toast('Foto añadida') } catch (e) { toast(e.message) }
  });
  box.querySelectorAll('[data-carousel-upload]').forEach(button => button.onclick = async () => {
    const card = button.closest('.lb-item'), id = button.dataset.carouselUpload, input = card.querySelector('[data-carousel-files]'), files = [...(input.files || [])];
    if (!files.length) return toast('Selecciona las fotos del carrusel');
    if (files.length > 20) return toast('Elige como máximo 20 imágenes');
    const form = new FormData(); files.forEach(f => form.append('files', f, f.name));
    button.disabled = true; button.textContent = 'Subiendo…';
    try { const r = await api(`/api/articles/${id}/carousel/upload`, { method: 'POST', body: form }); card.querySelector('[data-carousel-count]').textContent = r.count + ' fotos subidas en este orden'; input.value = ''; toast('Carrusel de ' + r.count + ' fotos subido') }
    catch (e) { toast(e.message) } finally { button.disabled = false; button.textContent = 'Subir carrusel' }
  });
  $('#lbAllNow').onclick = async e => { e.target.disabled = true; for (const it of launchItems) await pubNow(it.id); e.target.disabled = false; toast('Hecho') };
  $('#lbAllSched').onclick = async e => {
    let at = atOf('all'); if (at <= madridNow()) return toast('Elige una hora futura');
    const step = +$('#lbStep').value; e.target.disabled = true;
    for (const it of launchItems) {
      await sched(it.id, at);
      const d = new Date(at + ':00Z'); d.setUTCMinutes(d.getUTCMinutes() + step); at = d.toISOString().slice(0, 16);
    }
    e.target.disabled = false; toast('Programadas'); counts();
  };
}
let quickImageMode = 'photo';
const dropHint = () => ({
  photo: 'Sube hasta 20 fotos en orden. La primera será la portada de la web.',
  canva: 'Sube hasta 20 fotos en orden. Desk usará la primera para el diseño de Canva.',
  ready: 'Sube hasta 20 imágenes de Canva en el orden del carrusel.',
})[quickImageMode];
async function quickView(v) {
  const b0 = netBrand();
  const quickNetworkState = { [b0]: await api('/api/networks?brand=' + encodeURIComponent(b0)).catch(() => ({})) };
  let quickSelectedNetworks = null;
  let quickWeb = true;
  const brandOpts = BRANDS.map(b => `<label><input type="radio" name="brand" value="${b.slug}" ${b.slug === b0 ? 'checked' : ''}><span>${esc(b.name)}</span></label>`).join('');
  v.innerHTML = `${modeSwitch()}<form class="up" id="qForm">
    <div><h2>Lanzadera</h2><p class="muted small">Pones tu titular, texto e imagen y se publica tal cual en la web y en las redes del medio. No se cambia nada.</p></div>
    <div><p class="small" style="font-weight:700;margin:0 0 6px">Imagen</p><div class="seg" id="qKind">
      <label><input type="radio" name="qkind" value="photo" ${quickImageMode === 'photo' ? 'checked' : ''}><span>Usar mi foto en web y redes</span></label>
      <label><input type="radio" name="qkind" value="canva" ${quickImageMode === 'canva' ? 'checked' : ''}><span>Crear diseño en Canva</span></label>
      <label><input type="radio" name="qkind" value="ready" ${quickImageMode === 'ready' ? 'checked' : ''}><span>Subir diseño terminado</span></label></div></div>
    ${BRANDS.length > 1 ? `<div><p class="small" style="font-weight:700;margin:0 0 6px">Medio</p><div class="seg" id="qBrand">${brandOpts}</div></div>` : ''}
    <label>Sección<select name="section" id="qSec">${sectionOptions(b0, '')}</select></label>
    <label>Titular <span class="muted" id="qFit"></span><textarea name="headline" rows="2" required placeholder="Titular de la noticia"></textarea></label>
    <label>Entradilla<textarea name="subtitle" rows="2" maxlength="300" placeholder="Opcional"></textarea></label>
    <label>Texto de la noticia<textarea name="body" rows="8" placeholder="Para la web y el pie de la publicación en redes"></textarea></label>
    <div class="drop" id="qDrop" tabindex="0" role="button" aria-label="Elegir imagen"><b id="qDropTitle">${quickImageMode === 'ready' ? 'Diseños terminados' : 'Fotos'}</b><span class="muted small" id="qPhotoName">${dropHint()}</span><input type="file" id="qPhoto" accept="image/jpeg,image/png,image/webp" multiple></div>
    <div class="qthumbs" id="qThumbs"></div>
    <label id="qWebWrap" ${quickImageMode === 'ready' ? '' : 'hidden'}>Foto para la portada de la web (sin textos ni gráficos)
      <input type="file" id="qWeb" accept="image/jpeg,image/png,image/webp">
      <span class="muted small">La imagen de Canva solo va a las redes. Sin esta foto, la noticia sale en la web sin portada.</span></label>
    <div><p class="small" style="font-weight:700;margin:0 0 6px">Dónde publicar</p><div id="qNetworks" class="row wrap"><span class="muted small">Cargando destinos…</span></div><p class="muted small">Facebook y TikTok usan hasta 10 fotos. Instagram admite 20 con Buffer.</p></div>
    <details class="alts"><summary>Enlace de la fuente (opcional)</summary>
      <label>Enlace<input name="link" type="url" placeholder="https://…"></label></details>
    <div><p class="small" style="font-weight:700;margin:0 0 6px">¿Cuándo?</p><div class="seg" id="qWhen">
      <label><input type="radio" name="qwhen" value="now" checked><span>Publicar ya</span></label>
      <label><input type="radio" name="qwhen" value="later"><span>Programar</span></label></div></div>
    <label id="qAtWrap" hidden>Día y hora de publicación<input name="at" type="datetime-local" min="${madridNow()}"></label>
    <div class="stack"><label class="switch"><input type="checkbox" id="qStoryToggle"> Programar también una Story de Instagram</label>
      <label id="qStoryAtWrap" hidden>Día y hora de la Story<input type="datetime-local" id="qStoryAt" min="${madridNow()}"></label>
      <p class="muted small">La Story se programa con la imagen final de Canva y requiere el canal de Instagram de Buffer conectado en Ajustes.</p></div>
    <button class="btn primary" id="qBtn">Publicar ya</button>
    <div id="qOut"></div></form>`;
  const drawQuickNetworks = async brand => {
    if (!quickNetworkState[brand]) quickNetworkState[brand] = await api('/api/networks?brand=' + encodeURIComponent(brand)).catch(() => ({}));
    const available = availableNetworks(quickNetworkState[brand]);
    if (quickSelectedNetworks === null) quickSelectedNetworks = new Set(available);
    else quickSelectedNetworks = new Set([...quickSelectedNetworks].filter(n => available.includes(n)));
    $('#qNetworks').innerHTML = webChoice(webAvailable(brand), quickWeb) + SOCIAL_NETS.map(n => available.includes(n)
      ? `<label class="switch"><input type="checkbox" value="${n}" ${quickSelectedNetworks.has(n) ? 'checked' : ''}> ${NET_NAMES[n]}</label>`
      : `<a class="switch off" href="#settings" title="Sin conectar">${NET_NAMES[n]}: sin conectar</a>`).join('');
    $('#qNetworks').querySelectorAll('input').forEach(input => input.onchange = () => {
      if (input.value === 'web') quickWeb = input.checked;
      else quickSelectedNetworks = new Set([...$('#qNetworks').querySelectorAll('input:checked')].map(x => x.value).filter(n => n !== 'web'));
    });
  };
  await drawQuickNetworks(b0);
  // Varias imágenes = carrusel: la primera es la portada; se pueden reordenar y quitar
  let files = [];
  const input = $('#qPhoto'), drop = $('#qDrop');
  const drawThumbs = () => {
    $('#qThumbs').innerHTML = files.map((f, i) => `<figure><img src="${f.url}" alt="Imagen ${i + 1}"><figcaption>${i === 0 ? 'Portada' : i + 1}</figcaption>
      <div class="qt-btns">${i ? `<button type="button" data-mv="${i}" data-d="-1" aria-label="Mover a la izquierda">◀</button>` : ''}${i < files.length - 1 ? `<button type="button" data-mv="${i}" data-d="1" aria-label="Mover a la derecha">▶</button>` : ''}<button type="button" data-rm="${i}" aria-label="Quitar">✕</button></div></figure>`).join('');
    $('#qPhotoName').textContent = files.length ? (files.length === 1 ? '1 imagen · añade más para hacer un carrusel' : `${files.length} imágenes · se publica como carrusel`) : dropHint();
    $('#qThumbs').querySelectorAll('[data-rm]').forEach(b => b.onclick = () => { files.splice(+b.dataset.rm, 1); drawThumbs() });
    $('#qThumbs').querySelectorAll('[data-mv]').forEach(b => b.onclick = () => { const i = +b.dataset.mv, j = i + +b.dataset.d; [files[i], files[j]] = [files[j], files[i]]; drawThumbs() });
  };
  const addFiles = list => {
    const imgs = [...(list || [])].filter(f => /^image\//.test(f.type));
    const room = 20 - files.length;
    if (imgs.length > room) toast('Máximo 20 imágenes por carrusel');
    files.push(...imgs.slice(0, Math.max(0, room)).map(f => ({ f, url: URL.createObjectURL(f) })));
    drawThumbs();
  };
  drop.onclick = () => input.click(); drop.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click() } };
  input.onchange = () => { addFiles(input.files); input.value = '' };
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over') }; drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); addFiles(e.dataTransfer.files) };
  const brandSel = () => (document.querySelector('#qBrand input:checked') || {}).value || b0;
  if ($('#qBrand')) $('#qBrand').onchange = () => { $('#qSec').innerHTML = sectionOptions(brandSel(), ''); drawQuickNetworks(brandSel()) };
  const ta = $('#qForm').headline; ta.oninput = () => { const n = lines(ta.value); $('#qFit').textContent = ta.value && quickImageMode === 'canva' ? (n <= 4 ? `${n} ${n === 1 ? 'línea' : 'líneas'} en la imagen` : `${n} líneas: no cabe, acórtalo`) : '' };
  $('#qKind').onchange = e => {
    quickImageMode = e.target.value; ta.oninput();
    $('#qDropTitle').textContent = quickImageMode === 'ready' ? 'Diseños terminados' : 'Fotos';
    $('#qWebWrap').hidden = quickImageMode !== 'ready';
    if (!files.length) $('#qPhotoName').textContent = dropHint();
  };
  const btnLabel = () => $('#qWhen input:checked').value === 'later' ? 'Programar' : 'Publicar ya';
  $('#qWhen').onchange = () => {
    const later = $('#qWhen input:checked').value === 'later';
    $('#qAtWrap').hidden = !later;
    if (later && !$('#qForm').at.value) $('#qForm').at.value = defaultWhen('');
    if (!later) $('#qForm').at.value = '';
    $('#qBtn').textContent = btnLabel();
  };
  $('#qStoryToggle').onchange = () => {
    const active = $('#qStoryToggle').checked; $('#qStoryAtWrap').hidden = !active;
    if (active && !$('#qStoryAt').value) $('#qStoryAt').value = defaultWhen('');
  };
  $('#qForm').onsubmit = async e => {
    e.preventDefault();
    if (!files.length) return toast(quickImageMode === 'ready' ? 'Falta el diseño' : 'Falta la foto');
    if (!(webAvailable(brandSel()) && quickWeb) && !quickSelectedNetworks?.size) return toast('Marca al menos un destino.');
    if ($('#qWhen input:checked').value === 'later' && !(e.target.at.value > madridNow())) return toast('Elige un día y una hora futuros');
    const storyAt = $('#qStoryToggle').checked ? $('#qStoryAt').value : '';
    if (storyAt && storyAt <= madridNow()) return toast('Elige un día y una hora futura para la Story');
    const fd = new FormData(e.target); fd.set('brand', brandSel()); fd.append('photo', files[0].f); files.slice(1).forEach(x => fd.append('extra', x.f)); fd.delete('qkind'); fd.delete('qwhen');
    fd.set('networks', [...(quickSelectedNetworks || [])].join(',')); fd.set('networks_explicit', '1'); fd.delete('story_at');
    fd.set('publish_web', String(webAvailable(brandSel()) && quickWeb));
    if (quickImageMode === 'photo') fd.set('photo_only', '1');
    if (quickImageMode === 'ready') { fd.set('ready', '1'); if ($('#qWeb').files[0]) fd.append('web_photo', $('#qWeb').files[0]) }
    const b = $('#qBtn'); b.disabled = true; b.textContent = e.target.at.value ? 'Programando…' : quickImageMode === 'canva' ? 'Creando diseño y publicando…' : 'Publicando…';
    try {
      const r = await api('/api/quick', { method: 'POST', body: fd });
      let storyLine = '';
      if (storyAt && r.id) {
        try { const st = await api(`/api/articles/${r.id}/story/schedule`, { method: 'POST', body: JSON.stringify({ at: storyAt }) }); storyLine = `<p class="small" id="qStoryStatus">✓ Story de Instagram programada para ${esc(whenText(st.scheduled_at))} <button type="button" class="link small" onclick="cancelUploadStory(${r.id},this)">Cancelar Story</button></p>` }
        catch (se) { storyLine = `<p class="error small">No se pudo programar la Story: ${esc(se.message)}</p>` }
      }
      const lines_ = (r.results || []).filter(x => x.message).map(x => (x.ok ? '✓ ' : '') + esc(x.message));
      $('#qOut').innerHTML = `<div class="${r.ok === false ? 'error' : ''}"><p><b>${r.scheduled_at ? 'Programada para ' + esc(whenText(r.scheduled_at)) : r.published ? '✓ Publicada' : esc(r.message || 'No se pudo publicar')}</b></p>
        ${lines_.length ? `<p class="small">${lines_.join('<br>')}</p>` : ''}${storyLine}${r.canva ? `<p class="small error">Imagen de Canva: ${esc(r.canva)}</p>` : ''}
        <div class="row wrap"><a class="btn small" href="#editor/${r.id}">Ver la noticia</a><button type="button" class="btn small" onclick="render()">Otra noticia</button></div></div>`;
      b.textContent = r.errors.length ? 'Reintentar' : 'Hecho'; b.disabled = !r.errors.length; counts();
    } catch (er) { toast(er.message); b.disabled = false; b.textContent = btnLabel() }
  };
}
window.cancelUploadStory = async (id, button) => {
  try { await api(`/api/articles/${id}/story/unschedule`, { method: 'POST' }); const status = button.closest('#qStoryStatus'); if (status) status.textContent = 'Story cancelada'; toast('Story cancelada') }
  catch (e) { toast(e.message) }
};

/* ---------- Fase 2: Redacción ---------- */
async function writingView(v) {
  const rows = await api('/api/drafting');
  const ready = rows.filter(r => r.state === 'ready').length;
  v.innerHTML = rows.length ? `<div class="bar"><span style="width:${Math.round(100 * ready / rows.length)}%"></span></div>
    <p class="progress">${ready} de ${rows.length} listas para revisar</p>
    <div class="list">${rows.map(r => `<article class="item row-${r.state}" data-cid="${r.id}" ${r.article_id ? `data-aid="${r.article_id}"` : ''}><div class="meta">${brandBadge(r.brand)}<span>${esc(PRIO_LABEL[r.editorial_priority] || '')}</span>${r.planned_at ? `<span>${esc(String(r.planned_at).slice(11, 16))}</span>` : ''}</div>
      <h3>${esc(r.headline || r.title)}</h3>
      <div class="state">${r.state === 'ready' ? `<button class="btn small primary" onclick="go('editor/${r.article_id}')">Revisar</button>` :
        r.state === 'error' ? `<span class="error">${esc(jparse(r.work_error, {}).message || 'No se pudo redactar')}</span><button class="btn small" onclick="retry(${r.id})">Reintentar</button>` :
        `<span class="spin"></span><span class="muted">${r.state === 'working' ? 'Redactando…' : 'En cola'}</span>`}<button class="btn small danger icon" title="Eliminar" aria-label="Eliminar" onclick="discardCandidate(${r.id},${r.article_id || 0})">Eliminar</button></div></article>`).join('')}</div>
    ${ready ? nextPhase('Pasar a Revisar', 'review') : ''}`
    : `<p class="empty">No hay nada redactándose. Marca noticias en Ordenar.</p>${nextPhase('Ir a Ordenar', 'sort')}`;
  if (rows.some(r => r.state === 'queued' || r.state === 'working')) setTimeout(() => { if (view === 'writing') { writingView(v); counts() } }, 6000);
}
window.retry = async id => { try { await api(`/api/candidates/${id}/write?wait=0`, { method: 'POST' }); render() } catch (e) { toast(e.message) } };

/* ---------- Fase 3: Revisar ---------- */
// Planificación por días y franjas (mañana, tarde, noche). Se puede arrastrar, mover y eliminar.
let reviewIds = [];
const SLOTS = [['morning', 'Mañana', '', '09:00'], ['afternoon', 'Tarde', '', '17:00'], ['night', 'Noche', '', '21:00']];
const madridDate = (d = new Date()) => d.toLocaleDateString('sv-SE', { timeZone: 'Europe/Madrid' });
const addDays = (iso, n) => { const d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10) };
function dayTitle(iso) {
  const today = madridDate(), d = new Date(iso + 'T12:00:00Z');
  const wd = d.toLocaleDateString('es-ES', { weekday: 'long', timeZone: 'UTC' }), dm = d.toLocaleDateString('es-ES', { day: 'numeric', month: 'long', timeZone: 'UTC' });
  const rel = iso === today ? 'Hoy' : iso === addDays(today, 1) ? 'Mañana' : iso === addDays(today, -1) ? 'Ayer' : wd.charAt(0).toUpperCase() + wd.slice(1);
  return [rel, (rel === 'Hoy' || rel === 'Mañana' || rel === 'Ayer' ? wd + ' ' : '') + dm];
}
function slotOf(planned) { const h = +String(planned || '').slice(11, 13); return !planned ? '' : h < 14 ? 'morning' : h < 20 ? 'afternoon' : 'night' }
function whenLabel(at) {
  if (!at) return 'Sin fecha';
  const d = String(at).slice(0, 10), t = String(at).slice(11, 16);
  return dayTitle(d < madridDate() ? madridDate() : d)[0] + (t ? ' · ' + t : '');
}
// Revisar: lista sencilla de lo que hay que repasar (el orden y las horas se organizan en Publicar)
async function reviewView(v) {
  const rows = (await api('/api/drafting')).filter(r => r.state === 'ready')
    .sort((a, b) => String(a.planned_at || '9999').localeCompare(String(b.planned_at || '9999')));
  reviewIds = rows.map(r => r.article_id);
  const card = r => `<article class="rv-card" data-aid="${r.article_id}" style="--bc:${brandOf(r.brand).color}">
      <div class="meta">${brandBadge(r.brand)}${r.section ? secBadge(r.section, r.brand) : ''}<span class="rv-time">${esc(whenLabel(r.planned_at))}</span>${r.editorial_priority === 'urgent' ? '<span class="flag">Urgente</span>' : ''}${r.needs_image ? '<span class="flag lime">Revisada · falta imagen</span>' : r.has_photo ? '' : '<span class="muted small">sin foto</span>'}${fmtBadge(r)}</div>
      <h3 class="go" data-go="#editor/${r.article_id}">${esc(r.headline || r.title)}</h3>
      ${r.format === 'carousel' ? formatPicker(r.id, r, true) : ''}
      ${r.subtitle ? `<p class="rv-sub">${esc(r.subtitle)}</p>` : ''}
      <div class="rv-actions"><button class="btn small primary" onclick="go('editor/${r.article_id}')">Revisar</button><button class="btn small danger icon" title="Eliminar" aria-label="Eliminar" onclick="removeArticle(${r.article_id})">Eliminar</button></div></article>`;
  v.innerHTML = rows.length ? `<div class="rv-intro"><p><b>${rows.length}</b> por revisar. Abre cada una, corrige texto, foto e imagen y pulsa «Revisada». Pasan a Publicar cuando tienen el texto revisado y la imagen final.</p><p class="muted small">El día y la hora de cada noticia se organizan en <a href="#publish">Publicar</a>.</p></div><div class="list">${rows.map(card).join('')}</div>`
    : `<p class="empty">No queda nada por revisar.</p>${nextPhase('Ir a Publicar', 'publish')}`;
}
async function moveTo(aid, date, slot, time) {
  toast('Moviendo…');
  try { const r = await api(`/api/articles/${aid}/move`, { method: 'POST', body: JSON.stringify({ date, slot, time: time || null }) }); toast(r.message); render(); counts() }
  catch (e) { toast(e.message) }
}
window.moveSheet = aid => {
  const today = madridDate();
  const opts = Array.from({ length: 8 }, (_, i) => addDays(today, i));
  const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
  sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Mover noticia"><h2>Mover a…</h2>
    <p class="muted small">Día</p><div class="chips wrapc">${opts.map((d, i) => `<button class="chip ${i === 0 ? 'on' : ''}" data-d="${d}">${esc(dayTitle(d)[0])}${i > 1 ? ' ' + new Date(d + 'T12:00:00Z').getUTCDate() : ''}</button>`).join('')}</div>
    <p class="muted small">Franja</p><div class="chips wrapc">${SLOTS.map(([k, n, i], j) => `<button class="chip ${j === 0 ? 'on' : ''}" data-s="${k}">${i} ${n}</button>`).join('')}</div>
    <label class="small">Otro día<input type="date" id="mvDate" min="${today}"></label>
    <label class="small">Hora exacta (opcional)<input type="time" id="mvTime"></label>
    <div class="row"><button class="btn" id="mvCancel">Cancelar</button><button class="btn primary" id="mvOk">Mover</button></div></div>`;
  document.body.appendChild(sheet);
  let d = opts[0], sl = 'morning';
  sheet.querySelectorAll('[data-d]').forEach(b => b.onclick = () => { d = b.dataset.d; sheet.querySelectorAll('[data-d]').forEach(x => x.classList.toggle('on', x === b)) });
  sheet.querySelectorAll('[data-s]').forEach(b => b.onclick = () => { sl = b.dataset.s; sheet.querySelectorAll('[data-s]').forEach(x => x.classList.toggle('on', x === b)) });
  sheet.onclick = e => { if (e.target === sheet) sheet.remove() };
  sheet.querySelector('#mvCancel').onclick = () => sheet.remove();
  sheet.querySelector('#mvOk').onclick = () => {
    const t = sheet.querySelector('#mvTime').value, other = sheet.querySelector('#mvDate').value;
    if (other) d = other;
    if (t) { const h = +t.slice(0, 2); sl = h < 14 ? 'morning' : h < 20 ? 'afternoon' : 'night' }
    sheet.remove(); moveTo(aid, d, sl, t);
  };
};
// Eliminar al momento, sin preguntar: la tarjeta desaparece y la noticia no vuelve a salir
function dropCard(sel) { document.querySelectorAll(sel).forEach(c => { c.style.transition = 'opacity .2s'; c.style.opacity = '0'; setTimeout(() => c.remove(), 200) }) }
window.removeArticle = async aid => {
  dropCard(`[data-aid="${aid}"]`);
  try { const r = await api(`/api/articles/${aid}`, { method: 'DELETE' }); toast(r.hidden ? 'Quitada del panel (sigue publicada en la web y las redes)' : 'Eliminada'); counts(); if (view === 'editor') go('review') } catch (e) { toast(e.message); render() }
};
window.discardCandidate = async (cid, aid) => {
  if (aid) return removeArticle(aid);
  dropCard(`[data-cid="${cid}"]`);
  try { await api(`/api/candidates/${cid}/triage`, { method: 'POST', body: JSON.stringify({ priority: 'no_interest' }) }); toast('Eliminada'); counts() } catch (e) { toast(e.message); render() }
};

/* ---------- Fase 4: Publicar ---------- */
const NET_NAMES = { web: 'Web', instagram: 'Instagram', facebook: 'Facebook', tiktok: 'TikTok' };
const PUBLISH_PREFS_KEY = 'infolinense_publish_networks';
let publishNetworkPrefs = (() => { try { return JSON.parse(localStorage.getItem(PUBLISH_PREFS_KEY) || '{}') || {} } catch (e) { return {} } })();
const WEB_PREFS_KEY = 'infolinense_publish_web';
let publishWebPrefs = (() => { try { return JSON.parse(localStorage.getItem(WEB_PREFS_KEY) || '{}') || {} } catch (e) { return {} } })();
const SOCIAL_NETS = ['instagram', 'facebook', 'tiktok'];
function availableNetworks(state) { return SOCIAL_NETS.filter(n => state && state[n] && state[n].connected) }
function webAvailable(brand) { return brandOf(brand).web?.enabled ?? (!brand || brand === 'infolinense') }
function webChoice(enabled, checked) {
  return enabled ? `<label class="switch"><input type="checkbox" value="web" ${checked ? 'checked' : ''}> Web</label>` : '';
}
function selectedNetworks(row, available) {
  const key = String(row.id);
  return Object.prototype.hasOwnProperty.call(publishNetworkPrefs, key)
    ? (publishNetworkPrefs[key] || []).filter(n => available.includes(n))
    : row.scheduled_at ? (jparse(row.scheduled_networks, []) || []).filter(n => available.includes(n)) : [...available];
}
function rememberNetworks(id, selected) {
  publishNetworkPrefs[String(id)] = selected;
  try { localStorage.setItem(PUBLISH_PREFS_KEY, JSON.stringify(publishNetworkPrefs)) } catch (e) { }
}
function networkPicker(row, available) {
  const chosen = selectedNetworks(row, available);
  const choices = SOCIAL_NETS.map(n => available.includes(n)
    ? '<label class="switch"><input type="checkbox" value="' + n + '"' + (chosen.includes(n) ? ' checked' : '') + '> ' + NET_NAMES[n] + '</label>'
    : '<a class="switch off" href="#settings" title="Sin conectar">' + NET_NAMES[n] + ': sin conectar</a>').join('');
  const web = webChoice(webAvailable(row.brand), publishWebPrefs[row.id] ?? (!row.scheduled_at || row.scheduled_web !== 0));
  return `<div class="netpick row wrap" data-aid="${row.id}"><span class="muted small">Dónde publicar</span>${web}${choices}</div>`;
}
document.addEventListener('change', event => {
  const picker = event.target.closest('.netpick[data-aid]');
  if (picker && event.target.type === 'checkbox') publishTargets(picker.dataset.aid);
});
function storySummary(r) {
  if (r.story_error) return '<p class="error small">Falló la Story de Instagram: ' + esc(r.story_error) + '</p>';
  if (r.story_scheduled_at) return '<p class="muted small">Story Instagram ' + (r.story_status === 'scheduled' ? 'programada' : r.story_status === 'publishing' ? 'enviándose' : 'enviada a Buffer') + ' · ' + whenText(r.story_scheduled_at) + '</p>';
  if (r.story_status === 'published' && r.story_url) return '<a class="net ok" href="' + safeUrl(r.story_url) + '" target="_blank" rel="noopener">Story publicada ✓</a>';
  return '';
}
function storyAction(r) {
  return ['scheduled', 'publishing', 'pending'].includes(r.story_status)
    ? '<button class="btn small" onclick="unscheduleStory(' + r.id + ',this)">Cancelar Story</button>'
    : '<button class="btn small" onclick="scheduleStory(' + r.id + ',this)">Programar Story IG</button>';
}
function netStatus(r) { const n = r.networks || {}; return Object.keys(n).map(k => ['processing', 'publishing'].includes(n[k].status) ? `<span class="net">${NET_NAMES[k]}: ${n[k].status === 'processing' ? 'procesando el vídeo' : 'publicando'}</span>` : n[k].status === 'verification_pending' ? `<span><button class="net warnnet" title="${esc(n[k].message)}" onclick="retryNet(${r.id},'${k}',this)">${NET_NAMES[k]}: comprobar estado</button><small class="neterr">${esc(String(n[k].message || '').slice(0, 160))}</small></span>` : n[k].status === 'manual' ? `<span class="net warnnet" title="${esc(n[k].message)}">${NET_NAMES[k]}: requiere intervención</span>` : n[k].status === 'published' ? (n[k].url ? `<a class="net ok" href="${safeUrl(n[k].url)}" target="_blank" rel="noopener">${NET_NAMES[k]} ✓</a>` : `<span class="net ok">${NET_NAMES[k]} ✓</span>`) : n[k].status === 'pending' ? `<span class="net">${NET_NAMES[k]}: pendiente de confirmación</span>` : `<span><button class="net bad" title="${esc(n[k].message)}" onclick="retryNet(${r.id},'${k}',this)">${NET_NAMES[k]}: reintentar</button><small class="neterr">${esc(String(n[k].message || '').slice(0, 160))}</small></span>`).join('') }
// Publicar: a la izquierda la cola (listas, sin programar); a la derecha las 9 franjas del día.
// Se arrastra de la cola a una franja (o se pulsa la franja libre y se elige). Semana y mes: solo resumen.
const GRID = ['08:30', '10:00', '11:30', '13:00', '16:00', '17:45', '19:30', '21:00', '22:30'];
let pubMode = 'day', pubDay = '', calMonth = madridDate().slice(0, 7), PUB = null;
const addMonths = (ym, n) => { const d = new Date(ym + '-15T12:00:00Z'); d.setUTCMonth(d.getUTCMonth() + n); return d.toISOString().slice(0, 7) };
const utcToMadrid = s => { if (!s) return ''; const d = new Date(String(s).replace(' ', 'T') + (/[zZ+]/.test(String(s).slice(10)) ? '' : 'Z')); return isNaN(d) ? '' : d.toLocaleString('sv-SE', { timeZone: 'Europe/Madrid' }).replace(' ', 'T').slice(0, 16) };
const pubAt = r => r.status === 'published' ? utcToMadrid(r.updated_at) : String(r.scheduled_at || '').slice(0, 16);
const nearSlot = t => GRID.reduce((best, g) => Math.abs(mins(g) - mins(t)) < Math.abs(mins(best) - mins(t)) ? g : best, GRID[0]);
const mins = t => +t.slice(0, 2) * 60 + +t.slice(3, 5);
function shortDay(iso) { const d = new Date(iso + 'T12:00:00Z'); return d.toLocaleDateString('es-ES', { weekday: 'short', day: 'numeric', timeZone: 'UTC' }) }
async function publishView(v) {
  const [rows, best] = await Promise.all([api('/api/to-publish'), api('/api/stats/best').catch(() => ({ overall: {}, by_section: {} }))]);
  const predict = (r, t) => ((best.by_section || {})[r.family] || {})[t] || (best.overall || {})[t] || 1;
  const slugs = BRAND === 'all' ? [...new Set([netBrand(), ...rows.map(r => r.brand || 'infolinense')])] : [BRAND];
  const byBrand = {};
  await Promise.all(slugs.map(async b => { byBrand[b] = await api('/api/networks?brand=' + b).catch(() => ({})) }));
  const NETS = ['instagram', 'facebook', 'tiktok'];
  const bname = b => (BRANDS.find(x => x.slug === b) || {}).short || b;
  const noNets = b => !NETS.some(n => (byBrand[b] && byBrand[b][n] || {}).connected);
  const today = madridDate(), now = madridNow();
  if (!pubDay) pubDay = today;
  const queue = rows.filter(r => r.status !== 'published' && !r.scheduled_at)
    .sort((a, b) => ({ urgent: 0, today: 1 }[a.editorial_priority] ?? 2) - ({ urgent: 0, today: 1 }[b.editorial_priority] ?? 2) || String(a.planned_at || '9999').localeCompare(String(b.planned_at || '9999')));
  const placed = rows.filter(r => r.status === 'published' || r.scheduled_at);
  PUB = { rows, queue, placed, byBrand };
  const onDay = d => placed.filter(r => pubAt(r).startsWith(d));
  const statsLink = `<a class="btn small" href="#stats">Estadísticas</a>`;
  const modes = `<div class="seg pubmode" role="tablist">${[['day', 'Día'], ['week', 'Semana'], ['month', 'Mes']].map(([k, n]) => `<label><input type="radio" name="pubmode" value="${k}" ${pubMode === k ? 'checked' : ''}><span>${n}</span></label>`).join('')}</div>`;
  const freeToday = GRID.filter(t => `${pubDay}T${t}` > now && !onDay(pubDay).some(x => Math.abs(mins(pubAt(x).slice(11, 16)) - mins(t)) <= 40));
  const qcard = r => {
    const smart = freeToday.map(t => [t, predict(r, t)]).sort((a, b) => b[1] - a[1])[0];
    const sug = smart && smart[1] >= 1.1 ? `${pubDay}T${smart[0]}` : r.planned_at && String(r.planned_at).slice(0, 16) > now ? String(r.planned_at).slice(0, 16) : '';
    const sugLabel = smart && smart[1] >= 1.1 ? `Mejor hora: ${smart[0]}` : sug ? whenText(sug) : '';
    const netsForCard = availableNetworks(byBrand[r.brand || 'infolinense']);
    return `<article class="q-card" draggable="true" data-aid="${r.id}" style="--bc:${brandOf(r.brand).color}">
      <div class="meta">${brandBadge(r.brand)}${secBadge(r.section, r.brand)}${r.editorial_priority === 'urgent' ? '<span class="flag">Urgente</span>' : ''}${fmtBadge(r)}</div>
      <h3 class="go" data-go="#editor/${r.id}">${esc(r.headline)}</h3>
      ${r.format === 'carousel' && r.carousel_state !== 'terminado' ? '<p class="warn-line small">Texto listo · el carrusel aún no está terminado</p>' : ''}
      ${r.schedule_error ? `<p class="error small">No salió a su hora: ${esc(r.schedule_error)}</p>` : ''}
      ${storySummary(r)}
      ${(r.brand || 'infolinense') !== 'infolinense' && noNets(r.brand) ? `<p class="error small">${esc(bname(r.brand))} sin redes. <a href="#settings">Conectar</a></p>` : ''}
      ${networkPicker(r, netsForCard)}
      <div class="q-actions"><button class="btn small primary" onclick="placeSheet(${r.id})">Elegir hora</button>${sug ? `<button class="btn small ${sugLabel.startsWith('Mejor') ? 'lime' : ''}" onclick="placeAt(${r.id},'${sug.slice(0, 10)}','${sug.slice(11, 16)}')">${esc(sugLabel)}</button>` : ''}<button class="btn small" onclick="publishNow(${r.id},this)">Publicar ya</button>${storyAction(r)}<button class="btn small danger icon" title="Eliminar" aria-label="Eliminar" onclick="removeArticle(${r.id})">×</button></div></article>`;
  };
  const scard = r => {
    const done = r.status === 'published';
    return `<article class="s-card ${done ? 'done' : ''}" ${done ? '' : 'draggable="true"'} data-aid="${r.id}" style="--bc:${brandOf(r.brand).color}">
      <div class="meta">${brandBadge(r.brand)}${secBadge(r.section, r.brand)}${fmtBadge(r)}<span class="s-state ${done ? 'pub' : 'prog'}">${done ? 'Publicada' : 'Programada'}</span>${pubAt(r).slice(11, 16) && !GRID.includes(pubAt(r).slice(11, 16)) && GRID.includes(nearSlot(pubAt(r).slice(11, 16))) && Math.abs(mins(nearSlot(pubAt(r).slice(11, 16))) - mins(pubAt(r).slice(11, 16))) <= 40 ? `<span class="rv-time">${esc(pubAt(r).slice(11, 16))}</span>` : ''}</div>
      <h3 class="go" data-go="#editor/${r.id}">${esc(r.headline)}</h3>
      ${done ? `<div class="row wrap">${r.publish_url ? `<a class="net ok" href="${safeUrl(r.publish_url)}" target="_blank" rel="noopener">Web ✓</a>` : ''}${netStatus(r)}</div>`
        : `<div class="s-actions"><span class="muted small">${schedNets(r)}</span><button class="link small" onclick="publishNow(${r.id},this)">Publicar ya</button><button class="link small" onclick="placeSheet(${r.id})">Cambiar hora</button><button class="link small" onclick="unschedule(${r.id})">Quitar hora</button></div>`}
      ${networkPicker(r, availableNetworks(byBrand[r.brand || 'infolinense']))}
      ${done ? `<button class="btn small" onclick="republishNow(${r.id},this)">Volver a publicar</button>` : ''}
      ${storySummary(r)}<div class="s-actions">${storyAction(r)}</div></article>`;
  };
  const dayHtml = () => {
    const list = onDay(pubDay);
    // franja fija si la hora cae cerca (±40 min); si no, fila propia con su hora (p. ej. publicada a las 02:46)
    const slotFor = t => { const g = nearSlot(t); return Math.abs(mins(g) - mins(t)) <= 40 ? g : t };
    const bySlot = {}; list.forEach(r => { const t = slotFor(pubAt(r).slice(11, 16)); (bySlot[t] = bySlot[t] || []).push(r) });
    const times = [...new Set([...GRID, ...Object.keys(bySlot)])].sort();
    const [rel, long] = dayTitle(pubDay);
    const free = GRID.filter(t => !bySlot[t] && `${pubDay}T${t}` > now).length;
    return `<div class="pub-day">
      <section class="q-col"><header class="col-h"><h2>Listas</h2><b class="count">${queue.length}</b></header>
        <p class="muted small">Revisadas y con imagen. Arrástralas a una hora o pulsa «Elegir hora».</p>
        ${queue.length ? `<button class="btn lime full" id="fillDay" ${free ? '' : 'disabled'}>Rellenar ${free ? free + ' huecos libres' : 'huecos'} de ${esc(rel.toLowerCase())}</button>` : ''}
        <div class="q-list rv-slot" data-queue="1">${queue.map(qcard).join('') || '<p class="rv-empty">Nada en espera. Lo que revises con imagen aparecerá aquí.</p>'}</div></section>
      <section class="s-col"><header class="col-h day-nav"><button class="btn small round" data-dstep="-1" aria-label="Día anterior">‹</button><div><h2>${esc(rel)}</h2><span class="muted small">${esc(long)}</span></div><button class="btn small round" data-dstep="1" aria-label="Día siguiente">›</button></header>
        ${pubDay !== today ? '<button class="link small" data-dgo="today">Volver a hoy</button>' : ''}
        <ol class="slots">${times.map(t => {
          const items = (bySlot[t] || []).sort((a, b) => pubAt(a).localeCompare(pubAt(b)));
          const past = `${pubDay}T${t}` <= now;
          return `<li class="slot ${items.length ? 'full' : 'free'} ${past ? 'past' : ''}" ${past ? '' : `data-date="${pubDay}" data-time="${t}"`}><time>${t}</time><div class="slot-body">${items.map(scard).join('') || (past ? '<span class="slot-empty">—</span>' : `<button class="slot-add" onclick="slotPick('${pubDay}','${t}')">+ Hueco libre</button>`)}</div></li>`;
        }).join('')}</ol></section></div>`;
  };
  const weekStart = addDays(pubDay, -((new Date(pubDay + 'T12:00:00Z').getUTCDay() + 6) % 7));
  const weekHtml = () => `<div class="sum-head"><button class="btn small round" data-wstep="-7" aria-label="Semana anterior">‹</button><h2>Semana del ${esc(shortDay(weekStart))}</h2><button class="btn small round" data-wstep="7" aria-label="Semana siguiente">›</button></div>
    <div class="week">${Array.from({ length: 7 }, (_, i) => addDays(weekStart, i)).map(d => {
      const list = onDay(d).sort((a, b) => pubAt(a).localeCompare(pubAt(b)));
      const pub = list.filter(r => r.status === 'published').length;
      return `<button class="wk-day ${d === today ? 'today' : ''} ${d < today ? 'past' : ''}" data-open="${d}"><span class="wk-name">${esc(dayTitle(d)[0])}</span><span class="wk-date">${esc(shortDay(d))}</span>
        <span class="wk-bar"><i style="width:${Math.min(100, list.length / GRID.length * 100)}%"></i></span><span class="wk-n"><b>${list.length}</b>/${GRID.length} franjas${pub ? ` · ${pub} publicadas` : ''}</span>
        <span class="wk-list">${list.slice(0, 4).map(r => `<span><i>${esc(pubAt(r).slice(11, 16))}</i>${esc(r.headline)}</span>`).join('')}${list.length > 4 ? `<span class="muted">+${list.length - 4} más</span>` : ''}</span></button>`;
    }).join('')}</div>`;
  const monthHtml = () => {
    const first = calMonth + '-01';
    const start = addDays(first, -((new Date(first + 'T12:00:00Z').getUTCDay() + 6) % 7));
    const title = new Date(first + 'T12:00:00Z').toLocaleDateString('es-ES', { month: 'long', year: 'numeric', timeZone: 'UTC' });
    const cells = Array.from({ length: 42 }, (_, i) => addDays(start, i)).filter((d, i) => i < 35 || d.slice(0, 7) === calMonth);
    return `<div class="sum-head"><button class="btn small round" data-mstep="-1" aria-label="Mes anterior">‹</button><h2>${esc(title.charAt(0).toUpperCase() + title.slice(1))}</h2><button class="btn small round" data-mstep="1" aria-label="Mes siguiente">›</button></div>
      <div class="month">${['L', 'M', 'X', 'J', 'V', 'S', 'D'].map(d => `<b class="mo-wd">${d}</b>`).join('')}${cells.map(d => {
        const n = onDay(d).length;
        return `<button class="mo-day ${d === today ? 'today' : ''} ${d.slice(0, 7) !== calMonth ? 'other' : ''} ${d < today ? 'past' : ''}" data-open="${d}"><span>${+d.slice(8, 10)}</span>${n ? `<b class="mo-n">${n}</b>` : ''}</button>`;
      }).join('')}</div><p class="muted small">El número es cuántas noticias hay programadas o publicadas ese día. Pulsa un día para organizarlo.</p>`;
  };
  v.innerHTML = rows.length || pubMode !== 'day' ? `<div class="pub-top">${modes}${statsLink}<span class="muted small">Elige dónde sale cada noticia.</span></div>${pubMode === 'week' ? weekHtml() : pubMode === 'month' ? monthHtml() : dayHtml()}`
    : `<p class="empty">Aún no hay noticias listas para publicar. Llegan aquí cuando están revisadas y tienen imagen.</p>${nextPhase('Ir a Revisar', 'review')}`;
  v.querySelectorAll('[name=pubmode]').forEach(i => i.onchange = () => { pubMode = i.value; if (pubMode === 'month') calMonth = pubDay.slice(0, 7); render() });
  v.querySelectorAll('[data-dstep]').forEach(b => b.onclick = () => { pubDay = addDays(pubDay, +b.dataset.dstep); render() });
  v.querySelectorAll('[data-dgo]').forEach(b => b.onclick = () => { pubDay = today; render() });
  v.querySelectorAll('[data-wstep]').forEach(b => b.onclick = () => { pubDay = addDays(pubDay, +b.dataset.wstep); render() });
  v.querySelectorAll('[data-mstep]').forEach(b => b.onclick = () => { calMonth = addMonths(calMonth, +b.dataset.mstep); render() });
  v.querySelectorAll('[data-open]').forEach(b => b.onclick = () => { pubDay = b.dataset.open; pubMode = 'day'; render() });
  v.querySelectorAll('.q-card,.s-card[draggable="true"]').forEach(c => { c.ondragstart = e => { e.dataTransfer.setData('text/plain', c.dataset.aid); c.classList.add('dragging') }; c.ondragend = () => c.classList.remove('dragging') });
  v.querySelectorAll('.slot[data-time]').forEach(z => {
    z.ondragover = e => { e.preventDefault(); z.classList.add('over') };
    z.ondragleave = () => z.classList.remove('over');
    z.ondrop = e => { e.preventDefault(); z.classList.remove('over'); const aid = +e.dataTransfer.getData('text/plain'); if (aid) placeAt(aid, z.dataset.date, z.dataset.time) };
  });
  const q = v.querySelector('[data-queue]');
  if (q) { q.ondragover = e => e.preventDefault(); q.ondrop = e => { e.preventDefault(); const aid = +e.dataTransfer.getData('text/plain'); if (aid && PUB.placed.some(r => r.id === aid && r.status !== 'published')) unschedule(aid) } }
  if ($('#fillDay')) $('#fillDay').onclick = async e => {
    const b = e.target; b.disabled = true;
    const freeSlots = GRID.filter(t => !onDay(pubDay).some(r => Math.abs(mins(pubAt(r).slice(11, 16)) - mins(t)) <= 40) && `${pubDay}T${t}` > madridNow());
    // franjas inteligentes: cada noticia (por orden de prioridad) a la franja libre donde mejor suele ir su sección
    const left = [...freeSlots], plan = [];
    for (const r of queue) { if (!left.length) break; const t = left.map(x => [x, predict(r, x)]).sort((a, c) => c[1] - a[1] || a[0].localeCompare(c[0]))[0][0]; left.splice(left.indexOf(t), 1); plan.push([r, t]) }
    let ok = 0; const errs = [];
    for (const [k, [r, t]] of plan.entries()) {
      b.textContent = `Programando ${k + 1}/${plan.length}…`;
      try { await placeAt(r.id, pubDay, t, true); ok++ } catch (er) { errs.push('«' + r.headline.slice(0, 40) + '»: ' + er.message) }
    }
    toast(`${ok} programadas` + (errs.length ? ' · ' + errs.slice(0, 2).join(' · ') : '')); render(); counts();
  };
}
// Pone una noticia a un día y hora: ajusta «hoy/mañana» del texto si cambia el día y la programa (web + redes marcadas)
window.placeAt = async (aid, date, time, quiet) => {
  const at = `${date}T${time}`;
  if (at <= madridNow()) { if (quiet) throw new Error('esa hora ya ha pasado'); return toast('Esa hora ya ha pasado') }
  if (!quiet) toast('Programando…');
  try {
    await api(`/api/articles/${aid}/move`, { method: 'POST', body: JSON.stringify({ date, slot: slotOf(at), time }) });
    const r = await api(`/api/articles/${aid}/schedule`, { method: 'POST', body: JSON.stringify({ at, ...publishTargets(aid) }) });
    if (!quiet) { toast('Programada: se publicará sola ' + whenText(r.scheduled_at)); render(); counts() }
  } catch (e) { if (quiet) throw e; toast(e.message); render() }
};
// Franja libre pulsada: elige qué noticia de la cola va ahí (sin arrastrar, va bien en el móvil)
window.slotPick = (date, time) => {
  const q = (PUB && PUB.queue) || [];
  if (!q.length) return toast('No hay noticias en espera');
  const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
  sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Elegir noticia"><h2>${esc(dayTitle(date)[0])} · ${time}</h2><p class="muted small">¿Qué noticia sale a esta hora?</p>
    <div class="pick-list">${q.map(r => `<button class="pick" data-aid="${r.id}">${secBadge(r.section, r.brand)}<span>${esc(r.headline)}</span></button>`).join('')}</div>
    <div class="row"><button class="btn" id="pkNo">Cancelar</button></div></div>`;
  document.body.appendChild(sheet);
  sheet.onclick = e => { if (e.target === sheet) sheet.remove() };
  sheet.querySelector('#pkNo').onclick = () => sheet.remove();
  sheet.querySelectorAll('[data-aid]').forEach(b => b.onclick = () => { sheet.remove(); placeAt(+b.dataset.aid, date, time) });
};
// Elegir día y franja para una noticia (cola o ya programada)
window.placeSheet = aid => {
  const today = madridDate(), now = madridNow();
  const days = Array.from({ length: 7 }, (_, i) => addDays(today, i));
  const taken = (d, t) => (PUB ? PUB.placed : []).some(r => r.id !== aid && pubAt(r).startsWith(d) && Math.abs(mins(pubAt(r).slice(11, 16)) - mins(t)) <= 40);
  let d = pubDay && pubDay >= today ? pubDay : today;
  const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
  const draw = () => {
    sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Elegir hora"><h2>¿Cuándo sale?</h2>
      <div class="chips wrapc">${days.map(x => `<button class="chip ${x === d ? 'on' : ''}" data-d="${x}">${esc(dayTitle(x)[0])}${x > addDays(today, 1) ? ' ' + new Date(x + 'T12:00:00Z').getUTCDate() : ''}</button>`).join('')}</div>
      <div class="pick-slots">${GRID.map(t => { const past = `${d}T${t}` <= now, busy = taken(d, t); return `<button class="pslot ${busy ? 'busy' : ''}" data-t="${t}" ${past ? 'disabled' : ''}>${t}<small>${past ? 'pasada' : busy ? 'ocupada' : 'libre'}</small></button>` }).join('')}</div>
      <label class="small">Otra hora<input type="time" id="psTime"></label>
      <div class="row"><button class="btn" id="psNo">Cancelar</button><button class="btn primary" id="psOk">Usar esa hora</button></div></div>`;
    sheet.querySelectorAll('[data-d]').forEach(b => b.onclick = () => { d = b.dataset.d; draw() });
    sheet.querySelectorAll('[data-t]').forEach(b => b.onclick = () => { sheet.remove(); placeAt(aid, d, b.dataset.t) });
    sheet.querySelector('#psNo').onclick = () => sheet.remove();
    sheet.querySelector('#psOk').onclick = () => { const t = sheet.querySelector('#psTime').value; if (!t) return toast('Escribe una hora'); sheet.remove(); placeAt(aid, d, t) };
  };
  sheet.onclick = e => { if (e.target === sheet) sheet.remove() };
  draw(); document.body.appendChild(sheet);
};
window.scheduleAt = async (id, at, b) => {
  // Siempre se elige el día y la hora (viene propuesta la de la planificación)
  const when = await new Promise(res => {
    const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
    sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Programar"><h2>¿Cuándo se publica?</h2>
      <label>Día y hora<input type="datetime-local" id="schWhen" min="${madridNow()}" value="${defaultWhen(at)}"></label>
      <div class="row"><button class="btn" id="schNo">Cancelar</button><button class="btn primary" id="schOk">Programar</button></div></div>`;
    document.body.appendChild(sheet);
    const close = v => { sheet.remove(); res(v) };
    sheet.onclick = e => { if (e.target === sheet) close('') };
    sheet.querySelector('#schNo').onclick = () => close('');
    sheet.querySelector('#schOk').onclick = () => { const v = sheet.querySelector('#schWhen').value; if (!v || v <= madridNow()) return toast('Elige un día y una hora futuros'); close(v) };
    setTimeout(() => sheet.querySelector('#schWhen').focus(), 50);
  });
  if (!when) return;
  b.disabled = true; b.textContent = 'Programando…';
  try { const r = await api(`/api/articles/${id}/schedule`, { method: 'POST', body: JSON.stringify({ at: when, ...publishTargets(id) }) }); toast('Programada: se publicará sola ' + whenText(r.scheduled_at)); render(); counts() }
  catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Programar' }
};
// Programar: la noticia se publica sola a esa hora (web + redes marcadas). Facebook personal se comparte a mano.
function madridNow() { return new Date().toLocaleString('sv-SE', { timeZone: 'Europe/Madrid' }).replace(' ', 'T').slice(0, 16) }
function defaultWhen(planned) { const p = String(planned || '').slice(0, 16); const now = madridNow(); return p && p > now ? p : now.slice(0, 11) + String(Math.min(23, +now.slice(11, 13) + 1)).padStart(2, '0') + ':00' }
function whenText(iso) { const d = String(iso).slice(0, 10), t = String(iso).slice(11, 16); const today = madridNow().slice(0, 10); const tomorrow = new Date(Date.now() + 864e5).toLocaleDateString('sv-SE', { timeZone: 'Europe/Madrid' }); return (d === today ? 'hoy' : d === tomorrow ? 'mañana' : 'el ' + d.slice(8, 10) + '/' + d.slice(5, 7)) + ' a las ' + t }
function schedNets(r) { return [...(r.scheduled_web !== 0 && webAvailable(r.brand) ? ['Web'] : []), ...(jparse(r.scheduled_networks, []) || []).map(n => NET_NAMES[n])].join(' + ') }
window.scheduleNow = async (id, b) => {
  const at = ($('#when-' + id) || {}).value; if (!at) return toast('Elige día y hora');
  b.disabled = true; b.textContent = 'Programando…';
  try { const r = await api(`/api/articles/${id}/schedule`, { method: 'POST', body: JSON.stringify({ at, ...publishTargets(id) }) }); toast('Programada: se publicará sola ' + whenText(r.scheduled_at)); render(); counts() }
  catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Programar' }
};
window.unschedule = async id => { try { await api(`/api/articles/${id}/unschedule`, { method: 'POST' }); toast('Programación cancelada'); render() } catch (e) { toast(e.message) } };
window.scheduleStory = async (id, b) => {
  const previous = (PUB && PUB.rows || []).find(r => String(r.id) === String(id));
  const when = await new Promise(res => {
    const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
    sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Programar Story"><h2>Programar Story de Instagram</h2>
      <p class="muted small">Se usará la imagen disponible para redes.</p>
      <label>Día y hora<input type="datetime-local" id="storyWhen" min="${madridNow()}" value="${defaultWhen(previous && previous.story_scheduled_at)}"></label>
      <div class="row"><button class="btn" id="storyNo">Cancelar</button><button class="btn primary" id="storyOk">Programar Story</button></div></div>`;
    document.body.appendChild(sheet);
    const close = value => { sheet.remove(); res(value) };
    sheet.onclick = e => { if (e.target === sheet) close('') };
    sheet.querySelector('#storyNo').onclick = () => close('');
    sheet.querySelector('#storyOk').onclick = () => { const value = sheet.querySelector('#storyWhen').value; if (!value || value <= madridNow()) return toast('Elige un día y una hora futuros'); close(value) };
    setTimeout(() => sheet.querySelector('#storyWhen').focus(), 50);
  });
  if (!when) return;
  b.disabled = true; b.textContent = 'Programando Story…';
  try {
    const r = await api(`/api/articles/${id}/story/schedule`, { method: 'POST', body: JSON.stringify({ at: when }) });
    toast('Story de Instagram programada: ' + whenText(r.scheduled_at)); render();
  } catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Programar Story IG' }
};
window.unscheduleStory = async (id, b) => {
  if (b) { b.disabled = true; b.textContent = 'Cancelando…' }
  try { await api(`/api/articles/${id}/story/unschedule`, { method: 'POST' }); toast('Story cancelada'); render() }
  catch (e) { toast(e.message); if (b) { b.disabled = false; b.textContent = 'Cancelar Story' } }
};
window.setTime = async (id, p, value) => { if (!value) return; try { await api(`/api/candidates/${id}/triage`, { method: 'POST', body: JSON.stringify({ priority: p, planned_at: value + ':00' }) }); toast('Hora fijada'); render() } catch (e) { toast(e.message) } };
function publishTargets(id) {
  const picker = document.querySelector('.netpick[data-aid="' + id + '"]');
  if (picker) {
    const selected = [...picker.querySelectorAll('input:checked')].map(i => i.value).filter(n => n !== 'web');
    rememberNetworks(id, selected);
    const web = Boolean(picker.querySelector('input[value="web"]:checked'));
    publishWebPrefs[id] = web;
    try { localStorage.setItem(WEB_PREFS_KEY, JSON.stringify(publishWebPrefs)) } catch (e) { }
    return { networks: selected, publish_web: web };
  }
  const key = String(id);
  const row = PUB && (PUB.rows || []).find(r => String(r.id) === key);
  const networks = row ? selectedNetworks(row, availableNetworks(PUB.byBrand[row.brand || 'infolinense'])) : publishNetworkPrefs[key] ?? null;
  return { networks, publish_web: publishWebPrefs[key] ?? null };
}
function publishReport(r) { const lines = (r.results || []).filter(x => x.message).map(x => (x.ok ? '✓ ' : '') + x.message); toast(lines.join(' · ') || (r.published ? 'Publicada' : r.message || 'Aprobada')) }
window.publishNow = async (id, b) => { b.disabled = true; b.textContent = 'Publicando…'; try { const r = await api(`/api/articles/${id}/publish`, { method: 'POST', body: JSON.stringify(publishTargets(id)) }); publishReport(r); render(); counts() } catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Publicar' } };
window.republishNow = async (id, button, fromEditor = false) => {
  button.disabled = true;
  button.textContent = 'Volviendo a publicar…';
  try {
    if (fromEditor) await saveArticle();
    const requestId = button.dataset.requestId || crypto.randomUUID();
    button.dataset.requestId = requestId;
    const result = await api(`/api/articles/${id}/republish`, {
      method: 'POST', body: JSON.stringify({ ...publishTargets(id), request_id: requestId }),
    });
    publishReport(result);
    render();
    counts();
  } catch (error) {
    toast(error.message);
    button.disabled = false;
    button.textContent = 'Volver a publicar';
  }
};
// Facebook personal: Meta no deja publicar en perfiles por programa, así que se comparte a mano.
// 1.ª pulsación: prepara imagen y texto. 2.ª: abre el menú «Compartir» del móvil (o descarga la imagen y abre Facebook).
const shareKits = {};
function prepareShare(id) {
  if (!shareKits[id]) shareKits[id] = (async () => {
    const k = await api(`/api/articles/${id}/share`);
    const files = [];
    for (const [i, u] of k.images.entries()) { const r = await fetch(u); if (r.ok) files.push(new File([await r.blob()], `infolinense-${id}-${i + 1}.jpg`, { type: 'image/jpeg' })) }
    return { text: k.text + (k.link ? '\n\n' + k.link : ''), files };
  })().catch(e => { delete shareKits[id]; throw e });
  return shareKits[id];
}
async function doShare(kit) {
  const copied = navigator.clipboard ? navigator.clipboard.writeText(kit.text).then(() => true, () => false) : Promise.resolve(false);
  if (kit.files.length && navigator.canShare && navigator.canShare({ files: kit.files })) {
    try { await navigator.share({ files: kit.files, text: kit.text }); toast((await copied) ? 'Elige Facebook. El texto va copiado: si no aparece, mantén pulsado y «Pegar»' : 'Compartido'); return true }
    catch (e) { if (e.name === 'AbortError') return true; if (e.name === 'NotAllowedError') return false }
  }
  for (const f of kit.files) { const a = document.createElement('a'); a.href = URL.createObjectURL(f); a.download = f.name; document.body.appendChild(a); a.click(); a.remove() }
  window.open('https://www.facebook.com/', '_blank', 'noopener');
  toast((await copied) ? 'Imagen descargada y texto copiado. En Facebook: «¿Qué estás pensando?» → pega el texto y añade la foto' : 'Imagen descargada. Copia el texto con el botón «Copiar»');
  return true;
}
// Un toque: si la imagen ya está preparada se abre «Compartir» al momento; si no, se prepara y se intenta en el mismo toque.
window.shareFb = async (id, b) => {
  const label = b ? b.textContent : '';
  if (b) { b.disabled = true; b.textContent = 'Preparando…' }
  try {
    const kit = await prepareShare(id);
    if (!(await doShare(kit)) && b) { b.textContent = 'Compartir ahora'; toast('Listo: pulsa «Compartir ahora»'); return }
    if (b) b.textContent = label;
  } catch (e) { toast(e.message); if (b) b.textContent = label } finally { if (b) b.disabled = false }
};
// Tras publicar: barra fija con el botón para compartir en Facebook (la imagen se prepara mientras tanto)
function fbDone(r) { return (r.results || []).some(x => x.network === 'facebook' && x.ok) }
function offerFacebook(id) {
  prepareShare(id).catch(() => { });
  let bar = $('#fbbar'); if (!bar) { bar = document.createElement('div'); bar.id = 'fbbar'; document.body.appendChild(bar) }
  bar.innerHTML = `<span>Publicada. ¿Y en tu Facebook?</span><button class="btn primary small">Compartir en Facebook</button><button class="link" aria-label="Cerrar">✕</button>`;
  bar.querySelector('.primary').onclick = e => { shareFb(id, e.target).then(() => bar.remove()) };
  bar.querySelector('.link').onclick = () => bar.remove();
}
window.retryNet = async (id, net, b) => { b.disabled = true; b.textContent = 'Publicando…'; try { const r = await api(`/api/articles/${id}/networks/${net}`, { method: 'POST' }); toast((r.ok ? '✓ ' : '') + r.message); render() } catch (e) { toast(e.message); b.disabled = false } };
/* ---------- Editor ---------- */
function cw(c) { const W = { ' ': .26, '.': .28, ',': .28, ':': .28, ';': .28, '-': .36, "'": .25 }; if (c in W) return W[c]; if ('iljIJ1!¡íÍ'.includes(c)) return .33; if ('tf'.includes(c)) return .40; if ('mwMW'.includes(c)) return .92; if (c !== c.toLowerCase()) return .72; if (/[0-9]/.test(c)) return .62; return .60 }
function lines(t) { let n = 0, cur = ''; for (const w of String(t || '').split(/\s+/).filter(Boolean)) { const x = (cur + ' ' + w).trim(); if ([...x].reduce((a, c) => a + cw(c), 0) * 74 <= 870 || !cur) cur = x; else { n++; cur = w } } return n + (cur ? 1 : 0) }

window.aiWrite = async b => {
  if (!confirm('¿Redactar esta noticia con IA? Se sustituye lo que hayas escrito.')) return;
  b.disabled = true; b.textContent = 'Redactando… (puede tardar un minuto)';
  try { const a = await api(`/api/articles/${editorId}/research-more`, { method: 'POST' }); toast('Redactada'); go('editor/' + a.id) }
  catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Redactar con IA' }
};
async function editor(v) {
  const [a, kit] = await Promise.all([api(`/api/articles/${editorId}`), api(`/api/articles/${editorId}/kit`)]);
  const networkState = await api('/api/networks?brand=' + encodeURIComponent(a.brand || 'infolinense')).catch(() => ({}));
  cache.article = a; cache.kit = kit;
  const options = jparse(a.headline_options_json, []), missing = jparse(a.missing_data_json, []), srcs = jparse(a.sources_json, []);
  const published = a.status === 'published';
  const previewMarkup = kit.image_url
    ? `<img id="preview" alt="Diseño original de Canva">`
    : kit.photo_download_url ? `<img id="preview" alt="Foto seleccionada">` : `<p class="empty">Sin foto todavía</p>`;
  v.innerHTML = `<div class="editor">
    <section class="visual">
      <div class="frame" id="frame">${previewMarkup}</div>
      ${kit.image_url ? '<p class="muted small">Diseño para redes.</p>' : kit.photo_download_url && ['user_upload', 'web_photo'].includes(kit.image_kind) ? '<p class="muted small">Tu foto está lista para la web y las redes.</p>' : ''}
      <div class="row wrap">
        <button class="btn small" onclick="photoPanel()">Cambiar foto</button>
        <button class="btn small" onclick="autoPhoto()">Foto automática</button>
        ${kit.canva_url ? `<a class="btn primary small" href="${safeUrl(kit.canva_url)}" target="_blank" rel="noopener">Abrir y editar en Canva</a><button class="btn small" type="button" id="syncCanvaBtn" onclick="syncCanva()">Actualizar imagen desde Canva</button><button class="btn small" id="canvaBtn" onclick="makeCanva()">Crear diseño nuevo</button>` : `<button class="btn primary small" id="canvaBtn" onclick="makeCanva()">Crear diseño en Canva</button>`}
        ${kit.image_url ? `<button class="btn small" onclick="download('/media/render/${a.id}.png','infolinense-${a.id}.png')">Descargar imagen</button>` : kit.photo_download_url ? `<button class="btn small" onclick="download('${kit.photo_download_url}','infolinense-${a.id}.jpg')">Descargar foto</button>` : ''}
      </div>
      ${kit.canva_url ? `<div class="canva-flow"><b>Edición en Canva</b><span>Abre el diseño, cambia allí el tamaño del titular o el encuadre de la foto, guarda y vuelve para actualizar la imagen.</span></div>` : ''}
      <div id="photos"></div>
    </section>
    <section class="fields">
      <div class="meta"><span class="st st-${a.status}">${STATUS[a.status] || a.status}</span>${a.source_url ? `<a href="${safeUrl(a.source_url)}" target="_blank" rel="noopener noreferrer">Fuente: ${esc(a.outlet || a.source_name || host(a.source_url))}</a>` : ''}${published && a.publish_url ? `<a href="${safeUrl(a.publish_url)}" target="_blank" rel="noopener">Ver en la web</a>` : ''}</div>
      ${a.focus ? `<p class="focus"><b>Enfoque:</b> ${esc(a.focus)}</p>` : ''}
      ${published ? '' : `<div class="row wrap"><button class="btn small" id="aiWrite" title="Solo cuando lo necesites: usa la IA">Redactar con IA</button><span class="muted small">Opcional. Si no, rellena tú los huecos.</span></div>`}
      ${BRANDS.length > 1 ? `<label>Medio<select id="f-brand">${BRANDS.map(b => `<option value="${b.slug}" ${b.slug === (a.brand || 'infolinense') ? 'selected' : ''}>${esc(b.name)}</option>`).join('')}</select></label>` : ''}
      <label>Sección<select id="f-section">${sectionOptions(a.brand, a.section)}</select></label>
      <label id="labelBox" ${freeSection(a.brand) && a.section === freeSection(a.brand) ? '' : 'hidden'}>Título de la etiqueta en la imagen<input id="f-section_label" maxlength="40" value="${esc(a.section_label || '')}" placeholder="Ej.: Consejo de Hermandades"></label>
      <label>Titular <span class="muted" id="fit"></span><textarea id="f-headline" rows="2">${esc(a.headline)}</textarea></label>
      ${options.length ? `<details class="alts"><summary>7 titulares alternativos</summary>${options.map((h, i) => `<button class="alt" data-i="${i}">${esc(h)}</button>`).join('')}<button class="link" id="moreHeads">Proponer otros 7</button></details>` : `<button class="link" id="moreHeads">Proponer 7 titulares</button>`}
      <label>Entradilla <span class="muted" id="sub"></span><textarea id="f-subtitle" rows="3">${esc(a.subtitle)}</textarea></label>
      <p class="muted small">La imagen de Canva lleva exactamente este titular y esta entradilla.</p>
      <label>Texto <span class="muted" id="count"></span><textarea id="f-body" rows="16" maxlength="2200">${esc(a.body)}</textarea></label>
      <details class="alts" id="carousel"><summary>${a.carousel_suitable ? 'Carrusel recomendado' : 'Carrusel'}</summary><div id="carouselBox"><p class="muted small">${esc(a.carousel_reason || '')}</p><button class="btn small" onclick="carousel()">Preparar diapositivas</button></div></details>
    </section>
  </div>
  <section class="panel"><h2>Formato</h2>${formatPicker(a.candidate_id, a)}</section>
  <section class="panel" id="videoPanel"><h2>Vídeo</h2><div id="videoBox"><p class="muted small">Cargando…</p></div></section>
  <details class="panel net-texts"><summary><b>Texto por red</b> <span class="muted small">opcional: si lo dejas vacío, va el texto de la noticia</span></summary>
    ${['instagram', 'facebook', 'tiktok'].map(n => `<label>${NET_NAMES[n]} <span class="muted small" id="ntc-${n}"></span><textarea rows="5" data-nt="${n}" maxlength="2200">${esc((jparse(a.network_texts, {}) || {})[n] || '')}</textarea></label>`).join('')}
    <p class="muted small">Los hashtags del medio se añaden solos al final. Puedes poner más aquí.</p><button class="btn small" onclick="saveNetTexts()">Guardar textos</button></details>
  <section class="panel checks" id="checks"><div class="row"><h2 class="grow">Revisión automática</h2><button class="btn small" onclick="runChecks(0)">Volver a revisar</button><button class="btn small lime" onclick="runChecks(1)">Revisar con IA</button></div><div id="checkList"><p class="muted small">Revisando…</p></div></section>
  ${networkPicker(a, availableNetworks(networkState))}
  <div class="actions">
    <button class="btn" onclick="save(true)">Guardar</button>
    <button class="btn" onclick="copyText()">Copiar</button>
    ${published ? `<button class="btn primary" id="pubBtn" onclick="republishNow(${a.id},this,true)">Volver a publicar</button>` : a.status === 'draft' ? `<button class="btn primary" onclick="reviewed()">Revisada</button>` : `<button class="btn primary" id="pubBtn" onclick="publish()">Publicar</button>`}
    <button class="btn danger" onclick="removeArticle(${a.id})">${published ? 'Quitar del panel' : 'Eliminar'}</button>
  </div>`;
  setTimeout(() => { runChecks(0); drawVideo(a) }, 0);
  const f = id => $(`#f-${id}`);
  const fit = () => {
    const B = brandOf(f('brand') ? f('brand').value : a.brand);
    if (B.slug !== 'infolinense' && B.headline_lines) {  // Cofrade/Carnaval: líneas de unos N caracteres
      const c = B.line_chars || 30, want = B.headline_lines, t = f('headline').value.trim();
      let n = 0, cur = ''; for (const w of t.split(/\s+/).filter(Boolean)) { const x = (cur + ' ' + w).trim(); if (x.length <= c || !cur) cur = x; else { n++; cur = w } } n += cur ? 1 : 0;
      $('#fit').textContent = n === want ? `${n} líneas, perfecto` : n < want ? `${n} de ${want} líneas: alárgalo un poco` : `${n} líneas: acórtalo a ${want}`;
      $('#fit').className = n > want ? 'error' : 'muted'; return;
    }
    const n = lines(f('headline').value);
    $('#fit').innerHTML = n <= 3 ? `${n} ${n === 1 ? 'línea' : 'líneas'} en la imagen` : n === 4 ? '4 líneas: la imagen usa letra algo más pequeña' : `${n} líneas: no cabe <button class="link" type="button" onclick="shortenHead()">Acortar con IA</button>`;
    $('#fit').className = n <= 3 ? 'muted' : n === 4 ? 'muted' : 'error' };
  const sub = () => { const n = f('subtitle').value.trim().length; $('#sub').textContent = n <= 165 ? `${n} / 165` : `${n} / 165: no cabe en la imagen, acórtala`; $('#sub').className = n <= 165 ? 'muted' : 'error' };
  const count = () => $('#count').textContent = `${f('body').value.length} / 2.200`;
  f('section').onchange = () => { const fs = freeSection(f('brand') ? f('brand').value : a.brand); $('#labelBox').hidden = !(fs && f('section').value === fs) };
  if (f('brand')) f('brand').onchange = async e => { const b = e.target.value; f('section').innerHTML = sectionOptions(b, ''); try { await saveArticle(); toast('Ahora es de ' + brandOf(b).name + ': crea la imagen con su plantilla'); render() } catch (er) { toast(er.message) } };
  f('headline').oninput = fit; f('subtitle').oninput = sub; f('body').oninput = count; fit(); sub(); count();
  if ($('#aiWrite')) $('#aiWrite').onclick = e => aiWrite(e.target);
  v.querySelectorAll('.alt').forEach(b => b.onclick = () => { f('headline').value = options[b.dataset.i]; fit(); toast('Titular cambiado') });
  $('#moreHeads').onclick = async e => { e.target.textContent = 'Pensando…'; try { await saveArticle(); await api(`/api/articles/${a.id}/headlines`, { method: 'POST' }); render() } catch (er) { toast(er.message); e.target.textContent = 'Reintentar' } };
  const img = $('#preview');
  if (img) img.src = await blobUrl(kit.image_url || kit.photo_download_url);
  else autoPhoto();
}
function sectionOptions(brand, current) {
  const list = (!brand || brand === 'infolinense') ? SECTIONS.map(s => s[0]) : (brandOf(brand).sections || []);
  const all = current && !list.includes(current) ? [current, ...list] : list;
  return all.map(s => `<option ${s === current ? 'selected' : ''}>${esc(s)}</option>`).join('');
}
function freeSection(brand) { return brand && brand !== 'infolinense' ? brandOf(brand).free_title_section || '' : '' }
function values() { const o = {}; ['section', 'headline', 'subtitle', 'body', 'brand', 'section_label'].forEach(k => { const el = $(`#f-${k}`); if (el) o[k] = el.value }); return o }
async function saveArticle(say) {
  const changes = Object.fromEntries(Object.entries(values()).filter(([key, value]) => value !== String(cache.article?.[key] ?? (key === 'brand' ? 'infolinense' : ''))));
  if (Object.keys(changes).length) cache.article = await api(`/api/articles/${editorId}`, { method: 'PUT', body: JSON.stringify(changes) });
  if (say) toast('Guardado');
}
window.save = s => saveArticle(s).catch(e => toast(e.message));
window.shortenHead = async () => { try { await saveArticle(); const r = await api(`/api/articles/${editorId}/shorten`, { method: 'POST' }); $('#f-headline').value = r.headline; $('#f-headline').dispatchEvent(new Event('input')); toast('Titular acortado') } catch (e) { toast(e.message) } };
window.copyText = async () => { const o = values(); await navigator.clipboard.writeText([o.headline, o.subtitle, o.body].filter(Boolean).join('\n\n')); toast('Texto copiado') };
window.makeCanva = async () => {
  const b = $('#canvaBtn'); b.disabled = true; b.textContent = 'Creando en Canva…';
  try { await saveArticle(); const r = await api(`/api/articles/${editorId}/canva`, { method: 'POST' }); toast(r.url ? 'Diseño creado. Ábrelo en Canva para editar el titular y la foto.' : (r.export_error || 'Diseño creado en Canva')); render() }
  catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Crear diseño en Canva' }
};
window.syncCanva = async () => {
  const b = $('#syncCanvaBtn'); if (!b) return;
  const current = cache.article || {}, valuesNow = values();
  const changed = ['headline','subtitle','section','brand','section_label'].some(k => valuesNow[k] != null && String(valuesNow[k]) !== String(current[k] ?? ''));
  if (changed) { toast('Guarda los cambios del texto y crea un diseño nuevo antes de actualizarlo'); return }
  b.disabled = true; b.textContent = 'Actualizando…';
  const publishButton = $('#pubBtn');
  if (publishButton) publishButton.disabled = true;
  try { await api(`/api/articles/${editorId}/canva/export`, { method: 'POST' }); toast('Imagen actualizada desde Canva'); render() }
  catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Actualizar imagen desde Canva'; if (publishButton) publishButton.disabled = false }
};
let checkErrors = 0, checkForce = 0;
window.runChecks = async ai => {
  const box = $('#checkList'); if (!box) return;
  box.innerHTML = `<p class="muted small">${ai ? 'La IA está revisando…' : 'Revisando…'}</p>`;
  try {
    if (ai) await saveArticle();
    const r = await api(`/api/articles/${editorId}/check${ai ? '?ai=1' : ''}`);
    checkErrors = r.items.filter(x => x.level === 'error').length;
    box.innerHTML = r.items.length ? `<ul class="checklist">${r.items.map(x => `<li class="ck ${x.level}"><b>${esc(x.field)}</b> ${esc(x.message)}</li>`).join('')}</ul>` : '<p class="ok">Todo en orden: sin fallos detectados.</p>';
  } catch (e) { box.innerHTML = `<p class="error small">${esc(e.message)}</p>` }
};
window.reviewed = async () => {
  try {
    await saveArticle();
    await runChecks(0);
    if (checkErrors && checkForce !== editorId) {
      checkForce = editorId; $('#checks').scrollIntoView({ behavior: 'smooth' });
      return toast(`Hay ${checkErrors} ${checkErrors === 1 ? 'fallo' : 'fallos'}: corrígelos o pulsa «Revisada» otra vez`);
    }
    await api(`/api/articles/${editorId}/ready`, { method: 'POST' });
    const next = reviewIds.filter(x => x !== editorId)[0];
    reviewIds = reviewIds.filter(x => x !== editorId);
    toast('Revisada: pasa a Publicar'); counts();
    if (next) go('editor/' + next); else go('publish');
  } catch (e) { toast(e.message) }
};
window.publish = async () => {
  const b = $('#pubBtn'); b.disabled = true; b.textContent = 'Publicando…';
  try {
    await saveArticle();
    const targets = publishTargets(editorId);
    const r = await api(`/api/articles/${editorId}/publish`, { method: 'POST', body: JSON.stringify(targets) });
    publishReport(r);
    if (r.published && (targets.networks === null || targets.networks.includes('facebook')) && !fbDone(r)) offerFacebook(editorId);
    render();
  }
  catch (e) { toast(e.message); b.disabled = false; b.textContent = 'Publicar' }
};
window.autoPhoto = async () => {
  const frame = $('#frame'); if (frame) frame.innerHTML = '<p class="muted"><span class="spin"></span> Buscando foto en internet…</p>';
  try { await api(`/api/articles/${editorId}/photo/auto`, { method: 'POST' }); render() }
  catch (e) { if (frame) frame.innerHTML = `<p class="empty">${esc(e.message)}</p>` }
};
function suggestedPhotoQuery() {
  const article = cache.article || {};
  const explicit = String(article.photo_query || (cache.kit || {}).photo_query || '').trim();
  if (explicit) return explicit;
  const stop = new Set(['para', 'como', 'sobre', 'desde', 'hasta', 'entre', 'tras', 'ante', 'linea', 'línea',
    'concepcion', 'concepción', 'ayuntamiento', 'municipal', 'linense', 'linenses', 'según', 'segun',
    'este', 'esta', 'estos', 'estas', 'tiene', 'será', 'sera', 'han', 'más', 'mas']);
  const title = article.headline || article.source_title || '';
  const words = (title.match(/[A-Za-zÁÉÍÓÚÑÜáéíóúñü0-9]{4,}/g) || [])
    .filter(word => !stop.has(word.toLocaleLowerCase('es'))).slice(0, 6);
  return (words.join(' ') || article.section || 'noticias') + ' La Línea';
}
window.photoPanel = async (q = '', refresh = false) => {
  const box = $('#photos'); box.innerHTML = '<p class="muted"><span class="spin"></span> Buscando fotos…</p>';
  try {
    const imgs = await api(`/api/articles/${editorId}/photos${q ? '?q=' + encodeURIComponent(q) : refresh ? '?refresh=true' : ''}`);
    cache.photos = imgs;
    const query = q || cache.article.photo_query || (cache.kit || {}).photo_query || suggestedPhotoQuery();
    const gUrl = 'https://www.google.com/search?tbm=isch&hl=es&q=' + encodeURIComponent(query);
    box.innerHTML = `<form class="row" id="pq"><input name="q" placeholder="Escribe como en Google Imágenes" value="${esc(query)}"><button class="btn small">Buscar</button></form>
      <p class="muted small">¿No te gusta ninguna? <a href="${gUrl}" target="_blank" rel="noopener" id="gLink">Abrir en Google Imágenes</a>, pulsa la foto, «Copiar dirección de la imagen» y pégala aquí:</p>
      <form class="row" id="pu"><input name="u" type="url" placeholder="Pega aquí el enlace de la foto" inputmode="url"><button class="btn small">Usar</button></form>
      <div class="gallery">${imgs.map((im, i) => `<button class="pic" data-i="${i}"><img src="${safeUrl(im.url)}" loading="lazy" referrerpolicy="no-referrer" alt="" onerror="this.parentElement.remove()"><span>${esc(im.source_name || host(im.source))}</span></button>`).join('') || '<p class="muted">Ningún buscador devolvió fotos. Prueba con otras palabras o usa «Abrir en Google Imágenes».</p>'}</div>
      <div class="row wrap"><button class="link" type="button" id="again">Buscar de nuevo en la noticia</button><label class="link upload">Subir foto<input type="file" accept="image/jpeg,image/png,image/webp" hidden id="up"></label></div>`;
    const resultCount = document.createElement('p');
    resultCount.className = 'muted small'; resultCount.textContent = imgs.length + (imgs.length === 1 ? ' resultado de imagen' : ' resultados de imagen');
    $('#pq').after(resultCount);
    $('#pq').onsubmit = e => { e.preventDefault(); photoPanel(e.target.q.value) };
    $('#pq').q.oninput = e => { $('#gLink').href = 'https://www.google.com/search?tbm=isch&hl=es&q=' + encodeURIComponent(e.target.value) };
    $('#pu').onsubmit = async e => { e.preventDefault(); const u = e.target.u.value.trim(); if (!u) return; try { await saveArticle(); await api(`/api/articles/${editorId}/photo`, { method: 'POST', body: JSON.stringify({ url: u, source: u }) }); toast('Foto cambiada'); render() } catch (er) { toast(er.message) } };
    $('#again').onclick = () => photoPanel('', true);
    box.querySelectorAll('.pic').forEach(b => b.onclick = async () => { try { await saveArticle(); await api(`/api/articles/${editorId}/photo`, { method: 'POST', body: JSON.stringify(cache.photos[b.dataset.i]) }); toast('Foto cambiada'); render() } catch (e) { toast(e.message) } });
    $('#up').onchange = async e => { const fd = new FormData(); fd.append('file', e.target.files[0]); try { await saveArticle(); await api(`/api/articles/${editorId}/photo/upload`, { method: 'POST', body: fd }); toast('Foto subida'); render() } catch (er) { toast(er.message) } };
  } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>` }
};
window.carousel = async () => {
  const box = $('#carouselBox'); box.innerHTML = '<p class="muted"><span class="spin"></span> Preparando…</p>';
  try {
    await saveArticle(); const r = await api(`/api/articles/${editorId}/carousel`, { method: 'POST' });
    box.innerHTML = r.suitable ? `<ol class="slides">${r.slides.map(s => `<li><b>${esc(s.title)}</b><br>${esc(s.text)}</li>`).join('')}</ol>
      <div class="row wrap"><button class="btn small" id="cDesign">Crear diapositivas en Canva</button><button class="link" onclick="carousel()">Rehacer</button></div>`
      : `<p class="muted small">No compensa hacer carrusel: ${esc(r.reason)}</p>`;
    const d = $('#cDesign');
    if (d) d.onclick = async () => { d.disabled = true; d.textContent = 'Creando…'; try { const x = await api(`/api/articles/${editorId}/carousel/design`, { method: 'POST', body: JSON.stringify({ photo_urls: [cache.article.image_url] }) }); toast('Carrusel listo'); download(x.download_url, `infolinense-carrusel-${editorId}.zip`) } catch (e) { toast(e.message) } finally { d.disabled = false; d.textContent = 'Crear diapositivas en Canva' } };
  } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p><button class="btn small" onclick="carousel()">Reintentar</button>` }
};

/* ---------- Ajustes ---------- */
let settingsBrand = null;
async function settings(v) {
  settingsBrand = settingsBrand || netBrand();
  const SB = settingsBrand, B = brandOf(SB), q = '?brand=' + SB;
  const [h, caps, allSrcs, nets] = await Promise.all([api('/api/health'), api('/api/capabilities'), api('/api/sources'), api('/api/networks' + q).catch(() => ({}))]);
  const srcs = allSrcs.filter(s => (s.brand || 'infolinense') === SB && s.kind !== 'social');
  const isMain = SB === 'infolinense';
  const T = B.templates || {};
  v.innerHTML = `<section class="panel brandpick"><h2>Medio</h2><p class="muted small">Plantilla de Canva, redes, web y fuentes de cada medio.</p>
      <div class="chips">${BRANDS.map(b => `<button class="bchip ${b.slug === SB ? 'on' : ''}" data-sb="${b.slug}" style="--c:${b.color}">${esc(b.name)}</button>`).join('')}</div></section>
    <section class="panel"><h2>${esc(B.name)} · Canva y textos</h2>
      <form id="brandForm" class="stack">
        <label>Plantilla de marca de Canva (pega el enlace)<input name="main" value="${esc(T.main || (isMain ? caps.canva_template_url || '' : ''))}" placeholder="https://www.canva.com/brand/brand-templates/…"></label>
        <details class="alts"><summary>Variantes según las líneas del titular (opcional)</summary>
          <label>Titular de 1 línea<input name="t1" value="${esc(T['1'] || '')}"></label>
          <label>Titular de 2 líneas<input name="t2" value="${esc(T['2'] || '')}"></label>
          <label>Titular de 4 líneas<input name="t4" value="${esc(T['4'] || '')}"></label></details>
        ${isMain ? '' : `<label>Secciones (una por línea${B.page_mode === 'section' ? '; cada una es una página de la plantilla, en este orden' : ''})<textarea name="sections" rows="${Math.min(20, (B.sections || []).length + 1)}">${esc((B.sections || []).join('\n'))}</textarea></label>
        <div class="row wrap"><label>Líneas del titular<input name="headline_lines" type="number" min="0" max="6" value="${esc(B.headline_lines || 0)}"></label>
        <label>Caracteres por línea<input name="line_chars" type="number" min="10" max="60" value="${esc(B.line_chars || 30)}"></label></div>
        <label><input type="checkbox" name="by_section" ${B.page_mode === 'section' ? 'checked' : ''}> Cada sección tiene su página en la plantilla</label>
        <label>Página para los carruseles (0 = la de la noticia)<input name="carousel_page" type="number" min="0" max="50" value="${esc(B.carousel_page || 0)}"></label>
        <label>Página que se exporta si no va por secciones<input name="page" type="number" min="1" max="50" value="${esc(B.page || 1)}"></label>`}
        <label>Hashtags en redes<input name="hashtags" value="${esc(B.hashtags || '')}"></label>
        <button class="btn small primary">Guardar</button></form>
      <p class="muted small">En la plantilla de Canva, los campos de datos deben llamarse <b>HEADLINE</b> (titular), <b>SUMMARY</b> (entradilla), <b>PHOTO</b> (foto)${isMain ? ' y <b>SECTION</b>' : ' y, si tiene, <b>SECTION</b>'}.</p></section>
    <section class="panel"><h2>Automático</h2>
      <label class="switch"><input type="checkbox" id="pAyto"> Marcar solas para hoy las noticias del Ayuntamiento del día</label>
      <label class="switch"><input type="checkbox" id="pCanva"> Crear la imagen de Canva al redactar lo de hoy</label></section>
    <section class="panel"><h2>Redacción con IA</h2>
      <p>${h.ai_configured ? `Redacta ${{ openai: 'ChatGPT', anthropic: 'Claude', gemini: 'Gemini (gratis)' }[h.ai_provider] || h.ai_provider}.` : 'Sin IA: los borradores se preparan a partir de la fuente. Añade GEMINI_API_KEY (gratis) en Railway.'}</p>
      <p class="muted small">${h.paid_ai_allowed ? 'Las IA de pago están permitidas.' : 'Modo sin coste: ChatGPT y Claude están desactivados aunque tengan clave.'}</p>
      <button class="btn small" id="aiCheck">Comprobar ahora</button><div id="aiOut"></div></section>
    <section class="panel"><h2>Búsqueda de fotos</h2><p class="muted small">Comprueba qué buscadores de imágenes responden desde el servidor.</p>
      <button class="btn small" id="photoCheck">Comprobar fotos</button><div id="photoOut"></div></section>
    <section class="panel"><h2>Canva</h2><p>${caps.canva_connected ? 'Conectado. Las imágenes usan tu plantilla de noticias.' : caps.canva_configured ? 'Falta autorizar la conexión.' : 'Faltan las credenciales de Canva en Railway.'}</p>
      ${caps.canva_configured ? `<button class="btn small" id="canvaConn">${caps.canva_connected ? 'Volver a conectar' : 'Conectar Canva'}</button>` : ''}</section>
    <section class="panel"><h2>Redes sociales de ${esc(B.name)}</h2>
      <p class="muted small">Solo se publica cuando pulsas «Publicar» o a la hora programada. Se usa la imagen de Canva (o el carrusel, si lo has creado) y el texto de la noticia.</p>
      <div class="netrow"><b>Instagram</b>
        <p>${nets.instagram && nets.instagram.connected ? 'Conectado: @' + esc(nets.instagram.name || 'cuenta') + '. Se publica automático al pulsar «Publicar».' : nets.instagram_login ? 'Sin conectar.' : 'Faltan INSTAGRAM_APP_ID e INSTAGRAM_APP_SECRET en Railway.'}</p>
        ${nets.instagram_login ? `<div class="row wrap"><button class="btn small" id="igConn">${nets.instagram && nets.instagram.direct ? 'Volver a conectar' : 'Conectar Instagram'}</button>${nets.instagram && nets.instagram.direct ? '<button class="link" id="igOff">Desconectar</button>' : ''}</div>` : ''}
        ${nets.instagram_callback ? `<details class="alts"><summary>Datos técnicos (ya configurados, no hace falta tocarlos)</summary><p class="muted small">Dirección de retorno para «Instagram → Configuración de la API con inicio de sesión de Instagram»: <code>${esc(nets.instagram_callback)}</code></p></details>` : ''}
        <details class="alts"><summary>Instagram en Buffer · Stories y carruseles de 20</summary>
          <p class="muted small">${nets.instagram && nets.instagram.stories_via_buffer ? 'Canal conectado' + (nets.instagram.name ? ': @' + esc(nets.instagram.name) : '') + '.' : 'Conecta Instagram en Buffer → Channels y añade aquí una clave API personal de Buffer. Si la clave de TikTok ya incluye un solo canal de Instagram, el panel intentará detectarlo al programar.'}</p>
          <form id="bufferInstagram" class="stack"><input name="token" type="password" placeholder="Clave API personal de Buffer" autocomplete="off" required><input name="channel_id" placeholder="ID de canal (solo si hay varios Instagram)" autocomplete="off"><button class="btn small">${nets.instagram && nets.instagram.stories_via_buffer ? 'Actualizar canal de Stories' : 'Conectar Instagram para Stories'}</button></form>
          ${nets.instagram && nets.instagram.stories_via_buffer ? '<button class="link" id="igStoryOff">Desconectar canal de Stories</button>' : ''}
        </details></div>
      <div class="netrow"><b>Facebook</b>
        ${nets.facebook && nets.facebook.connected ? `<p>Página: ${esc(nets.facebook.name || 'conectada')}. Se publica automático.</p><div class="row wrap"><button class="btn small" id="fbCheck">Comprobar permisos</button><button class="link" id="metaOff">Desconectar página</button></div><div id="fbCheckOut"></div><details class="alts"><summary>Diagnosticar visibilidad de publicaciones</summary><p class="muted small">Solo lectura. Compara la app del token, la página y hasta dos fotos. No publica ni cambia contenido.</p><input id="fbDiagnosticIds" placeholder="IDs de fotos separados por coma" autocomplete="off"><button class="btn small" id="fbDiagnose">Generar diagnóstico</button><div id="fbDiagnoseOut"></div></details>
          <details class="alts"><summary>Pegar un token nuevo</summary><form id="metaTok" class="stack"><input name="token" placeholder="Token del Explorador de la API Graph" autocomplete="off"><button class="btn small">Conectar con este token</button></form></details>` : `<p>Sin conectar. Conecta la página de Facebook de ${esc(B.name)} (tienes que ser administrador). Tu perfil personal no se toca.</p>
          ${nets.meta_login ? `<button class="btn small" id="metaConn">Conectar página de Facebook</button>
          <details class="alts"><summary>Solo si el botón da error: pegar un token (normalmente no hace falta)</summary><form id="metaTok" class="stack"><input name="token" placeholder="Token del Explorador de la API Graph" autocomplete="off"><button class="btn small">Conectar con este token</button></form></details>` : '<p class="muted small">Faltan META_APP_ID y META_APP_SECRET en Railway.</p>'}`}
        ${(nets.pages || []).length > 1 ? `<label>Página<select id="pagePick">${nets.pages.map(p => `<option value="${esc(p.id)}" ${p.name === nets.facebook.name ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select></label>` : ''}
</div>
      <div class="netrow"><b>TikTok</b>
        <p>${nets.tiktok && nets.tiktok.connected ? 'Conectado a Buffer' + (nets.tiktok.name ? ': ' + esc(nets.tiktok.name) : '') + '. Publicación automática.' : 'La conexión directa de TikTok fue rechazada por ser de uso interno. Conecta la cuenta mediante Buffer.'}</p>
        <p class="muted small">1. Conecta TikTok en <a href="https://publish.buffer.com/settings/channels" target="_blank" rel="noopener">Buffer → Channels</a>. 2. Crea una clave personal en <a href="https://publish.buffer.com/settings/api" target="_blank" rel="noopener">Buffer → API</a>. 3. Pégala aquí. El plan Gratis admite hasta 10 publicaciones en cola por canal.</p>
        <form id="bufferTikTok" class="stack"><input name="token" type="password" placeholder="Clave API personal de Buffer" autocomplete="off" required><input name="channel_id" placeholder="ID de canal (solo si tienes varios TikTok)" autocomplete="off"><button class="btn small">${nets.tiktok && nets.tiktok.connected ? 'Actualizar conexión' : 'Conectar TikTok con Buffer'}</button></form>
        ${nets.tiktok && nets.tiktok.connected ? '<button class="link" id="ttOff">Desconectar</button>' : ''}</div>
      ${nets.public_url_ok === false ? '<p class="error small">Falta PUBLIC_BASE_URL (https://…) en Railway: las redes no podrían descargar la imagen.</p>' : ''}</section>
    <section class="panel"><h2>Web de ${esc(B.name)}</h2><p>${B.web && B.web.enabled ? `«Publicar» envía la noticia a la web${B.web.host ? ' (' + esc(B.web.host) + ')' : ''}.` : `La web de ${esc(B.name)} no está configurada: «Publicar» solo la publica en redes.`}</p>
      ${isMain ? '' : `<p class="muted small">Para conectarla, en Railway → Variables añade <code>${B.env_prefix}WEBHOOK_URL</code> y <code>${B.env_prefix}WEBHOOK_SECRET</code> (web hecha con Lovable u otra), o <code>${B.env_prefix}WORDPRESS_URL</code>, <code>${B.env_prefix}WORDPRESS_USERNAME</code> y <code>${B.env_prefix}WORDPRESS_APP_PASSWORD</code> (WordPress).</p>`}</section>
    <section class="panel"><h2>Fuentes de ${esc(B.name)}</h2>
      <div class="sources">${srcs.map(s => {
        const officialContract = ['procurement', 'edictos'].includes(s.kind) || /PLACSP/i.test(s.name);
        return `<div class="srcrow"><label class="switch"><input type="checkbox" ${s.active ? 'checked' : ''} onchange="toggleSource(${s.id})"> ${esc(s.name)}</label>${s.last_error
          ? `<button class="link error small" onclick="checkSource(${s.id},this)">Error · comprobar</button>`
          : officialContract ? `<button class="link small" onclick="checkSource(${s.id},this)">Comprobar</button>`
          : `<span class="muted small">${s.items_added ?? 0} nuevas</span>`}${officialContract ? `<span class="muted small">${s.items_seen ?? 0} leídos · ${s.items_added ?? 0} nuevas</span>` : ''}</div>
        ${s.total_30 ? `<p class="srcperf small ${s.poor ? 'poor' : ''}">30 días: <b>${s.useful_30}</b> útiles · ${s.discarded_30} «No sirve»${s.poor ? ` · Casi todo lo descartas. <button class="link small" onclick="toggleSource(${s.id}).then(render)">Apagar esta fuente</button>` : ''}</p>` : ''}
        ${s.last_error ? `<p class="srcerr small"><span class="error">${esc(s.last_error.slice(0, 220))}</span><br><span class="muted">${esc(s.url.slice(0, 90))}</span></p>` : ''}`;
      }).join('') || '<p class="muted small">Ninguna todavía.</p>'}</div>
</section>
    <section class="panel"><h2>Alertas al móvil</h2><p class="muted small">Avisos de noticias urgentes, fallos al publicar, novedades de los temas que sigues y la agenda. En iPhone, primero añade el panel a la pantalla de inicio (Compartir → «Añadir a pantalla de inicio») y ábrelo desde ahí.</p>
      <div id="pushBox"><p class="muted small">Cargando…</p></div></section>
    <section class="panel"><h2>Sitios que no te interesan</h2><p class="muted small">Se aprende por contexto: al descartar una noticia que NO es de La Línea, se guardan los sitios de los que habla (p. ej. Castelldefels, Lima). Solo frenan noticias de esos sitios: lo que sea de La Línea entra siempre, trate del tema que trate. Lo que descartas de La Línea no vuelve a salir desde otro medio, salvo que haya un cambio importante.</p>
      <div class="sources" id="learnList"></div>
      <form id="addLearn" class="row wrap"><input name="label" placeholder="Sitio (p. ej. Castelldefels)" required><button class="btn small">Añadir</button></form></section>
    ${SB === 'cofrade' ? `<section class="panel"><h2>Conexión privada de lectura de Facebook</h2>
      <p class="muted small">Abre el navegador privado e inicia sesión tú directamente en Facebook. No introduzcas contraseñas en el chat. Esta conexión permite probar la búsqueda automática sin administrar las páginas ni utilizar Apify; su cobertura aún debe comprobarse.</p>
      <div class="row wrap"><button class="btn small" id="fbBrowserStart">Abrir Facebook</button><button class="btn small" id="fbBrowserConfirm">Ya he iniciado sesión</button><button class="btn small" id="fbBrowserRestart">Recuperar navegador sin borrar sesión</button><button class="link small danger" id="fbBrowserOff">Desconectar y borrar sesión</button></div>
      <p class="small muted" id="fbBrowserStatus">Sin comprobar.</p>
      <div id="fbBrowserFrame" hidden><p class="small muted">Pulsa sobre el campo de Facebook en la imagen y escribe. Puedes usar Tab, Intro y pegar texto. Si Facebook solicita una comprobación, complétala tú. La sesión se guarda en el volumen privado del servidor.</p><form id="fbBrowserSend" class="row wrap"><input id="fbBrowserText" type="password" autocomplete="new-password" autocapitalize="off" spellcheck="false" maxlength="512" placeholder="Texto para el campo seleccionado en Facebook" aria-label="Texto privado para enviar al campo seleccionado en Facebook"><button class="btn small">Escribir en Facebook</button></form><canvas id="fbBrowserCanvas" tabindex="0" width="1100" height="800" style="width:100%;height:auto;border:1px solid var(--line);border-radius:8px" aria-label="Navegador privado de Facebook"></canvas></div>
    </section>` : ''}
    <section class="panel"><h2>Fuentes de redes sociales</h2><p class="muted small">Facebook e Instagram: el panel SOLO lee las cuentas de esta lista y no descubre otras. Cómo se lee cada una: <b>API</b> (página que administras o cuenta profesional de Instagram), <b>buscador</b> (lo que Google tenga indexado: parcial) o <b>no se puede leer</b>.</p>
      <div class="sources" id="fbList"></div>
      ${SB === 'cofrade' ? `<div class="stack" style="margin:16px 0"><h3>Buscar páginas de hermandades en Facebook</h3><p class="muted small">Busca por el nombre y abre la página para comprobar que es la oficial. Añadir un resultado no lo verifica. Comprueba que es la página oficial de la hermandad de La Línea, márcala como oficial en Editar y configura el proveedor de lectura.</p><form id="fbBrotherhoodSearch" class="row wrap"><input name="q" placeholder="Nombre de la hermandad" required maxlength="120"><button class="btn small">Buscar páginas</button></form><div id="fbPageResults"></div></div>` : ''}
      <form id="addFb" class="soc-form"><select name="network"><option value="facebook">Facebook</option><option value="instagram">Instagram</option></select><input name="account" placeholder="URL, usuario o identificador" required><input name="name" placeholder="Nombre (p. ej. AVV La Atunara)" required><button class="btn primary small">Añadir</button></form></section>
    <button class="btn" onclick="logout()">Salir</button>`;
  const socUrl = (net, acc) => { acc = acc.trim(); if (/^https?:\/\//i.test(acc)) return acc; acc = acc.replace(/^@/, ''); return net === 'instagram' ? `https://www.instagram.com/${acc}/` : /^\d+$/.test(acc) ? `https://www.facebook.com/profile.php?id=${acc}` : `https://www.facebook.com/${acc}`; };
  const MODE = { browser: ['Navegador privado', 'warn'], public: ['Lectura gratuita (parcial)', 'warn'], apify: ['Apify', 'pub'], meta: ['Meta', 'pub'], api: ['API', 'pub'], buscador: ['Buscador (parcial)', 'warn'], no: ['No se puede leer', 'bad'] };
  const drawSoc = () => api('/api/social').then(d => { $('#fbList').innerHTML = d.watched.filter(x => (x.brand || 'infolinense') === SB).map(s => { const m = MODE[s.access_mode] || ['Sin revisar', '']; const net = s.network || (/instagram/.test(s.url) ? 'instagram' : 'facebook');
      return `<div class="soc-row"><label class="switch"><input type="checkbox" ${s.active ? 'checked' : ''} onchange="toggleSource(${s.id})"></label><span class="net-badge ${net}">${net === 'instagram' ? 'Instagram' : 'Facebook'}</span>
        <div class="grow"><b>${esc(s.name)}</b><a class="small" href="${safeUrl(s.url)}" target="_blank" rel="noopener">${esc(s.url.replace(/^https?:\/\/(www\.)?/, ''))}</a>
        <span class="small muted">Lectura: <span class="mode ${m[1]}">${m[0]}</span> · Última revisión: ${s.last_checked_at ? esc(whenText(utcToMadrid(s.last_checked_at))) : 'nunca'}</span>${s.last_error ? `<span class="error small">${esc(s.last_error.slice(0, 200))}</span>` : ''}</div>
        <button class="link small" data-socedit="${s.id}">Editar</button><button class="link small danger" data-socdel="${s.id}">Eliminar</button></div>` }).join('') || '<p class="muted small">Ninguna todavía. Sin cuentas aquí, no entra nada de Facebook ni de Instagram.</p>';
    $('#fbList').querySelectorAll('[data-socdel]').forEach(b => b.onclick = async () => { try { await api('/api/sources/' + b.dataset.socdel, { method: 'DELETE' }); toast('Fuente eliminada'); drawSoc() } catch (e) { toast(e.message) } });
    $('#fbList').querySelectorAll('[data-socedit]').forEach(b => b.onclick = () => { const s = d.watched.find(x => x.id === +b.dataset.socedit); const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
      sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Editar fuente"><h2>Editar fuente</h2><label>Nombre<input id="seName" value="${esc(s.name)}"></label><label>Dirección<input id="seUrl" value="${esc(s.url)}"></label>${s.brand === 'cofrade' ? `<label><input type="checkbox" id="seOfficial" ${s.official ? 'checked' : ''}> He comprobado que es la página oficial de esta hermandad de La Línea</label>` : ''}<div class="row"><button class="btn" id="seNo">Cancelar</button><button class="btn primary" id="seOk">Guardar</button></div></div>`;
      document.body.appendChild(sheet); sheet.onclick = e => { if (e.target === sheet) sheet.remove() }; sheet.querySelector('#seNo').onclick = () => sheet.remove();
      sheet.querySelector('#seOk').onclick = async () => { try { await api('/api/sources/' + s.id, { method: 'PUT', body: JSON.stringify({ name: sheet.querySelector('#seName').value, url: sheet.querySelector('#seUrl').value, kind: 'social', priority: s.priority || 60, official: sheet.querySelector('#seOfficial') ? sheet.querySelector('#seOfficial').checked : !!s.official, local_scope: !!s.local_scope, brand: s.brand || 'infolinense' }) }); sheet.remove(); toast('Guardado'); drawSoc() } catch (e) { toast(e.message) } } });
  }).catch(() => { });
  drawSoc();
  if (SB === 'cofrade') armFacebookBrowser(v);
  const showLearn = d => { $('#learnList').innerHTML = d.items.map(t => `<div class="srcrow"><span title="${esc(t.example || '')}">${esc(t.label)}</span><button class="link small" data-unlearn="${esc(t.term)}">Quitar</button></div>`).join('') || '<p class="muted small">Nada todavía.</p>' };
  api('/api/learned').then(showLearn).catch(() => {});
  drawPush();
  $('#learnList').onclick = async e => { const t = e.target.dataset.unlearn; if (!t) return; try { showLearn(await api('/api/learned/' + encodeURIComponent(t), { method: 'DELETE' })) } catch (er) { toast(er.message) } };
  $('#addLearn').onsubmit = async e => { e.preventDefault(); try { showLearn(await api('/api/learned', { method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(e.target))) })); e.target.reset(); toast('Ya no saldrán noticias con eso') } catch (er) { toast(er.message) } };
  $('#addFb').onsubmit = async e => { e.preventDefault(); const d = Object.fromEntries(new FormData(e.target)); try { await api('/api/sources', { method: 'POST', body: JSON.stringify({ name: d.name, url: socUrl(d.network, d.account), kind: 'social', priority: 60, local_scope: true, brand: SB }) }); toast('Fuente añadida'); e.target.reset(); drawSoc() } catch (er) { toast(er.message) } };
  const pageSearch = $('#fbBrotherhoodSearch');
  if (pageSearch) pageSearch.onsubmit = async e => {
    e.preventDefault(); const q = new FormData(e.target).get('q').toString().trim(), out = $('#fbPageResults'), button = pageSearch.querySelector('button');
    button.disabled = true; button.textContent = 'Buscando…'; out.innerHTML = '';
    try {
      const data = await api('/api/social/facebook/pages/search?q=' + encodeURIComponent(q));
      const pages = data.items || [];
      out.innerHTML = pages.length ? `<div class="sources">${pages.map((p, i) => `<div class="soc-row"><div class="grow"><b>${esc(p.name)}</b><span class="small muted">${esc(p.snippet || '')}</span></div><a class="btn small" href="${safeUrl(p.url)}" target="_blank" rel="noopener">Ver página</a><button class="btn small" data-fb-page="${i}" ${p.already_watched ? 'disabled' : ''}>${p.already_watched ? 'Ya añadida' : 'Añadir al Cofrade'}</button></div>`).join('')}</div>` : `<p class="muted small">No he encontrado páginas indexadas con ese nombre. Prueba con el nombre exacto o <a href="https://www.facebook.com/search/pages/?q=${encodeURIComponent(q + ' La Línea')}" target="_blank" rel="noopener">buscar directamente en Facebook</a>; también puedes pegar el enlace oficial abajo.</p>`;
      out.querySelectorAll('[data-fb-page]').forEach(b => b.onclick = async () => {
        const p = pages[+b.dataset.fbPage]; b.disabled = true; b.textContent = 'Añadiendo…';
        try { await api('/api/sources', { method: 'POST', body: JSON.stringify({ name: p.name, url: p.url, kind: 'social', priority: 70, local_scope: true, brand: 'cofrade' }) }); b.textContent = 'Ya añadida'; toast('Página añadida a las fuentes del Cofrade'); drawSoc() }
        catch (err) { toast(err.message); b.disabled = false; b.textContent = 'Añadir al Cofrade' }
      });
    } catch (err) { out.innerHTML = `<p class="error small">${esc(err.message)}</p>` }
    finally { button.disabled = false; button.textContent = 'Buscar páginas' }
  };
  $('#aiCheck').onclick = async e => {
    e.target.disabled = true; e.target.textContent = 'Comprobando…';
    try { const r = await api('/api/ai/check'); $('#aiOut').innerHTML = r.providers.filter(p => p.configured).map(p => `<p class="${p.ok ? 'ok' : 'error'}"><b>${esc(p.provider_name)}</b> ${p.active ? '(en uso)' : ''}: ${p.ok === null ? esc(p.message) : p.ok ? 'funciona' : esc(p.message) + (p.http_status ? ` <small>(HTTP ${p.http_status} ${esc(p.code || '')})</small>` : '')}</p>`).join('') || '<p class="error">Sin claves configuradas.</p>' }
    catch (er) { $('#aiOut').innerHTML = `<p class="error">${esc(er.message)}</p>` } finally { e.target.disabled = false; e.target.textContent = 'Comprobar ahora' }
  };
  $('#photoCheck').onclick = async e => {
    e.target.disabled = true; e.target.textContent = 'Comprobando…';
    try { const r = await api('/api/photos/check'); $('#photoOut').innerHTML = r.providers.map(p => `<p class="${p.count ? 'ok' : p.count === null ? 'muted' : 'error'}"><b>${esc(p.name)}</b>: ${p.count === null ? 'sin configurar' : p.count + ' fotos'}</p>`).join('') }
    catch (er) { $('#photoOut').innerHTML = `<p class="error">${esc(er.message)}</p>` } finally { e.target.disabled = false; e.target.textContent = 'Comprobar fotos' }
  };
  const conn = async net => { try { location.href = (await api(`/api/networks/${net}/connect` + q)).url } catch (e) { toast(e.message) } };
  const off = async net => { if (!confirm('¿Desconectar?')) return; try { await api(`/api/networks/${net}/disconnect` + q, { method: 'POST' }); render() } catch (e) { toast(e.message) } };
  v.querySelectorAll('[data-sb]').forEach(b => b.onclick = () => { settingsBrand = b.dataset.sb; render() });
  api('/api/prefs').then(pr => { $('#pAyto').checked = pr.auto_ayto; $('#pCanva').checked = pr.auto_canva }).catch(() => { });
  const savePrefs = () => api('/api/prefs', { method: 'PUT', body: JSON.stringify({ auto_ayto: $('#pAyto').checked, auto_canva: $('#pCanva').checked }) }).then(() => toast('Guardado')).catch(e => toast(e.message));
  $('#pAyto').onchange = savePrefs; $('#pCanva').onchange = savePrefs;
  $('#brandForm').onsubmit = async e => {
    e.preventDefault(); const d = Object.fromEntries(new FormData(e.target));
    const body = { templates: { main: d.main, '1': d.t1, '2': d.t2, '4': d.t4 }, hashtags: d.hashtags };
    if (!isMain) { body.sections = d.sections; body.page = Number(d.page || 1); body.page_mode = d.by_section ? 'section' : 'fixed'; body.carousel_page = Number(d.carousel_page || 0); body.headline_lines = Number(d.headline_lines || 0); body.line_chars = Number(d.line_chars || 30) }
    try { await api('/api/brands/' + SB, { method: 'PUT', body: JSON.stringify(body) }); await loadBrands(); toast('Guardado'); render() } catch (er) { toast(er.message) }
  };
  if ($('#metaConn')) $('#metaConn').onclick = () => conn('meta');
  if ($('#fbDiagnose')) $('#fbDiagnose').onclick = async () => {
    const button = $('#fbDiagnose'); button.disabled = true;
    $('#fbDiagnoseOut').textContent = 'Consultando Meta sin modificar contenido…';
    try {
      const ids = $('#fbDiagnosticIds').value.trim();
      const data = await api('/api/networks/facebook/diagnose' + q + '&photo_ids=' + encodeURIComponent(ids));
      const report = JSON.stringify(data, null, 2);
      $('#fbDiagnoseOut').innerHTML = '<p class="muted small">Copia este informe para comparar los medios. No contiene tokens.</p><button class="btn small" id="fbCopyDiagnostic">Copiar informe</button><pre style="white-space:pre-wrap;overflow-wrap:anywhere">' + esc(report) + '</pre>';
      $('#fbCopyDiagnostic').onclick = async () => { try { await navigator.clipboard.writeText(report); toast('Informe copiado') } catch { toast('Selecciona y copia el informe mostrado') } };
    } catch (e) { $('#fbDiagnoseOut').textContent = e.message }
    finally { button.disabled = false }
  };
  if ($('#fbCheck')) $('#fbCheck').onclick = async () => { $('#fbCheckOut').innerHTML = '<p class="muted small">Comprobando…</p>'; try { const r = await api('/api/networks/facebook/check' + q); $('#fbCheckOut').innerHTML = `<p class="${r.ok ? '' : 'error'} small">${r.ok ? '✓ ' : ''}${esc(r.message || '')}</p>${r.scopes && r.scopes.length ? `<p class="muted small">Permisos: ${esc(r.scopes.join(', '))}</p>` : ''}` } catch (e) { $('#fbCheckOut').innerHTML = `<p class="error small">${esc(e.message)}</p>` } };
  if ($('#metaTok')) $('#metaTok').onsubmit = async e => { e.preventDefault(); const b = e.target.querySelector('button'); b.disabled = true; b.textContent = 'Conectando…'; try { const r = await api('/api/networks/meta/token' + q, { method: 'POST', body: JSON.stringify({ token: e.target.token.value }) }); toast('Conectado: ' + r.name + (r.instagram ? ' · @' + r.instagram : '')); render() } catch (er) { toast(er.message); b.disabled = false; b.textContent = 'Conectar con este token' } };
  if ($('#bufferTikTok')) $('#bufferTikTok').onsubmit = async e => { e.preventDefault(); const f = e.target, b = f.querySelector('button'); b.disabled = true; b.textContent = 'Comprobando…'; try { const r = await api('/api/networks/tiktok/buffer' + q, { method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(f))) }); toast('TikTok conectado mediante Buffer: ' + r.name); render() } catch (er) { toast(er.message); b.disabled = false; b.textContent = 'Conectar TikTok con Buffer' } };
  if ($('#bufferInstagram')) $('#bufferInstagram').onsubmit = async e => { e.preventDefault(); const f = e.target, b = f.querySelector('button'); b.disabled = true; b.textContent = 'Comprobando…'; try { const r = await api('/api/networks/instagram/buffer' + q, { method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(f))) }); toast('Instagram conectado a Buffer para Stories: ' + r.name); render() } catch (er) { toast(er.message); b.disabled = false; b.textContent = 'Conectar Instagram para Stories' } };
  if ($('#igConn')) $('#igConn').onclick = () => conn('instagram');
  if ($('#igOff')) $('#igOff').onclick = () => off('instagram');
  if ($('#igStoryOff')) $('#igStoryOff').onclick = async () => { try { await api('/api/networks/instagram/buffer' + q, { method: 'DELETE' }); toast('Canal de Stories desconectado'); render() } catch (e) { toast(e.message) } };
  if ($('#metaOff')) $('#metaOff').onclick = () => off('meta');
  if ($('#ttOff')) $('#ttOff').onclick = () => off('tiktok');
  if ($('#pagePick')) $('#pagePick').onchange = async e => { try { const r = await api('/api/networks/meta/page' + q, { method: 'POST', body: JSON.stringify({ page_id: e.target.value }) }); toast('Página: ' + r.name); render() } catch (er) { toast(er.message) } };
  const cc = $('#canvaConn'); if (cc) cc.onclick = async () => { try { location.href = (await api('/api/canva/connect')).url } catch (e) { toast(e.message) } };
}
window.checkSource = async (id, b) => { b.disabled = true; b.textContent = 'Comprobando…'; try { const r = await api(`/api/sources/${id}/check`, { method: 'POST' }); if (!r.ok) toast('Sigue fallando: ' + r.error); else { const labels = { archived: 'archivadas', rejected: 'descartadas', merged: 'unidas', new: 'en el radar', researched: 'en redacción', draft: 'en revisión', review_ready: 'listas para revisar', published: 'publicadas' }; const known = Object.entries(r.existing_statuses || {}).map(([k,v]) => `${v} ${labels[k] || k}`).join(' · '); const recoverable = r.recoverable_archived ? ` · ${r.recoverable_archived} se recuperarán al buscar` : ''; const reasonLabels = { descartado_explicito: 'descartes explícitos', fuera_de_ventana: 'fuera de fecha', otro_municipio: 'otro municipio', fuente_no_municipal: 'fuente no municipal', registro_incompleto: 'registro incompleto' }; const blocked = Object.entries(r.recovery_reasons || {}).filter(([k]) => k !== 'recuperable' && k !== 'sin_archivo_coincidente').map(([k,v]) => `${v} ${reasonLabels[k] || k}`).join(' · '); toast(`Leídas ${r.items_seen} · ya registradas: ${known || 'ninguna'}${recoverable}${blocked ? ` · bloqueadas: ${blocked}` : ''}`) } render() } catch (e) { toast(e.message); b.disabled = false } };
window.toggleSource = async id => { try { await api(`/api/sources/${id}/toggle`, { method: 'POST' }) } catch (e) { toast(e.message) } };
window.go = go; window.download = download; window.logout = logout; window.render = render;

if (token) start(); else logout();

document.addEventListener('click', e => { const g = e.target.closest('[data-go]'); if (g && !window.getSelection().toString()) location.hash = g.dataset.go });


/* ---------- Temas que sigues ---------- */
window.followSheet = async cid => {
  let terms = [];
  try { terms = (await api('/api/topics/suggest/' + cid)).terms } catch (e) { }
  const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
  sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Seguir tema"><h2>Seguir tema</h2>
    <p class="muted small">Te avisamos cuando salga algo nuevo con estas palabras (al menos dos de ellas).</p>
    <label>Nombre del tema<input id="tpLabel" value="${esc(terms.slice(0, 2).join(' '))}"></label>
    <label>Palabras clave, separadas por comas<input id="tpTerms" value="${esc(terms.join(', '))}"></label>
    <div class="row"><button class="btn" id="tpNo">Cancelar</button><button class="btn primary" id="tpOk">Seguir</button></div></div>`;
  document.body.appendChild(sheet);
  sheet.onclick = e => { if (e.target === sheet) sheet.remove() };
  sheet.querySelector('#tpNo').onclick = () => sheet.remove();
  sheet.querySelector('#tpOk').onclick = async () => {
    try { await api('/api/topics', { method: 'POST', body: JSON.stringify({ label: sheet.querySelector('#tpLabel').value, terms: sheet.querySelector('#tpTerms').value }) }); sheet.remove(); toast('Tema guardado: te avisaremos de novedades'); if (view === 'sort') render() }
    catch (e) { toast(e.message) }
  };
};
async function topicsView(v) {
  const draw = d => {
    v.innerHTML = `<section class="panel"><h2>Seguir un tema nuevo</h2><p class="muted small">Ej.: «obras calle Real» con palabras «obras, calle Real». También desde cualquier tarjeta de Ordenar con «Seguir tema».</p>
      <form id="tpForm" class="stack"><input name="label" placeholder="Nombre del tema" required><input name="terms" placeholder="Palabras clave, separadas por comas" required><button class="btn primary">Seguir</button></form></section>
      ${d.items.map(t => `<section class="panel topic"><div class="row"><h2 class="grow">${esc(t.label)}</h2>${t.new ? `<span class="count">${t.new}</span>` : ''}<button class="link small" data-untopic="${t.id}">Dejar de seguir</button></div>
        <p class="muted small">Palabras: ${t.terms.map(esc).join(', ')}</p>
        ${t.items.length ? `<ol class="tl">${t.items.map(i => `<li><span class="muted small">${esc(String(i.created_at || '').slice(0, 10))}</span> ${i.article_id ? `<a href="#editor/${i.article_id}">${esc(i.title)}</a>` : `<a href="${safeUrl(i.url)}" target="_blank" rel="noopener">${esc(i.title)}</a>`}${i.publish_url ? ' <span class="s-state pub">Publicada</span>' : ''}</li>`).join('')}</ol>` : '<p class="muted small">Aún nada nuevo.</p>'}</section>`).join('') || '<p class="empty">No sigues ningún tema todavía.</p>'}`;
    v.querySelector('#tpForm').onsubmit = async e => { e.preventDefault(); try { draw(await api('/api/topics', { method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(e.target))) })); toast('Tema guardado') } catch (er) { toast(er.message) } };
    v.querySelectorAll('[data-untopic]').forEach(b => b.onclick = async () => { try { draw(await api('/api/topics/' + b.dataset.untopic, { method: 'DELETE' })) } catch (er) { toast(er.message) } });
  };
  draw(await api('/api/topics'));
}

/* ---------- Agenda de la ciudad ---------- */
async function agendaView(v) {
  const draw = d => {
    const byDay = {}; d.items.forEach(e => (byDay[e.day] = byDay[e.day] || []).push(e));
    v.innerHTML = `<section class="panel"><h2>Añadir a la agenda</h2>
      <form id="agForm" class="ag-form"><input name="title" placeholder="Qué es (p. ej. Pleno ordinario)" required><input name="day" type="date" min="${madridDate()}" required><input name="time" type="time"><input name="place" placeholder="Dónde"><button class="btn primary">Añadir</button></form>
      <p class="muted small">También se rellena sola con las noticias que anuncian plenos, partidos, conciertos, plazos… con fecha. Te avisamos al móvil dos días antes.</p></section>
      ${Object.keys(byDay).map(day => `<section class="ag-day"><h2>${esc(dayTitle(day)[0])} <span class="muted small">${esc(dayTitle(day)[1])}</span></h2>
        ${byDay[day].map(e => `<article class="ag-item"><time>${esc(e.time || '—')}</time><div class="grow"><b>${esc(e.title)}</b><span class="muted small">${[e.kind, e.place, e.manual ? 'añadido a mano' : 'sacado de una noticia'].filter(Boolean).map(esc).join(' · ')}</span>
          ${e.url && /^https?:/.test(e.url) ? `<a class="link small" href="${safeUrl(e.url)}" target="_blank" rel="noopener">Ver la fuente</a>` : ''}</div><button class="btn small danger icon" data-unev="${e.id}" aria-label="Quitar">×</button></article>`).join('')}</section>`).join('') || '<p class="empty">Nada en los próximos dos meses.</p>'}`;
    v.querySelector('#agForm').onsubmit = async e => { e.preventDefault(); try { draw(await api('/api/agenda', { method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(e.target))) })); toast('Añadido a la agenda') } catch (er) { toast(er.message) } };
    v.querySelectorAll('[data-unev]').forEach(b => b.onclick = async () => { try { draw(await api('/api/agenda/' + b.dataset.unev, { method: 'DELETE' })) } catch (er) { toast(er.message) } });
  };
  draw(await api('/api/agenda?days=60'));
}

/* ---------- Estadísticas ---------- */
let statsDays = 30;
async function statsView(v) {
  const d = await api('/api/stats?days=' + statsDays);
  const best = d.best || { overall: {}, by_section: {}, samples: 0 };
  const top = Object.entries(best.overall).sort((a, b) => b[1] - a[1]);
  const fmt = x => x >= 1.15 ? `<b class="up">${Math.round((x - 1) * 100)}% más</b>` : x <= .85 ? `<b class="down">${Math.round((1 - x) * 100)}% menos</b>` : 'normal';
  v.innerHTML = `<div class="pub-top"><div class="seg">${[7, 30, 90].map(n => `<label><input type="radio" name="sd" value="${n}" ${statsDays === n ? 'checked' : ''}><span>${n} días</span></label>`).join('')}</div>
      <button class="btn small" id="stRefresh">Actualizar cifras</button><span class="muted small">${d.refreshed_at ? 'Actualizado ' + esc(whenText(utcToMadrid(d.refreshed_at))) : 'Aún sin cifras'}</span></div>
    <section class="panel"><h2>Mejores horas</h2>
      ${best.samples < 4 ? `<p class="muted">Hacen falta más publicaciones con cifras para saber qué hora funciona mejor (llevamos ${best.samples}). Mientras tanto, «Rellenar huecos» usa el orden normal.</p>`
        : `<div class="best">${top.map(([s, x]) => `<div class="best-slot"><time>${s}</time><span>${fmt(x)}</span></div>`).join('')}</div>
           <p class="muted small">Comparado con lo normal de tus publicaciones. Por sección:</p>
           <div class="best-sec">${Object.entries(best.by_section).map(([sec, slots]) => { const b = Object.entries(slots).sort((a, c) => c[1] - a[1])[0]; return `<span>${secBadge(sec, 'infolinense')} mejor a las <b>${b[0]}</b></span>` }).join('')}</div>`}</section>
    <section class="panel"><h2>Noticias</h2>${d.items.length ? `<div class="st-table"><div class="st-row st-h"><span>Noticia</span><span>Me gusta</span><span>Coment.</span><span>Compart.</span><span>Alcance</span></div>
      ${d.items.map(r => `<div class="st-row"><span><a href="#editor/${r.id}">${esc(r.headline)}</a><small class="muted">${esc(r.day)} · ${esc(r.slot)} · ${esc(r.networks || '')}</small></span><span>${r.likes || 0}</span><span>${r.comments || 0}</span><span>${r.shares || 0}</span><span>${r.reach || '—'}</span></div>`).join('')}</div>`
      : '<p class="muted">Todavía no hay cifras. Se leen solas cada 3 horas de lo publicado en Instagram y Facebook.</p>'}
      <p class="muted small">Visitas de la web: no se leen todavía (la web no da ese dato al panel).</p></section>`;
  v.querySelectorAll('[name=sd]').forEach(i => i.onchange = () => { statsDays = +i.value; render() });
  v.querySelector('#stRefresh').onclick = async e => { e.target.disabled = true; e.target.textContent = 'Leyendo…'; try { const r = await api('/api/stats/refresh', { method: 'POST' }); toast(r.updated + ' publicaciones actualizadas'); render() } catch (er) { toast(er.message); e.target.disabled = false } };
}


/* ---------- Alertas al móvil (Web Push) ---------- */
const b64ToBytes = b => { const s = atob((b + '='.repeat((4 - b.length % 4) % 4)).replace(/-/g, '+').replace(/_/g, '/')); return Uint8Array.from(s, c => c.charCodeAt(0)) };
async function pushReg() { if (!('serviceWorker' in navigator) || !('PushManager' in window)) return null; return navigator.serviceWorker.register('/sw.js', { scope: '/' }) }
async function drawPush() {
  const box = $('#pushBox'); if (!box) return;
  let info; try { info = await api('/api/push') } catch (e) { box.innerHTML = `<p class="error small">${esc(e.message)}</p>`; return }
  const supported = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  let sub = null; try { const reg = supported && await navigator.serviceWorker.getRegistration('/'); sub = reg && await reg.pushManager.getSubscription() } catch (e) { }
  box.innerHTML = `${!supported ? '<p class="error small">Este navegador no admite avisos. En iPhone, abre el panel desde el icono de la pantalla de inicio.</p>' : ''}
    <div class="row wrap">${sub ? '<span class="s-state pub">Activadas en este dispositivo</span><button class="btn small" id="pushOff">Desactivar aquí</button>' : `<button class="btn primary small" id="pushOn" ${supported ? '' : 'disabled'}>Activar en este dispositivo</button>`}
      <button class="btn small" id="pushTest">Enviar prueba</button><span class="muted small">${info.devices.length} ${info.devices.length === 1 ? 'dispositivo' : 'dispositivos'}${info.telegram ? ' · y Telegram' : ''}</span></div>
    <div class="stack">${Object.entries(info.kinds).map(([k, n]) => `<label class="switch"><input type="checkbox" data-pk="${k}" ${info.prefs[k] ? 'checked' : ''}> ${esc(n)}</label>`).join('')}</div>`;
  const on = $('#pushOn'), off = $('#pushOff');
  if (on) on.onclick = async () => {
    try {
      if (await Notification.requestPermission() !== 'granted') return toast('Hay que permitir las notificaciones');
      const reg = await pushReg(); await navigator.serviceWorker.ready;
      const s = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(info.key) });
      const label = /iPhone|iPad/.test(navigator.userAgent) ? 'iPhone' : /Android/.test(navigator.userAgent) ? 'Android' : 'Ordenador';
      await api('/api/push/subscribe', { method: 'POST', body: JSON.stringify({ subscription: s.toJSON(), label }) });
      toast('Avisos activados'); drawPush();
    } catch (e) { toast('No se pudo activar: ' + e.message) }
  };
  if (off) off.onclick = async () => { try { await api('/api/push/unsubscribe', { method: 'POST', body: JSON.stringify({ endpoint: sub.endpoint }) }); await sub.unsubscribe(); toast('Avisos desactivados aquí'); drawPush() } catch (e) { toast(e.message) } };
  $('#pushTest').onclick = async () => { try { const r = await api('/api/push/test', { method: 'POST' }); toast('Prueba enviada a ' + r.sent) } catch (e) { toast(e.message) } };
  box.querySelectorAll('[data-pk]').forEach(i => i.onchange = async () => { const d = {}; box.querySelectorAll('[data-pk]').forEach(x => d[x.dataset.pk] = x.checked); try { await api('/api/push/prefs', { method: 'POST', body: JSON.stringify(d) }); toast('Guardado') } catch (e) { toast(e.message) } });
}


/* ---------- Vídeo de la noticia ---------- */
window.saveNetTexts = async () => {
  const d = {}; document.querySelectorAll('[data-nt]').forEach(t => { if (t.value.trim()) d[t.dataset.nt] = t.value.trim() });
  try { await api(`/api/articles/${editorId}`, { method: 'PUT', body: JSON.stringify({ network_texts: JSON.stringify(d) }) }); toast('Textos por red guardados') } catch (e) { toast(e.message) }
};
const fmtDur = s => { s = Math.round(s || 0); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0') };
async function drawVideo(a) {
  const box = $('#videoBox'); if (!box) return;
  let d; try { d = await api(`/api/articles/${editorId}/video`) } catch (e) { box.innerHTML = `<p class="error small">${esc(e.message)}</p>`; return }
  const v = d.video;
  if (!v) {
    box.innerHTML = `<p class="muted small">Sube un MP4 o MOV (máximo 300 MB). Se comprueba el formato, la duración, las medidas y la orientación, y se publica en Facebook (vídeo o Reel), Instagram (Reel) y TikTok si la conexión lo permite.</p>
      <label class="drop vdrop"><input type="file" id="vidFile" accept="video/mp4,video/quicktime,.mp4,.mov,.m4v" hidden><span>Elegir vídeo</span></label><div id="vidProg"></div>`;
    $('#vidFile').onchange = e => uploadVideo(e.target.files[0], a);
    return;
  }
  const thumbUrl = await blobUrl(v.thumb).catch(() => '');
  box.innerHTML = `<div class="vid-grid"><video controls preload="metadata" playsinline src="${v.stream}" poster="${thumbUrl}"></video>
    <div class="vid-info"><p><b>${esc(v.filename || 'Vídeo')}</b></p><p class="small">${fmtDur(v.duration)} · ${v.width}×${v.height} · ${esc(v.orientation)} · ${Math.round(v.size / 1048576)} MB · ${esc(v.codec)}</p>
      ${(d.warnings || []).map(w => `<p class="warn-line small">${esc(w)}</p>`).join('')}
      <label class="small">Portada: segundo <input type="range" id="covSec" min="0" max="${Math.max(0, Math.floor(v.duration) - 1)}" step="0.5" value="${v.cover_second || 1}"><b id="covVal">${v.cover_second || 1}s</b></label>
      ${thumbUrl ? `<img class="vid-thumb" src="${thumbUrl}" alt="Portada">` : ''}
      <div class="row wrap"><button class="btn small" id="covSave">Usar esta portada</button><label class="btn small">Cambiar vídeo<input type="file" id="vidFile" accept="video/mp4,video/quicktime,.mp4,.mov,.m4v" hidden></label><a class="btn small" href="${v.stream}" download>Descargar</a><button class="btn small danger" id="vidDel">Quitar vídeo</button></div><div id="vidProg"></div></div></div>`;
  const vid = box.querySelector('video'), r = $('#covSec');
  r.oninput = () => { $('#covVal').textContent = r.value + 's'; try { vid.currentTime = +r.value } catch (e) { } };
  $('#covSave').onclick = async () => { try { await api(`/api/articles/${editorId}/video/cover`, { method: 'POST', body: JSON.stringify({ second: +r.value }) }); toast('Portada guardada'); drawVideo(a) } catch (e) { toast(e.message) } };
  $('#vidDel').onclick = async () => { try { await api(`/api/articles/${editorId}/video`, { method: 'DELETE' }); toast('Vídeo quitado'); drawVideo(a) } catch (e) { toast(e.message) } };
  $('#vidFile').onchange = e => uploadVideo(e.target.files[0], a);
}
function uploadVideo(file, a) {
  if (!file) return;
  if (file.size > 300 * 1048576) return toast('El vídeo pesa más de 300 MB');
  const prog = $('#vidProg'); prog.innerHTML = '<div class="bar"><span style="width:0%"></span></div><p class="muted small">Subiendo…</p>';
  const fd = new FormData(); fd.append('file', file);
  const x = new XMLHttpRequest(); x.open('POST', `/api/articles/${editorId}/video`); x.setRequestHeader('Authorization', 'Bearer ' + token);
  x.upload.onprogress = e => { if (e.lengthComputable) { const p = Math.round(e.loaded / e.total * 100); prog.querySelector('span').style.width = p + '%'; prog.querySelector('p').textContent = p < 100 ? `Subiendo… ${p}%` : 'Comprobando el vídeo…' } };
  x.onload = () => { let d = {}; try { d = JSON.parse(x.responseText) } catch (e) { } if (x.status >= 300) { prog.innerHTML = `<p class="error small">${esc(d.detail || 'No se pudo subir')}</p>`; return } toast('Vídeo subido'); drawVideo(a) };
  x.onerror = () => { prog.innerHTML = '<p class="error small">Se cortó la subida. Inténtalo de nuevo.</p>' };
  x.send(fd);
}


/* ---------- Efemérides Linenses ---------- */
let efMode = 'today', efQuery = { q: '', category: '', status: '', period: '', month: 0, day: 0 }, efCal = { year: 0, month: 0 };
const EF_PERIODS = [['', 'Cualquier época'], ['1700-1869', 'Antes de 1870'], ['1870-1913', '1870-1913'], ['1914-1939', '1914-1939'], ['1940-1975', '1940-1975'], ['1976-1999', '1976-1999'], ['2000-2099', 'Desde 2000']];
async function efemView(v) {
  const today = new Date(madridDate() + 'T12:00:00Z');
  if (!efCal.year) efCal = { year: today.getUTCFullYear(), month: today.getUTCMonth() + 1 };
  const qs = efMode === 'search' ? '&' + new URLSearchParams(efQuery).toString() : '';
  const [d, st, cal] = await Promise.all([efMode === 'calendar' ? Promise.resolve({ items: [] }) : api('/api/efemerides?mode=' + efMode + qs), api('/api/efemerides/stats'),
    efMode === 'calendar' ? api(`/api/efemerides/calendar?year=${efCal.year}&month=${efCal.month}`) : Promise.resolve({})]);
  const meta = d.categories ? d : await api('/api/efemerides?mode=today');
  const STAT = meta.statuses || {}, EDIT = meta.editorial || {};
  const tabs = [['today', 'Hoy'], ['tomorrow', 'Mañana'], ['week', '7 días'], ['month', 'Próximo mes'], ['calendar', 'Calendario'], ['search', 'Buscar']];
  const card = e => `<article class="ef-card ${e.round ? "rnd" : ""}" data-eid="${e.id}">
      ${e.image_url ? `<figure><img src="${safeUrl(e.image_url)}" alt="" loading="lazy" referrerpolicy="no-referrer"><figcaption>${esc(e.image_source || '')}${e.image_license ? ' · ' + esc(e.image_license) : ''}</figcaption></figure>` : ''}
      <div class="ef-body"><div class="meta"><span class="ef-date">${e.day ? e.day + '/' + e.month + '/' : e.month ? e.month + '/' : ''}${e.year}</span>${e.years > 0 ? `<span class="${e.round ? 'flag' : 'muted small'}">${e.years} años${e.round ? ' · aniversario redondo' : ''}</span>` : ''}<span class="ef-cat">${esc(e.category || '')}</span><span class="ef-st ${e.status}">${esc(STAT[e.status] || e.status)}</span>${e.editorial !== 'nueva' ? `<span class="muted small">${esc(EDIT[e.editorial] || '')}</span>` : ''}</div>
        <h3>${esc(e.title)}</h3>${e.description && e.description !== e.title ? `<p class="small">${esc(e.description.slice(0, 400))}</p>` : ''}
        <details class="ef-src"><summary class="small">Fuentes (${(e.sources || []).length}) · solo para verificar, no van en el texto</summary>${(e.sources || []).map(s => `<p class="small"><a href="${safeUrl(s.url)}" target="_blank" rel="noopener">${esc(s.name || s.url)}</a>${s.quote ? ` — «${esc(s.quote.slice(0, 220))}»` : ''}</p>`).join('')}
          <p class="small"><a href="https://lalineaenblancoynegro.blogspot.com/search?q=${encodeURIComponent(e.title.replace(/^(Nace|Fallece|Se inaugura|Se funda)\s+/i, '').split(' ').slice(0, 5).join(' '))}" target="_blank" rel="noopener">Buscar en la hemeroteca «La Línea en Blanco y Negro»</a></p></details>
        <div class="ef-actions"><button class="btn small primary" data-efa="noticia">Crear noticia</button>${e.day ? '<button class="btn small" data-efa="historica">Preparar para su aniversario</button>' : ''}<button class="btn small" data-efa="carrusel">Carrusel</button>${e.day ? '<button class="btn small" data-efa="calendario">Al calendario</button>' : ''}<button class="btn small" data-efa="guardar">Guardar</button><button class="btn small" data-efa="publicada">Publicada</button>
          <select class="ef-status" aria-label="Verificación">${Object.entries(STAT).map(([k, n]) => `<option value="${k}" ${e.status === k ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></div></div></article>`;
  const calHtml = () => {
    const first = new Date(Date.UTC(efCal.year, efCal.month - 1, 1)), days = new Date(Date.UTC(efCal.year, efCal.month, 0)).getUTCDate(), pad = (first.getUTCDay() + 6) % 7;
    const title = first.toLocaleDateString('es-ES', { month: 'long', year: 'numeric', timeZone: 'UTC' });
    return `<div class="sum-head"><button class="btn small round" data-efm="-1" aria-label="Mes anterior">‹</button><h2>${esc(title)}</h2><button class="btn small round" data-efm="1" aria-label="Mes siguiente">›</button></div>
      <div class="month">${['L', 'M', 'X', 'J', 'V', 'S', 'D'].map(x => `<b class="mo-wd">${x}</b>`).join('')}${'<span></span>'.repeat(pad)}${Array.from({ length: days }, (_, i) => { const c = cal[String(i + 1)]; return `<button class="mo-day ${c && c.round ? 'today' : ''}" data-efday="${i + 1}"><span>${i + 1}</span>${c ? `<b class="mo-n">${c.n}</b>` : ''}</button>` }).join('')}</div>
      <p class="muted small">El número es cuántas efemérides hay ese día; en azul, los que tienen aniversario redondo este año. Pulsa un día para verlas.</p>`;
  };
  const searchHtml = () => `<form id="efSearch" class="ef-search"><input name="q" placeholder="Palabras (p. ej. Balona, Velada, mercado)" value="${esc(efQuery.q)}">
      <select name="category"><option value="">Todas las categorías</option>${(meta.categories || []).map(c => `<option ${efQuery.category === c ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select>
      <select name="period">${EF_PERIODS.map(([k, n]) => `<option value="${k}" ${efQuery.period === k ? 'selected' : ''}>${n}</option>`).join('')}</select>
      <select name="status"><option value="">Sin descartadas</option>${Object.entries(STAT).map(([k, n]) => `<option value="${k}" ${efQuery.status === k ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>
      <input name="date" type="date" aria-label="Fecha (día y mes)"><button class="btn primary">Buscar</button></form>`;
  v.innerHTML = `<div class="ef-top"><div class="seg">${tabs.map(([k, n]) => `<label><input type="radio" name="efm" value="${k}" ${efMode === k ? 'checked' : ''}><span>${n}</span></label>`).join('')}</div>
      <div class="ef-stats small"><b>${st.total}</b> en el archivo · ${st.by_status.verificada || 0} verificadas · ${st.by_status.pendiente || 0} pendientes · IA este mes ${st.ai_month}/${st.ai_month_max}
      <button class="btn small" id="efRun">Investigar ahora</button><button class="btn small" id="efAdd">Añadir a mano</button></div></div>
    ${efMode === 'calendar' ? calHtml() : efMode === 'search' ? searchHtml() : ''}
    ${efMode !== 'calendar' ? (d.items.length ? `<div class="ef-list">${d.items.map(card).join('')}</div>` : `<p class="empty">${efMode === 'search' ? 'Nada con esa búsqueda.' : 'No hay efemérides documentadas para estas fechas todavía. El archivo crece solo cada día.'}</p>`) : ''}`;
  v.querySelectorAll('[name=efm]').forEach(i => i.onchange = () => { efMode = i.value; render() });
  v.querySelectorAll('[data-efm]').forEach(b => b.onclick = () => { efCal.month += +b.dataset.efm; if (efCal.month < 1) { efCal.month = 12; efCal.year-- } if (efCal.month > 12) { efCal.month = 1; efCal.year++ } render() });
  v.querySelectorAll('[data-efday]').forEach(b => b.onclick = () => { efMode = 'search'; efQuery = { q: '', category: '', status: '', period: '', month: efCal.month, day: +b.dataset.efday }; render() });
  const f = v.querySelector('#efSearch'); if (f) f.onsubmit = e => { e.preventDefault(); const x = Object.fromEntries(new FormData(f)); const dt = x.date; delete x.date; efQuery = { ...x, month: dt ? +dt.slice(5, 7) : 0, day: dt ? +dt.slice(8, 10) : 0 }; render() };
  v.querySelectorAll('.ef-card').forEach(c => {
    const id = c.dataset.eid;
    c.querySelectorAll('[data-efa]').forEach(b => b.onclick = async () => { b.disabled = true; try { const r = await api(`/api/efemerides/${id}/action`, { method: 'POST', body: JSON.stringify({ action: b.dataset.efa }) }); toast(r.message); render(); counts() } catch (e) { toast(e.message); b.disabled = false } });
    c.querySelector('.ef-status').onchange = async e => { try { await api(`/api/efemerides/${id}`, { method: 'PUT', body: JSON.stringify({ status: e.target.value }) }); toast('Estado guardado') } catch (er) { toast(er.message) } };
  });
  $('#efRun').onclick = async e => { e.target.disabled = true; try { await api('/api/efemerides/research', { method: 'POST' }); toast('Investigando en segundo plano: Wikidata, Wikipedia y un lote con IA') } catch (er) { toast(er.message) } };
  $('#efAdd').onclick = () => {
    const sheet = document.createElement('div'); sheet.className = 'sheet-bg';
    sheet.innerHTML = `<div class="sheet" role="dialog" aria-label="Añadir efeméride"><h2>Añadir efeméride</h2>
      <label>Qué pasó<input id="eaT"></label><div class="row"><label>Año<input id="eaY" type="number" min="1500" max="${today.getUTCFullYear()}"></label><label>Mes<input id="eaM" type="number" min="0" max="12" value="0"></label><label>Día<input id="eaD" type="number" min="0" max="31" value="0"></label></div>
      <label>Categoría<select id="eaC">${(meta.categories || []).map(c => `<option>${esc(c)}</option>`).join('')}</select></label><label>Descripción<textarea id="eaX" rows="3"></textarea></label>
      <label>Fuente (enlace)<input id="eaU" type="url" placeholder="https://…"></label><p class="muted small">Sin fuente queda «pendiente de contrastar». Mes y día 0 si no se conocen.</p>
      <div class="row"><button class="btn" id="eaNo">Cancelar</button><button class="btn primary" id="eaOk">Guardar</button></div></div>`;
    document.body.appendChild(sheet); sheet.onclick = e => { if (e.target === sheet) sheet.remove() }; sheet.querySelector('#eaNo').onclick = () => sheet.remove();
    sheet.querySelector('#eaOk').onclick = async () => { try { const r = await api('/api/efemerides', { method: 'POST', body: JSON.stringify({ title: $('#eaT').value, year: +$('#eaY').value, month: +$('#eaM').value, day: +$('#eaD').value, category: $('#eaC').value, description: $('#eaX').value, source_url: $('#eaU').value, source_name: 'Añadida a mano' }) }); sheet.remove(); toast(r.new ? 'Guardada' : 'Ya estaba: se ha unido a la existente'); render() } catch (e) { toast(e.message) } };
  };
}


// The editor controls the real Facebook page; credentials never enter chat or source files.
function armFacebookBrowser(v) {
  const status = v.querySelector('#fbBrowserStatus'), frame = v.querySelector('#fbBrowserFrame'), canvas = v.querySelector('#fbBrowserCanvas');
  let polling = false, sequence = Promise.resolve(), generation = 0;
  const command = (action, body = {}) => api('/api/facebook/browser/' + action, { method: 'POST', body: JSON.stringify(body) });
  const input = body => { const current = generation; sequence = sequence.then(() => current === generation && canvas.isConnected && !frame.hidden ? command('input', body) : undefined).catch(e => { if (current === generation) status.textContent = e.message }); return sequence };
  const refresh = async () => {
    if (!polling || !canvas.isConnected) { polling = false; return }
    let temporary;
    try {
      const state = await api('/api/facebook/browser/status');
      if (state.busy) { status.textContent = state.action === 'read' ? 'Leyendo publicaciones de las hermandades…' : 'El navegador está atendiendo otra operación…'; return }
      if (!state.open) { polling = false; frame.hidden = true; return }
      const response = await request('/api/facebook/browser/screenshot');
      const blocked = response.headers.get('X-Facebook-Blocked-Hosts');
      if (blocked) status.textContent = 'Facebook necesita recursos que el navegador ha bloqueado: ' + blocked + '. Comunica estos dominios, sin enviar contraseñas ni cookies.';
      temporary = URL.createObjectURL(await response.blob());
      const img = new Image(); img.src = temporary; await img.decode();
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
    } catch (e) { if (polling && canvas.isConnected) status.textContent = e.message; if (e.status !== 409) polling = false }
    finally { if (temporary) URL.revokeObjectURL(temporary); if (polling && canvas.isConnected) setTimeout(refresh, 1200) }
  };
  v.querySelector('#fbBrowserStart').onclick = async event => {
    event.target.disabled = true; const current = ++generation;
    status.textContent = 'Abriendo el navegador privado…';
    try { await command('start'); if (current !== generation || !canvas.isConnected) return; frame.hidden = false; status.textContent = 'Inicia sesión en Facebook dentro de la imagen.'; if (!polling) { polling = true; refresh() } }
    catch (e) { status.textContent = e.message }
    finally { event.target.disabled = false }
  };
  v.querySelector('#fbBrowserRestart').onclick = async event => {
    polling = false; generation++; sequence = Promise.resolve(); event.target.disabled = true;
    try { await command('restart'); frame.hidden = true; status.textContent = 'Navegador recuperado. La sesión guardada se conserva. Puedes volver a Buscar.' }
    catch (e) { status.textContent = e.message }
    finally { event.target.disabled = false }
  };
  v.querySelector('#fbBrowserConfirm').onclick = async () => {
    try { await sequence; await command('confirm'); status.textContent = 'Sesión preparada. Cierra esta vista y prueba Buscar en Cofrade; se comprobará el historial real.'; polling = false; frame.hidden = true }
    catch (e) { status.textContent = e.message }
  };
  v.querySelector('#fbBrowserOff').onclick = async () => {
    polling = false;
    try { await sequence; await command('disconnect'); frame.hidden = true; status.textContent = 'Sesión de Facebook eliminada del servidor.' }
    catch (e) { status.textContent = e.message }
  };
  v.querySelector('#fbBrowserSend').onsubmit = event => {
    event.preventDefault(); const field = v.querySelector('#fbBrowserText'); const text = field.value; field.value = '';
    if (text) input({ kind: 'text', text });
  };
  canvas.onclick = event => {
    canvas.focus(); const rect = canvas.getBoundingClientRect();
    input({ kind: 'click', x: (event.clientX-rect.left)*canvas.width/rect.width, y: (event.clientY-rect.top)*canvas.height/rect.height });
  };
  canvas.onkeydown = event => {
    if (event.ctrlKey || event.metaKey) return;
    if (event.key.length === 1) { event.preventDefault(); input({ kind: 'text', text: event.key }) }
    else if (['Enter','Tab','Backspace','Delete','Escape','ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Home','End','PageUp','PageDown'].includes(event.key)) {
      event.preventDefault(); input({ kind: 'key', key: event.shiftKey && event.key === 'Tab' ? 'Shift+Tab' : event.key });
    }
  };
  canvas.onpaste = event => { event.preventDefault(); const text = event.clipboardData.getData('text'); if (text.length <= 512) input({ kind: 'text', text }) };
  canvas.addEventListener('wheel', event => { event.preventDefault(); input({ kind: 'scroll', delta: event.deltaY }) }, { passive: false });
  api('/api/facebook/browser/status').then(data => { if (status.isConnected) status.textContent = data.enabled ? 'Hay una sesión privada preparada. La cobertura se comprueba al buscar.' : 'Sin sesión privada conectada.' }).catch(e => { status.textContent = e.message });
}

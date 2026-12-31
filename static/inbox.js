/* Redacción IA — bandeja móvil: APROBAR · ELIMINAR · REHACER, producciones especiales y calendario. */
const IB = { items: [], reasons: {}, parts: {}, focus: null, busy: false, last: null, timer: null, covers: {} };

function ibBrand() { return BRAND === 'all' ? '' : BRAND }
function ibSheet(html) {
  const bg = document.createElement('div'); bg.className = 'sheet-bg';
  bg.innerHTML = `<div class="sheet" role="dialog">${html}</div>`;
  bg.onclick = e => { if (e.target === bg) bg.remove() };
  document.body.appendChild(bg); return bg;
}
const URG = { urgente: ['Última hora', 'ib-red'], hoy: ['Hoy', 'ib-amber'], normal: ['', ''] };
const VER = { verificada: 'Verificada', una_fuente: 'Una fuente', pendiente: 'Faltan datos', sin_fuente: 'Sin fuente' };

async function inboxView(v, focusId) {
  const d = await api('/api/inbox?brand=' + encodeURIComponent(ibBrand()));
  IB.items = d.items; IB.reasons = d.reasons; IB.parts = d.parts; IB.manual = d.manual_mode;
  if (focusId) { const i = IB.items.findIndex(x => x.id === focusId); if (i > 0) IB.items.unshift(IB.items.splice(i, 1)[0]) }
  v.innerHTML = `<div class="ib">
    <div class="ib-head"><span class="ib-count"><b>${IB.items.length}</b> ${IB.items.length === 1 ? 'pendiente' : 'pendientes'}</span>
      <span class="ib-links"><a href="#specials">Especiales${d.specials ? ' · ' + d.specials : ''}</a><a href="#calendar">Calendario</a></span></div>
    <div id="pushBox" class="ib-push" hidden></div>
    <div id="ibStage" class="ib-stage"></div>
    <div class="ib-bar" id="ibBar">
      <button class="ib-btn del" data-a="discard" aria-label="Eliminar">ELIMINAR</button>
      <button class="ib-btn redo" data-a="redo" aria-label="Rehacer">REHACER</button>
      <button class="ib-btn ok" data-a="approve" aria-label="Aprobar">APROBAR</button>
    </div>
    <div class="ib-undo" id="ibUndo" hidden></div>
  </div>`;
  document.body.classList.add('ib-mode');
  $('#ibBar').querySelectorAll('[data-a]').forEach(b => b.onclick = () => ibAct(b.dataset.a));
  ibPushHint();
  ibDraw();
  clearInterval(IB.timer);
  IB.timer = setInterval(ibRefresh, 60000);
}

async function ibPushHint() {
  try {
    if (!('Notification' in window) || Notification.permission === 'granted') return;
    const box = $('#pushBox'); if (!box) return;
    box.hidden = false; await drawPush();
  } catch (e) { }
}

async function ibRefresh() {
  if (view !== 'inbox' || IB.busy || document.querySelector('.sheet-bg')) { if (view !== 'inbox') clearInterval(IB.timer); return }
  try {
    const d = await api('/api/inbox?brand=' + encodeURIComponent(ibBrand()));
    const have = new Set(IB.items.map(x => x.id));
    const fresh = d.items.filter(x => !have.has(x.id));
    const alive = new Set(d.items.map(x => x.id));
    const cur = IB.items[0] && IB.items[0].id;
    IB.items = IB.items.filter(x => alive.has(x.id) || x.id === cur).map(x => d.items.find(y => y.id === x.id) || x);
    if (fresh.length) {
      fresh.forEach(f => f.urgency === 'urgente' ? IB.items.splice(IB.items.length ? 1 : 0, 0, f) : IB.items.push(f));
      toast(fresh.length === 1 ? 'Nueva noticia en la bandeja' : fresh.length + ' noticias nuevas');
    }
    ibCount(); if (!IB.items.length || fresh.length) ibDraw(true);
  } catch (e) { }
}
function ibCount() { const c = document.querySelector('.ib-count'); if (c) c.innerHTML = `<b>${IB.items.length}</b> ${IB.items.length === 1 ? 'pendiente' : 'pendientes'}`; counts() }

async function ibCover(it) {
  if (IB.covers[it.id]) return IB.covers[it.id];
  try {
    const url = it.has_cover && it.cover_url ? it.cover_url : it.has_photo ? `/api/articles/${it.id}/photo/file` : null;
    if (!url) return null;
    const u = URL.createObjectURL(await (await request(url)).blob());
    IB.covers[it.id] = u; return u;
  } catch (e) { return null }
}

async function ibDraw(keepScroll) {
  const st = $('#ibStage'); if (!st) return;
  const it = IB.items[0];
  $('#ibBar').hidden = !it;
  if (!it) { st.innerHTML = '<div class="ib-empty"><b>Bandeja al día</b><p>No hay noticias pendientes de decisión. Te aviso cuando llegue algo.</p>' + (IB.manual ? '<p class="ib-note">Modo lanzador activo: la IA no redacta sola; aquí aparecen las noticias que ya están redactadas.</p>' : '') + '</div>'; return }
  const [ul, uc] = URG[it.urgency] || ['', ''];
  const nextUp = IB.items.slice(1, 3).map(x => `<li>${esc(x.headline)}</li>`).join('');
  st.innerHTML = `<article class="ib-card" id="ibCard" style="--sec:${esc(it.color)};--sect:${esc(it.text_color)}">
      <div class="ib-cover">${it.has_cover || it.has_photo ? '<div class="ib-skel"></div>' : '<div class="ib-nocover">Sin imagen</div>'}
        ${!it.has_cover ? `<span class="ib-flag">${it.canva_error ? 'Portada con error' : 'Portada pendiente'}</span>` : ''}</div>
      <div class="ib-meta">
        <span class="ib-sec">${esc(it.section)}</span>
        ${ul ? `<span class="ib-tag ${uc}">${ul}</span>` : ''}
        <span class="ib-tag ib-lv-${esc(it.level)}" title="${esc(it.level_reason)}">${esc(it.level_label)}</span>
        <span class="ib-tag ib-ver-${esc(it.verification)}" title="${esc(it.verification_note)}">${VER[it.verification] || ''}</span>
        <span class="ib-ago">${esc(it.detected_ago)}</span>
      </div>
      <h2 class="ib-h">${esc(it.headline)}</h2>
      ${it.subtitle ? `<p class="ib-sub">${esc(it.subtitle)}</p>` : ''}
      <p class="ib-sum">${esc(it.summary)}</p>
      ${it.level !== 'portada' && it.level_reason ? `<p class="ib-why">${esc(it.level_label)}: ${esc(it.level_reason)}. La portada informativa sale primero; la propuesta está en Especiales.</p>` : ''}
      <p class="ib-src">${esc(it.verification_note)}${it.source_name ? ' · ' + esc(it.source_name) : ''}</p>
      <div class="ib-more" id="ibMore"></div>
      <p class="ib-hint">Toca para ver el artículo y las fuentes · Desliza: derecha aprueba, izquierda elimina · Mantén pulsado para más opciones</p>
    </article>
    ${nextUp ? `<ol class="ib-next" start="2">${nextUp}</ol>` : ''}`;
  if (!keepScroll) window.scrollTo(0, 0);
  ibGestures($('#ibCard'), it);
  const u = await ibCover(it);
  const cv = document.querySelector('#ibCard .ib-cover');
  if (u && cv && IB.items[0] && IB.items[0].id === it.id) cv.querySelector('.ib-skel, img')?.replaceWith(Object.assign(document.createElement('img'), { src: u, alt: 'Portada: ' + it.headline }));
  if (IB.items[1]) ibCover(IB.items[1]);  // la siguiente ya precargada: aparece sin esperas
}

function ibGestures(el, it) {
  let x0 = null, y0 = 0, dx = 0, moved = false, press = null, long = false;
  el.addEventListener('pointerdown', e => {
    if (e.target.closest('a,button,textarea,input')) return;
    x0 = e.clientX; y0 = e.clientY; dx = 0; moved = false; long = false;
    try { el.setPointerCapture(e.pointerId) } catch (err) { }
    press = setTimeout(() => { press = null; if (!moved) { long = true; ibOptions(it) } }, 600);
  });
  el.addEventListener('pointermove', e => {
    if (x0 === null) return;
    dx = e.clientX - x0; const dy = e.clientY - y0;
    if (Math.abs(dx) > 8 || Math.abs(dy) > 8) { moved = true; clearTimeout(press) }
    if (Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > 12) {
      el.style.transform = `translateX(${dx}px) rotate(${dx / 30}deg)`;
      el.classList.toggle('to-ok', dx > 60); el.classList.toggle('to-del', dx < -60);
    }
  });
  const end = () => {
    if (x0 === null) return; clearTimeout(press);
    const wasMoved = moved, d = dx; x0 = null;
    if (d > 110) return ibAct('approve');
    if (d < -110) return ibAct('discard');
    el.style.transform = ''; el.classList.remove('to-ok', 'to-del');
    if (!wasMoved && !long) ibToggleMore(it);
  };
  el.addEventListener('pointerup', end); el.addEventListener('pointercancel', () => { x0 = null; el.style.transform = ''; clearTimeout(press) });
  el.addEventListener('contextmenu', e => { e.preventDefault(); ibOptions(it) });
}

async function ibToggleMore(it) {
  const box = $('#ibMore'); if (!box) return;
  if (box.innerHTML) { box.innerHTML = ''; return }
  box.innerHTML = '<p class="muted small">Cargando…</p>';
  try {
    const d = await api('/api/inbox/' + it.id);
    const srcs = (d.sources || []).concat(d.other_sources || []).filter(s => s && s.url);
    box.innerHTML = `<div class="ib-body">${esc(d.body).split(/\n\s*\n/).map(p => `<p>${p}</p>`).join('')}</div>
      ${d.missing && d.missing.length ? `<p class="ib-miss">Pendiente de confirmar: ${d.missing.map(esc).join('; ')}</p>` : ''}
      <h3 class="ib-h3">Fuentes</h3>
      <ul class="ib-srcs">${srcs.map(s => `<li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name || s.outlet || s.source_name || s.title || s.url)}</a></li>`).join('') || '<li>Sin enlaces guardados</li>'}</ul>
      ${d.versions && d.versions.length ? `<h3 class="ib-h3">Versiones anteriores</h3><ul class="ib-vers">${d.versions.map(v => `<li><span>${esc(v.part)} · ${esc(v.headline).slice(0, 70)}</span> <button class="btn small" data-v="${v.id}">Recuperar</button></li>`).join('')}</ul>` : ''}`;
    box.querySelectorAll('[data-v]').forEach(b => b.onclick = async () => {
      try { const c = await api(`/api/inbox/${it.id}/versions/${b.dataset.v}/restore`, { method: 'POST' }); Object.assign(IB.items[0], c); delete IB.covers[it.id]; toast('Versión recuperada'); ibDraw(true) } catch (e) { toast(e.message) }
    });
  } catch (e) { box.innerHTML = `<p class="error small">${esc(e.message)}</p>` }
}

function ibOptions(it) {
  const s = ibSheet(`<h3>Más opciones</h3>
    <button class="btn" data-o="edit">Abrir en el editor</button>
    <button class="btn" data-o="more">Ver artículo y fuentes</button>
    <button class="btn" data-o="skip">Dejar para luego (pasar a la siguiente)</button>
    ${it.source_url && /^https?:/.test(it.source_url) ? `<a class="btn" href="${esc(it.source_url)}" target="_blank" rel="noopener">Abrir la fuente original</a>` : ''}
    <button class="btn" data-o="close">Cerrar</button>`);
  s.querySelectorAll('[data-o]').forEach(b => b.onclick = () => {
    s.remove();
    if (b.dataset.o === 'edit') go('editor/' + it.id);
    if (b.dataset.o === 'more') ibToggleMore(it);
    if (b.dataset.o === 'skip') { IB.items.push(IB.items.shift()); ibDraw() }
  });
}

async function ibAct(a) {
  const it = IB.items[0]; if (!it || IB.busy) return;
  if (a === 'redo') return ibRedo(it);
  if (a === 'discard') return ibDiscard(it);
  // APROBAR: la tarjeta sale ya y aparece la siguiente; la programación se hace en segundo plano
  IB.busy = true; IB.items.shift(); ibSwipeOut('ok'); ibCount(); ibDraw();
  try {
    const r = await api(`/api/inbox/${it.id}/approve`, { method: 'POST' });
    const t = new Date(r.scheduled_at);
    const when = isNaN(t) ? r.scheduled_at : t.toLocaleString('es-ES', { weekday: 'short', hour: '2-digit', minute: '2-digit' });
    ibUndo(it, `Aprobada · sale ${esc(when)} · ${esc(r.reason || '')}${r.moved && r.moved.length ? ' · ' + r.moved.length + ' movida(s)' : ''}`);
  } catch (e) {
    IB.items.unshift(it); ibDraw(); ibCount();
    if (/portada/i.test(e.message)) {
      const s = ibSheet(`<h3>Falta la portada</h3><p>${esc(e.message)}</p><button class="btn primary" data-x="cover">Crear portada ahora</button><button class="btn" data-x="edit">Abrir en el editor</button><button class="btn" data-x="no">Cerrar</button>`);
      s.querySelectorAll('[data-x]').forEach(b => b.onclick = () => { s.remove(); if (b.dataset.x === 'cover') ibRunRedo(it, 'cover', ''); if (b.dataset.x === 'edit') go('editor/' + it.id) });
    } else toast(e.message);
  } finally { IB.busy = false }
}
function ibSwipeOut(kind) { const c = $('#ibCard'); if (c) c.classList.add(kind === 'ok' ? 'out-ok' : 'out-del') }

function ibDiscard(it) {
  const s = ibSheet(`<h3>¿Por qué la eliminas?</h3><p class="muted small">Queda guardada: el radar no te la vuelve a proponer si no hay novedades.</p>
    <div class="ib-reasons">${Object.entries(IB.reasons).map(([k, n]) => `<button class="btn" data-r="${k}">${esc(n)}</button>`).join('')}</div>
    <button class="btn" data-r="">Cancelar</button>`);
  s.querySelectorAll('[data-r]').forEach(b => b.onclick = async () => {
    s.remove(); const reason = b.dataset.r;
    const c = $('#ibCard'); if (c) { c.style.transform = ''; c.classList.remove('to-ok', 'to-del') }
    if (!reason) return;
    IB.busy = true; IB.items.shift(); ibSwipeOut('del'); ibCount(); ibDraw();
    try {
      const r = await api(`/api/inbox/${it.id}/discard`, { method: 'POST', body: JSON.stringify({ reason }) });
      ibUndo(it, 'Eliminada' + (r.learned && r.learned.length ? ' · aprendido: ' + r.learned.map(esc).join(', ') : ''));
    } catch (e) { IB.items.unshift(it); ibDraw(); ibCount(); toast(e.message) } finally { IB.busy = false }
  });
}

function ibUndo(it, msg) {
  const u = $('#ibUndo'); if (!u) return;
  u.innerHTML = `<span>${msg}</span><button class="btn small" id="ibUndoBtn">DESHACER</button>`;
  u.hidden = false; clearTimeout(IB.undoT);
  IB.undoT = setTimeout(() => { u.hidden = true }, 9000);
  $('#ibUndoBtn').onclick = async () => {
    u.hidden = true;
    try { await api(`/api/inbox/${it.id}/undo`, { method: 'POST' }); IB.items.unshift(it); ibCount(); ibDraw(); toast('Deshecho') } catch (e) { toast(e.message) }
  };
}

function ibRedo(it) {
  const s = ibSheet(`<h3>Rehacer</h3>
    <div class="ib-parts">${Object.entries(IB.parts).map(([k, n], i) => `<label class="chip"><input type="radio" name="ibp" value="${k}" ${i === 0 ? 'checked' : ''}> ${esc(n)}</label>`).join('')}</div>
    <textarea id="ibInst" rows="3" placeholder="Instrucciones opcionales (p. ej. «más corto», «destaca el plazo», «foto del puerto»)"></textarea>
    <button class="btn primary" id="ibGo">Rehacer</button><button class="btn" id="ibNo">Cancelar</button>`);
  $('#ibNo').onclick = () => s.remove();
  $('#ibGo').onclick = () => { const part = s.querySelector('[name=ibp]:checked').value, inst = $('#ibInst').value; s.remove(); ibRunRedo(it, part, inst) };
}
async function ibRunRedo(it, part, instructions) {
  const card = $('#ibCard'); if (card) card.classList.add('working');
  IB.busy = true; toast('Rehaciendo ' + (IB.parts[part] || '').toLowerCase() + '…');
  try {
    const r = await api(`/api/inbox/${it.id}/redo`, { method: 'POST', body: JSON.stringify({ part, instructions }) });
    const i = IB.items.findIndex(x => x.id === it.id);
    if (i >= 0 && r.card) IB.items[i] = r.card;
    delete IB.covers[it.id];
    toast(part === 'cover' ? 'Portada nueva lista' : (part === 'photo' ? 'Foto cambiada · la portada se rehace sola' : 'Hecho · versión anterior guardada'));
  } catch (e) { toast(e.message) } finally { IB.busy = false; ibDraw(true) }
  if (part !== 'cover') setTimeout(() => { delete IB.covers[it.id]; if (view === 'inbox') ibRefreshCard(it.id) }, 45000);
}
async function ibRefreshCard(id) { try { const c = await api('/api/inbox/' + id); const i = IB.items.findIndex(x => x.id === id); if (i >= 0) { IB.items[i] = Object.assign(IB.items[i], c); if (i === 0) ibDraw(true) } } catch (e) { } }

/* ---------- Producciones especiales ---------- */
async function specialsView(v) {
  const rows = await api('/api/specials');
  v.innerHTML = `<div class="ib-list">
    <p class="muted small">Carruseles y vídeos recomendados. Desk prepara el prompt completo; la producción la haces tú con Claude. Nada de esto se publica solo.</p>
    ${rows.map(r => `<article class="sp-card" data-id="${r.id}">
      <div class="ib-meta"><span class="ib-tag ib-lv-${esc(r.kind)}">${esc(r.kind_label)}</span><span class="ib-tag">${esc(r.status_label)}</span><span class="ib-tag">Prioridad ${r.priority}</span></div>
      <h3 class="ib-h">${esc(r.title)}</h3>
      <p>${esc(r.summary || '')}</p>
      <p class="ib-why"><b>Por qué:</b> ${esc(r.justification || '')}</p>
      <p class="muted small"><b>Cuándo:</b> ${esc(r.recommended_at || 'Tras la portada informativa')}</p>
      ${r.resources && r.resources.length ? `<details><summary>Recursos (${r.resources.length})</summary><ul>${r.resources.map(x => `<li>${esc(x)}</li>`).join('')}</ul></details>` : ''}
      ${r.sources && r.sources.length ? `<details><summary>Fuentes (${r.sources.length})</summary><ul>${r.sources.filter(s => s && s.url).map(s => `<li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name || s.url)}</a></li>`).join('')}</ul></details>` : ''}
      <details><summary>Prompt ${r.prompt_state === 'pending' ? '(preparándose…)' : r.prompt_state === 'fallback' ? '(plantilla sin IA)' : ''}</summary><pre class="sp-prompt">${esc(r.prompt || 'Se está preparando. Vuelve en unos minutos.')}</pre></details>
      <div class="sp-actions">
        <button class="btn primary" data-s="copy" ${r.prompt ? '' : 'disabled'}>Copiar prompt</button>
        <button class="btn" data-s="zip">Descargar recursos</button>
        ${r.status !== 'produccion' ? '<button class="btn" data-s="produccion">Marcar en producción</button>' : ''}
        <button class="btn" data-s="terminado">Marcar como terminado</button>
        <button class="btn" data-s="regen">Rehacer prompt</button>
        <button class="btn danger" data-s="descartado">Descartar</button>
      </div></article>`).join('') || '<div class="ib-empty"><b>Sin propuestas</b><p>Cuando una noticia merezca carrusel o vídeo aparecerá aquí con su prompt.</p></div>'}
  </div>`;
  v.querySelectorAll('.sp-card').forEach(card => {
    const r = rows.find(x => x.id === Number(card.dataset.id));
    card.querySelectorAll('[data-s]').forEach(b => b.onclick = async () => {
      const a = b.dataset.s;
      try {
        if (a === 'copy') { await navigator.clipboard.writeText(r.prompt); return toast('Prompt copiado') }
        if (a === 'zip') return download(`/api/specials/${r.id}/resources`, `produccion-${r.kind}-${r.id}.zip`);
        if (a === 'regen') { b.disabled = true; b.textContent = 'Preparando…'; await api(`/api/specials/${r.id}/prompt`, { method: 'POST' }); return render() }
        await api(`/api/specials/${r.id}/state`, { method: 'POST', body: JSON.stringify({ state: a }) });
        toast('Guardado'); render();
      } catch (e) { toast(e.message) }
    });
  });
}

/* ---------- Calendario (opcional) ---------- */
async function calendarView(v) {
  const rows = await api('/api/calendar?brand=' + encodeURIComponent(ibBrand()));
  const days = {};
  rows.forEach(r => { const k = String(r.scheduled_at).slice(0, 10); (days[k] = days[k] || []).push(r) });
  const fmtDay = k => new Date(k + 'T12:00').toLocaleDateString('es-ES', { weekday: 'long', day: 'numeric', month: 'long' });
  v.innerHTML = `<div class="ib-list"><p class="muted small">Lo aprobado y su hora de salida. Usarlo es opcional: al aprobar, Desk ya lo programa solo.</p>
    ${Object.entries(days).map(([k, list]) => `<h3 class="cal-day">${esc(fmtDay(k))}</h3>${list.map(r => `<div class="cal-row" data-id="${r.id}">
      <span class="cal-t">${esc(String(r.scheduled_at).slice(11, 16))}</span>
      <span class="cal-h"><b>${esc(r.headline)}</b><small>${esc(r.family)}${r.schedule_auto ? ' · automática' : ' · fijada por ti'}${r.schedule_error ? ' · ' + esc(r.schedule_error) : ''}</small></span>
      <span class="cal-a"><button class="btn small" data-c="move">Mover</button><button class="btn small" data-c="edit">Editar</button><button class="btn small" data-c="now">Publicar ya</button><button class="btn small danger" data-c="cancel">Cancelar</button></span>
    </div>`).join('')}`).join('') || '<div class="ib-empty"><b>Nada programado</b></div>'}</div>`;
  v.querySelectorAll('.cal-row').forEach(row => {
    const r = rows.find(x => x.id === Number(row.dataset.id));
    row.querySelectorAll('[data-c]').forEach(b => b.onclick = async () => {
      const c = b.dataset.c;
      try {
        if (c === 'edit') return go('editor/' + r.id);
        if (c === 'move') {
          const s = ibSheet(`<h3>Nueva hora</h3><input type="datetime-local" id="calAt" value="${esc(String(r.scheduled_at).slice(0, 16))}"><button class="btn primary" id="calOk">Guardar</button><button class="btn" id="calNo">Cancelar</button>`);
          $('#calNo').onclick = () => s.remove();
          $('#calOk').onclick = async () => { try { await api(`/api/articles/${r.id}/schedule`, { method: 'POST', body: JSON.stringify({ at: $('#calAt').value, networks: JSON.parse(r.scheduled_networks || 'null'), publish_web: !!r.scheduled_web }) }); s.remove(); toast('Hora cambiada'); render() } catch (e) { toast(e.message) } };
          return;
        }
        if (c === 'now') { if (!confirmInline(b)) return; await api(`/api/articles/${r.id}/publish`, { method: 'POST', body: JSON.stringify({ networks: JSON.parse(r.scheduled_networks || 'null'), publish_web: !!r.scheduled_web }) }); toast('Publicando'); return render() }
        if (c === 'cancel') { if (!confirmInline(b)) return; await api(`/api/calendar/${r.id}/cancel`, { method: 'POST' }); toast('Cancelada: vuelve a la bandeja'); return render() }
      } catch (e) { toast(e.message) }
    });
  });
}
// Doble toque para confirmar acciones que no se pueden deshacer (sin ventanas emergentes)
function confirmInline(b) {
  if (b.dataset.armed) return true;
  const t = b.textContent; b.dataset.armed = '1'; b.textContent = '¿Seguro? Toca otra vez';
  setTimeout(() => { delete b.dataset.armed; b.textContent = t }, 3500);
  return false;
}

"""Redacción IA: bandeja móvil de noticias terminadas, decisiones (aprobar, eliminar, rehacer, deshacer),
formato editorial (portada, carrusel o vídeo) y producciones especiales con prompts listos para Claude.

Reglas que no se rompen:
- Nada se publica sin que el editor pulse APROBAR. Los carruseles y vídeos nunca se publican solos.
- Rehacer solo reescribe con los datos que ya constan en la noticia y sus fuentes: no añade datos nuevos.
- Lo eliminado no se borra: queda guardado para que el radar no lo vuelva a proponer y para aprender.
"""
import json
import re
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import db, layout

TZ = ZoneInfo('Europe/Madrid')
INBOX_STATUSES = ('draft', 'review_ready')
UNDO_MINUTES = 15

# Motivos de descarte. Los dos primeros enseñan al radar qué lugares o temas no interesan.
DISCARD_REASONS = {
    'no_linea': 'No es de La Línea',
    'no_interesa': 'No interesa',
    'duplicada': 'Ya publicada o repetida',
    'sin_verificar': 'Datos sin verificar',
    'mal_enfoque': 'Enfoque o redacción flojos',
    'otro': 'Otro motivo',
}
LEARN_REASONS = ('no_linea', 'no_interesa')
REDO_PARTS = {
    'headline': 'Titular', 'subtitle': 'Subtítulo', 'body': 'Texto', 'angle': 'Enfoque',
    'complete': 'Todo el texto', 'photo': 'Foto', 'cover': 'Portada',
}
LEVELS = {'portada': 'Portada automática', 'carrusel': 'Carrusel', 'video': 'Vídeo especial'}
SPECIAL_STATES = {'propuesta': 'Propuesta', 'produccion': 'En producción', 'terminado': 'Terminado', 'descartado': 'Descartado'}

# Identidad visual de InfoLinense (plantillas de Canva «Plantillas Noticias»)
IDENTITY = {
    'sizes': {'feed': '1080 × 1350 px (4:5)', 'stories': '1080 × 1920 px (9:16)'},
    'headline_font': 'Poppins ExtraBold o Black, máximo 3 líneas',
    'subtitle_font': 'Inter Bold (tamaño 21 en Canva)',
    'margins': '25–30 px, todo alineado a la izquierda sobre el mismo eje',
    'base_colors': {'azul': '#1F5EFF', 'blanco': '#FFFFFF', 'negro': '#000000', 'lima': '#C7EF00'},
    'text_effect': 'fondo de texto continuo tipo Canva: un solo contorno que une las líneas, no rectángulos sueltos',
}

_SCHEMA_LOCK = threading.Lock()
_ready = [False]


def _ensure():
    from .config import DB_PATH
    key = str(DB_PATH)
    if _ready[0] == key:
        return
    with _SCHEMA_LOCK:
        if _ready[0] == key:
            return
        c = db.conn()
        try:
            c.execute('''CREATE TABLE IF NOT EXISTS editorial_decisions(
                id INTEGER PRIMARY KEY AUTOINCREMENT, article_id INTEGER NOT NULL, candidate_id INTEGER,
                action TEXT NOT NULL, reason TEXT, note TEXT, prev_status TEXT, prev_candidate_status TEXT,
                prev_scheduled_at TEXT, undone INTEGER NOT NULL DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_decisions_article ON editorial_decisions(article_id)')
            c.execute('''CREATE TABLE IF NOT EXISTS article_versions(
                id INTEGER PRIMARY KEY AUTOINCREMENT, article_id INTEGER NOT NULL, part TEXT, instructions TEXT,
                snapshot_json TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_versions_article ON article_versions(article_id)')
            c.execute('''CREATE TABLE IF NOT EXISTS special_productions(
                id INTEGER PRIMARY KEY AUTOINCREMENT, article_id INTEGER NOT NULL, candidate_id INTEGER,
                kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'propuesta', priority INTEGER NOT NULL DEFAULT 50,
                title TEXT, summary TEXT, justification TEXT, prompt TEXT, prompt_state TEXT NOT NULL DEFAULT 'pending',
                prompt_error TEXT, resources_json TEXT, sources_json TEXT, recommended_at TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(article_id, kind))''')
            cols = {r[1] for r in c.execute('PRAGMA table_info(articles)')}
            for name, ddl in {'format_level': 'TEXT', 'format_level_reason': 'TEXT', 'inbox_notified': 'INTEGER NOT NULL DEFAULT 0', 'schedule_auto': 'INTEGER NOT NULL DEFAULT 0'}.items():
                if name not in cols:
                    c.execute(f'ALTER TABLE articles ADD COLUMN {name} {ddl}')
            c.commit()
        finally:
            c.close()
        _ready[0] = key


# ---------------------------------------------------------------- formato editorial

def _plain(text):
    return layout._plain(text)


_VIDEO_RULES = [
    (r'\bcentenario\b|\b(50|75|100|125|150|175|200|250|300)\s+a[nñ]os\b|\b(50|75|100|125|150|175|200|250|300)\s+aniversario\b|aniversario\s+(n[uú]mero\s+)?(50|75|100|125|150|175|200|250|300)\b',
     'Aniversario redondo de un hecho histórico de La Línea: pide una pieza audiovisual con archivo'),
    (r'\binvestigaci[oó]n\s+(propia|de\s+infolinense)\b|\bexclusiva\s+de\s+infolinense\b', 'Investigación propia: el vídeo explica lo que hemos descubierto'),
    (r'\b(multitudinari[oa]|miles\s+de\s+(personas|linenses|vecinos)|hist[oó]ric[oa]\s+(jornada|d[ií]a|decisi[oó]n|acuerdo))\b',
     'Acontecimiento de gran repercusión para la ciudad'),
    (r'\b(historia\s+de\s+superaci[oó]n|h[eé]roe|salv[oó]\s+la\s+vida|cumple\s+(100|101|102|103|104|105)\s+a[nñ]os)\b',
     'Historia humana extraordinaria con potencial emocional'),
]
_CAROUSEL_RULES = [
    (r'\bcomparativa\b|\bprecios?\b[^.]{0,60}\b(sube|subida|baja|bajada|compar|m[aá]s\s+caro|m[aá]s\s+barato)', 'Comparativa de precios: una cifra por diapositiva'),
    (r'\bordenanza', 'Cambio de ordenanza: qué cambia y a quién afecta, punto por punto'),
    (r'\bpresupuestos?\s+(municipal|general|del\s+ayuntamiento|de\s+20\d\d)', 'Presupuesto municipal: partidas principales en diapositivas'),
    (r'\b(pgou|plan\s+general|gran\s+proyecto|proyecto\s+urban[ií]stico|plan\s+especial|reurbanizaci[oó]n\s+integral)\b', 'Gran proyecto urbanístico: fases, plazos e inversión'),
    (r'\b(recorrido|itinerario|horario\s+y\s+recorrido)\b[^.]{0,80}\b(cabalgata|procesi[oó]n|carrera|desfile|cortejo|salida)\b|\b(cabalgata|procesi[oó]n)\b[^.]{0,80}\b(recorrido|itinerario)\b',
     'Recorrido de cabalgata o procesión: mapa y horarios para guardar'),
    (r'\b(estad[ií]stica|encuesta|censo|padr[oó]n|ranking|r[aá]nking|datos\s+del\s+ine|epa)\b', 'Datos estadísticos: mejor explicados en gráficos'),
    (r'\bcronolog[ií]a\b|\bclaves\s+de\s+la\s+historia\b|\breportaje\s+hist[oó]rico\b', 'Cronología o reportaje histórico por etapas'),
    (r'\bmapa\b|\bzonas?\s+afectadas\b|\bcalles\s+afectadas\b', 'Información con mapa o zonas afectadas'),
    (r'\b(qu[eé]\s+cambia|c[oó]mo\s+te\s+afecta|requisitos|plazos?\s+para\s+(solicitar|pedir)|paso\s+a\s+paso|nuevas\s+normas)\b',
     'Medida que afecta a los vecinos: guía útil para guardar y compartir'),
]


def classify(article, candidate=None):
    """(nivel, motivo) para una noticia: 'portada' casi siempre; 'carrusel' o 'video' solo si aportan valor real."""
    a = article or {}
    c = candidate or {}
    text = ' '.join(str(x or '') for x in (a.get('headline'), a.get('subtitle'), (a.get('body') or '')[:1500], c.get('title')))
    plain = _plain(text)
    score = int(c.get('score') or 0)
    family = layout.family_for(a.get('section') or '', a.get('headline') or '')[0]
    for rx, why in _VIDEO_RULES:
        if re.search(rx, plain, re.I) and (score >= 80 or family == 'PATRIMONIO'):
            return 'video', why
    for rx, why in _CAROUSEL_RULES:
        if re.search(rx, plain, re.I):
            return 'carrusel', why
    nums = {n for n in re.findall(r'\b\d[\d.,]*\b', a.get('body') or '') if not re.fullmatch(r'(19|20)\d\d', n)}
    if len(nums) >= 7:
        return 'carrusel', 'Muchas cifras relevantes: se entienden mejor repartidas en diapositivas'
    return 'portada', ''


def _share(kind, days=30):
    """Proporción reciente de propuestas de un tipo sobre las noticias redactadas (referencia 8 % / 2 %)."""
    total = (db.row("SELECT COUNT(*) n FROM articles WHERE created_at>=datetime('now',?)", ('-%d day' % days,)) or {}).get('n') or 0
    made = (db.row("SELECT COUNT(*) n FROM special_productions WHERE kind=? AND created_at>=datetime('now',?)", (kind, '-%d day' % days)) or {}).get('n') or 0
    return made / max(total, 1), total


def level_for(article, candidate=None):
    """Clasificación con freno suave: si los especiales se disparan muy por encima de la referencia, solo pasan los más claros."""
    level, why = classify(article, candidate)
    if level == 'portada':
        return level, why
    share, total = _share(level)
    cap = 0.04 if level == 'video' else 0.14
    if total >= 25 and share > cap and int((candidate or {}).get('score') or 0) < 90:
        return 'portada', ''
    return level, why


# ---------------------------------------------------------------- bandeja

def _json(text, default):
    try:
        v = json.loads(text or '')
        return v if v is not None else default
    except (TypeError, ValueError):
        return default


def _ago(ts):
    if not ts:
        return ''
    try:
        dt = datetime.fromisoformat(str(ts).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo('UTC'))
        mins = int((datetime.now(ZoneInfo('UTC')) - dt).total_seconds() // 60)
    except ValueError:
        return ''
    if mins < 1:
        return 'ahora'
    if mins < 60:
        return 'hace %d min' % mins
    if mins < 48 * 60:
        return 'hace %d h' % (mins // 60)
    return 'hace %d días' % (mins // 1440)


def _verification(a, sources):
    missing = _json(a.get('missing_data_json'), [])
    official = any(re.search(r'lalinea\.es|boe\.es|bopcadiz|juntadeandalucia|gibraltar\.gov|dipucadiz|sede', str(s.get('url') or ''), re.I)
                   for s in sources if isinstance(s, dict))
    if missing:
        return 'pendiente', 'Faltan datos: ' + '; '.join(str(m) for m in missing[:2])[:160]
    if official or len(sources) >= 2:
        return 'verificada', 'Fuente oficial' if official else '%d fuentes coinciden' % len(sources)
    if sources:
        return 'una_fuente', 'Una sola fuente'
    return 'sin_fuente', 'Sin fuente enlazada'


def urgency(a, c):
    from . import alerts
    pr = (c or {}).get('editorial_priority') or ''
    text = '%s %s' % (a.get('headline') or '', (c or {}).get('title') or '')
    if pr == 'urgent' or alerts.URGENT.search(text):
        return 'urgente'
    if pr == 'today':
        return 'hoy'
    return 'normal'


def has_cover(a):
    """¿Tiene la imagen terminada (Canva exportada o imagen final subida)? Nunca vale la foto limpia de la web."""
    from pathlib import Path
    d = db.row('SELECT exported FROM canva_designs WHERE article_id=?', (a['id'],))
    return bool(d and d.get('exported') and a.get('render_path') and Path(a['render_path']).is_file())


def card(a, c=None):
    c = c or db.row('SELECT * FROM candidates WHERE id=?', (a.get('candidate_id'),)) or {}
    sources = _json(a.get('sources_json'), [])
    fam = layout.family_for(a.get('section') or '', a.get('headline') or '')
    vstate, vnote = _verification(a, sources)
    special = db.row("SELECT id,kind,status FROM special_productions WHERE article_id=? AND status!='descartado' ORDER BY id DESC LIMIT 1", (a['id'],))
    body = (a.get('body') or '').strip()
    lead = re.split(r'\n\s*\n', body)[0] if body else ''
    return {
        'id': a['id'], 'candidate_id': a.get('candidate_id'), 'brand': a.get('brand') or 'infolinense',
        'headline': a.get('headline') or c.get('title') or '', 'subtitle': a.get('subtitle') or '',
        'section': a.get('section_label') or a.get('section') or fam[0], 'family': fam[0], 'color': fam[2], 'text_color': fam[3],
        'detected_at': c.get('created_at') or a.get('created_at'), 'detected_ago': _ago(c.get('created_at') or a.get('created_at')),
        'level': a.get('format_level') or 'portada', 'level_label': LEVELS.get(a.get('format_level') or 'portada'),
        'level_reason': a.get('format_level_reason') or '', 'special': special,
        'urgency': urgency(a, c), 'summary': lead[:260], 'verification': vstate, 'verification_note': vnote,
        'has_cover': has_cover(a), 'cover_url': '/media/render/%s.png' % a['id'] if has_cover(a) and a.get('render_path') else None,
        'has_photo': bool(a.get('image_local')), 'canva_error': a.get('canva_error') or '',
        'status': a.get('status'), 'source_name': c.get('outlet') or c.get('source_name') or '', 'source_url': c.get('url') or '',
        'planned_at': c.get('planned_at'),
    }


def inbox(brand=''):
    _ensure()
    rows = db.rows(f"""SELECT a.* FROM articles a WHERE a.status IN ({','.join('?' * len(INBOX_STATUSES))})
                       AND COALESCE(a.hidden,0)=0 AND TRIM(COALESCE(a.headline,''))!='' AND LENGTH(TRIM(COALESCE(a.body,'')))>=120
                       AND COALESCE(a.scheduled_at,'')=''""", INBOX_STATUSES)
    if brand:
        rows = [r for r in rows if (r.get('brand') or 'infolinense') == brand]
    cands = {c['id']: c for c in db.rows('SELECT * FROM candidates WHERE id IN (%s)' % ','.join(str(int(r['candidate_id'])) for r in rows if r.get('candidate_id')))} if rows else {}
    out = [card(r, cands.get(r.get('candidate_id'))) for r in rows]
    order = {'urgente': 0, 'hoy': 1, 'normal': 2}
    out.sort(key=lambda x: (order.get(x['urgency'], 3), not x['has_cover'], str(x.get('detected_at') or '')), reverse=False)
    # Dentro de cada urgencia, lo más reciente primero
    out.sort(key=lambda x: (order.get(x['urgency'], 3), not x['has_cover']))
    return out


def detail(aid):
    a = db.row('SELECT * FROM articles WHERE id=?', (aid,))
    if not a:
        return None
    c = db.row('SELECT * FROM candidates WHERE id=?', (a.get('candidate_id'),)) or {}
    out = card(a, c)
    out.update({'body': a.get('body') or '', 'social_text': a.get('social_text') or '',
                'sources': _json(a.get('sources_json'), []),
                'research': _json(a.get('research_notes'), {}),
                'missing': _json(a.get('missing_data_json'), []),
                'versions': versions(aid)})
    from . import sources as src
    try:
        out['other_sources'] = src.links_for([c['id']]).get(c['id'], []) if c else []
    except Exception:
        out['other_sources'] = []
    return out


# ---------------------------------------------------------------- decisiones

def record(aid, action, reason='', note='', prev=None, cand_prev=None, sched_prev=None):
    _ensure()
    a = db.row('SELECT candidate_id FROM articles WHERE id=?', (aid,)) or {}
    return db.exec_('''INSERT INTO editorial_decisions(article_id,candidate_id,action,reason,note,prev_status,prev_candidate_status,prev_scheduled_at)
                       VALUES(?,?,?,?,?,?,?,?)''', (aid, a.get('candidate_id'), action, reason, note[:500], prev, cand_prev, sched_prev))


MIN_GAP_MINUTES = 45  # separación mínima entre dos publicaciones del mismo medio


def _taken(brand, exclude=None):
    from . import planner
    out = []
    for r in db.rows("SELECT id,scheduled_at,brand FROM articles WHERE status='approved' AND COALESCE(scheduled_at,'')!=''"):
        if r['id'] == exclude or (r.get('brand') or 'infolinense') != (brand or 'infolinense'):
            continue
        p = planner._parse(r['scheduled_at'])
        if p:
            out.append(p)
    return out


def _free(t, taken):
    return all(abs((t - x).total_seconds()) >= MIN_GAP_MINUTES * 60 for x in taken)


def engagement_table(brand=''):
    """Datos reales de rendimiento por franja. Primero Muse (si está conectado); si no, las cifras de Meta que guarda Desk."""
    try:
        from . import muse
        table = muse.best_slots(brand)
        if table:
            return table, 'Muse'
    except Exception:
        pass
    from . import stats
    try:
        return stats.best_slots(brand=brand), 'estadísticas de Meta de Desk'
    except Exception:
        return {'overall': {}, 'by_section': {}, 'samples': 0}, 'sin datos'


def editorial_class(a, c):
    """Tipo de urgencia editorial que decide cuánto puede esperar la publicación."""
    sec = layout.family_for((a or {}).get('section') or '', (a or {}).get('headline') or '')[0]
    if urgency(a, c) == 'urgente':
        return 'ultima_hora'
    if (a or {}).get('format_level') in ('carrusel', 'video'):
        return 'especial'
    if sec == 'AGENDA':
        return 'agenda'
    if sec == 'PATRIMONIO':
        return 'efemeride'
    if ((c or {}).get('editorial_priority') or '') == 'today':
        return 'relevante'
    return 'ordinaria'


def slot_for(a, c, now=None):
    """Hora al aprobar. Lo urgente sale ya; lo relevante en la primera franja libre; lo ordinario en la franja
    con mejor rendimiento real de las próximas 24 h. Nunca se retrasa lo urgente por buscar más interacción."""
    from . import planner, stats
    now = now or datetime.now(TZ)
    brand = (a or {}).get('brand') or 'infolinense'
    kind = editorial_class(a, c)
    taken = _taken(brand, (a or {}).get('id'))
    if kind == 'ultima_hora':
        return now + timedelta(minutes=2), 'Última hora: se publica nada más aprobar'
    planned = planner._parse((c or {}).get('planned_at'))
    if planned and planned > now + timedelta(minutes=5) and (c or {}).get('plan_locked') and _free(planned, taken):
        return planned, 'Hora fijada en la planificación'
    slots = []
    for d in range(0, 4):
        day = (now + timedelta(days=d)).date()
        for hh, mm in planner.DAY_SLOTS:
            t = datetime(day.year, day.month, day.day, hh, mm, tzinfo=TZ)
            if t > now + timedelta(minutes=5) and _free(t, taken):
                slots.append(t)
    if not slots:
        return now + timedelta(minutes=10), 'Parrilla llena: en 10 minutos'
    if kind == 'relevante':
        return slots[0], 'Actualidad relevante: primera franja libre'
    if kind in ('agenda', 'efemeride') and planned and planned.date() >= now.date():
        same = [t for t in slots if t.date() == planned.date()] or slots
        slots = same
    window = [t for t in slots if t <= now + timedelta(hours=24)] or slots[:3]
    table, origin = engagement_table(brand)
    if not table.get('samples') and not table.get('overall'):
        return window[0], 'Sin datos de rendimiento aún: primera franja libre'
    best = max(window, key=lambda t: (stats.predict(a.get('section'), a.get('headline'), t.strftime('%H:%M'), table), -t.timestamp()))
    return best, 'Mejor franja según %s' % origin


def make_room(aid, when, brand):
    """Una noticia importante desplaza lo ordinario aprobado automáticamente que caiga demasiado cerca.
    Lo que fijaste tú a mano no se toca."""
    from . import planner
    moved = []
    for r in db.rows("""SELECT a.id,a.scheduled_at,a.brand FROM articles a WHERE a.status='approved' AND COALESCE(a.scheduled_at,'')!=''
                        AND COALESCE(a.schedule_auto,0)=1 AND a.id!=?""", (aid,)):
        if (r.get('brand') or 'infolinense') != (brand or 'infolinense'):
            continue
        t = planner._parse(r['scheduled_at'])
        if not t or abs((t - when).total_seconds()) >= MIN_GAP_MINUTES * 60:
            continue
        taken = _taken(brand, r['id']) + [when]
        new = t + timedelta(minutes=MIN_GAP_MINUTES)
        for _ in range(48):
            if _free(new, taken):
                break
            new += timedelta(minutes=15)
        db.exec_('UPDATE articles SET scheduled_at=? WHERE id=?', (new.isoformat(timespec='minutes'), r['id']))
        moved.append({'id': r['id'], 'to': new.isoformat(timespec='minutes')})
    if moved:
        db.log('newsroom', 'Reorganizada la parrilla por la noticia %s: %s' % (aid, moved))
    return moved


def discard(aid, reason='otro', note=''):
    _ensure()
    a = db.row('SELECT * FROM articles WHERE id=?', (aid,))
    if not a:
        raise LookupError('Noticia no encontrada')
    if a['status'] in ('published', 'publishing'):
        raise ValueError('Ya está publicada: no se puede eliminar desde la bandeja')
    c = db.row('SELECT status FROM candidates WHERE id=?', (a.get('candidate_id'),)) or {}
    record(aid, 'discard', reason, note, a['status'], c.get('status'), a.get('scheduled_at'))
    db.exec_("UPDATE articles SET status='rejected',scheduled_at=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?", (aid,))
    if a.get('candidate_id'):
        db.exec_("UPDATE candidates SET status='archived',reason=? WHERE id=?", ('Eliminada en Redacción IA: ' + DISCARD_REASONS.get(reason, reason), a['candidate_id']))
    db.exec_("UPDATE special_productions SET status='descartado',updated_at=CURRENT_TIMESTAMP WHERE article_id=? AND status='propuesta'", (aid,))
    learned = []
    if reason in LEARN_REASONS and a.get('candidate_id'):
        try:
            from . import learn
            learned = learn.learn_from(a['candidate_id'])
        except Exception:
            learned = []
    db.log('newsroom', 'Noticia %s eliminada (%s)' % (aid, reason))
    return {'ok': True, 'learned': learned}


def undo(aid):
    """Deshace la última decisión (aprobar o eliminar) si es reciente y la noticia aún no ha salido."""
    _ensure()
    d = db.row("""SELECT * FROM editorial_decisions WHERE article_id=? AND undone=0 AND action IN ('approve','discard')
                  AND created_at>=datetime('now',?) ORDER BY id DESC LIMIT 1""", (aid, '-%d minutes' % UNDO_MINUTES))
    if not d:
        raise ValueError('No hay nada que deshacer (pasados %d minutos ya no se puede)' % UNDO_MINUTES)
    a = db.row('SELECT * FROM articles WHERE id=?', (aid,))
    if not a:
        raise LookupError('Noticia no encontrada')
    if a['status'] in ('published', 'publishing') or a.get('web_published'):
        raise ValueError('Ya se ha publicado: no se puede deshacer')
    db.exec_('UPDATE articles SET status=?,scheduled_at=?,schedule_error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?',
             (d.get('prev_status') or 'review_ready', d.get('prev_scheduled_at'), aid))
    if d.get('candidate_id') and d.get('prev_candidate_status'):
        db.exec_('UPDATE candidates SET status=? WHERE id=?', (d['prev_candidate_status'], d['candidate_id']))
    if d['action'] == 'discard':
        db.exec_("UPDATE special_productions SET status='propuesta' WHERE article_id=? AND status='descartado'", (aid,))
    db.exec_('UPDATE editorial_decisions SET undone=1 WHERE id=?', (d['id'],))
    db.log('newsroom', 'Deshecha la decisión %s de la noticia %s' % (d['action'], aid))
    return {'ok': True, 'undone': d['action']}


# ---------------------------------------------------------------- versiones y rehacer

_SNAP_FIELDS = ('headline', 'subtitle', 'body', 'social_text', 'image_local', 'image_url', 'image_source', 'image_license',
                'image_kind', 'image_author', 'section', 'section_label', 'focus')


def snapshot(aid, part='', instructions=''):
    _ensure()
    a = db.row('SELECT * FROM articles WHERE id=?', (aid,))
    if not a:
        return None
    snap = {k: a.get(k) for k in _SNAP_FIELDS}
    return db.exec_('INSERT INTO article_versions(article_id,part,instructions,snapshot_json) VALUES(?,?,?,?)',
                    (aid, part, (instructions or '')[:1000], json.dumps(snap, ensure_ascii=False)))


def versions(aid):
    _ensure()
    out = []
    for v in db.rows('SELECT id,part,instructions,snapshot_json,created_at FROM article_versions WHERE article_id=? ORDER BY id DESC LIMIT 20', (aid,)):
        s = _json(v['snapshot_json'], {})
        out.append({'id': v['id'], 'part': REDO_PARTS.get(v['part'], v['part'] or ''), 'instructions': v['instructions'] or '',
                    'headline': s.get('headline') or '', 'subtitle': s.get('subtitle') or '', 'created_at': v['created_at']})
    return out


def restore(aid, vid):
    _ensure()
    v = db.row('SELECT * FROM article_versions WHERE id=? AND article_id=?', (vid, aid))
    if not v:
        raise LookupError('Versión no encontrada')
    snapshot(aid, 'restore', 'Antes de recuperar la versión %s' % vid)
    s = _json(v['snapshot_json'], {})
    fields = [k for k in _SNAP_FIELDS if k in s]
    db.exec_('UPDATE articles SET %s,updated_at=CURRENT_TIMESTAMP WHERE id=?' % ','.join('%s=?' % k for k in fields), tuple(s[k] for k in fields) + (aid,))
    return {'ok': True}


REDO_SYSTEM = '''Eres el redactor jefe de InfoLinense (La Línea de la Concepción). Rehaces una parte de una noticia ya redactada.
Normas que no se rompen:
- Usa SOLO los hechos que aparecen en la noticia actual y en las notas de investigación. No inventes cifras, fechas, nombres, citas ni declaraciones.
- Distingue hechos confirmados, declaraciones (atribuidas), previsiones y asuntos pendientes. Si hay datos que se contradicen, dilo.
- Titular de 60 a 110 caracteres, informativo, sin clickbait. Entradilla (primer párrafo) de 250 caracteres como máximo. Cuerpo de 3 a 6 párrafos.
- Español claro y cercano para vecinos de La Línea. Sin emojis, sin exclamaciones, sin fórmulas de gabinete.
- Devuelve únicamente JSON válido con las claves: headline, subtitle, body (párrafos separados por una línea en blanco).'''


def redo_text(aid, part, instructions=''):
    """Reescribe titular, subtítulo, texto, enfoque o todo, con instrucciones opcionales. Guarda la versión anterior."""
    from . import ai
    a = db.row('SELECT * FROM articles WHERE id=?', (aid,))
    if not a:
        raise LookupError('Noticia no encontrada')
    if a['status'] in ('published', 'publishing'):
        raise ValueError('Ya está publicada: edítala desde el editor')
    asks = {
        'headline': 'Rehaz SOLO el titular (headline). Devuelve subtitle y body exactamente iguales.',
        'subtitle': 'Rehaz SOLO el subtítulo (subtitle). Devuelve headline y body exactamente iguales.',
        'body': 'Rehaz SOLO el cuerpo (body). Devuelve headline y subtitle exactamente iguales.',
        'angle': 'Cambia el enfoque de la noticia (qué se destaca primero y por qué importa a los vecinos) y reescribe titular, subtítulo y cuerpo con ese enfoque.',
        'complete': 'Reescribe la noticia completa: titular, subtítulo y cuerpo.',
    }
    if part not in asks:
        raise ValueError('Parte no válida')
    research = a.get('research_notes') or ''
    prompt = ('%s\n%s\n\nNOTICIA ACTUAL\nTitular: %s\nSubtítulo: %s\nCuerpo:\n%s\n\nNOTAS DE INVESTIGACIÓN Y FUENTES (únicos datos permitidos):\n%s'
              % (asks[part], ('Instrucciones del editor: ' + instructions.strip()) if instructions.strip() else '',
                 a.get('headline') or '', a.get('subtitle') or '', a.get('body') or '', research[:9000]))
    data, provider, _ = ai.ask_json(REDO_SYSTEM, prompt, max_tokens=2500)
    if not isinstance(data, dict):
        raise ValueError('La IA no devolvió un texto válido. Prueba otra vez.')
    new = {'headline': a.get('headline') or '', 'subtitle': a.get('subtitle') or '', 'body': a.get('body') or ''}
    keys = {'headline': ['headline'], 'subtitle': ['subtitle'], 'body': ['body']}.get(part, ['headline', 'subtitle', 'body'])
    for k in keys:
        v = str(data.get(k) or '').strip()
        if v:
            new[k] = ai.clean_meta(v) if k == 'body' else v.strip().strip('"«»')
    if new['body'] and len(new['body']) > 2600:
        new['body'] = ai._trim_body(new['body'], 2600)
    snapshot(aid, part, instructions)
    social = a.get('social_text') if part in ('headline', 'subtitle') else new['body']
    db.exec_('UPDATE articles SET headline=?,subtitle=?,body=?,social_text=?,ai_provider=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',
             (new['headline'], new['subtitle'], new['body'], social, provider or a.get('ai_provider'), aid))
    record(aid, 'redo', part, instructions)
    return new


def redo_photo(aid, instructions=''):
    """Siguiente foto válida entre las candidatas (archivo propio y fuente primero), sin repetir la actual."""
    from . import photos
    a = db.row('SELECT * FROM articles WHERE id=?', (aid,))
    if not a:
        raise LookupError('Noticia no encontrada')
    cands = _json(a.get('image_candidates_json'), [])
    current = a.get('image_url') or ''
    tried = {v for v in (_json(r['snapshot_json'], {}).get('image_url') for r in db.rows('SELECT snapshot_json FROM article_versions WHERE article_id=?', (aid,))) if v}
    rest = [x for x in cands if isinstance(x, dict) and x.get('url') not in tried | {current}]
    if instructions.strip() or not rest:
        try:
            rest = photos.internet_images(instructions.strip() or a.get('photo_query') or a.get('headline') or '') + rest
        except Exception:
            pass
        rest = [x for x in rest if isinstance(x, dict) and x.get('url') not in tried | {current}]
    chosen, local = photos.first_usable(rest)
    if not chosen or not local:
        raise ValueError('No hay otra foto válida. Sube una propia desde el editor.')
    snapshot(aid, 'photo', instructions)
    db.exec_('''UPDATE articles SET image_url=?,image_source=?,image_license=?,image_local=?,image_kind=?,image_author=?,
                render_path=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?''',
             (chosen.get('url', ''), chosen.get('source', ''), chosen.get('license', ''), local, chosen.get('kind', ''), chosen.get('author', ''), aid))
    db.exec_('UPDATE canva_designs SET exported=0 WHERE article_id=?', (aid,))
    record(aid, 'redo', 'photo', instructions)
    return {'image_source': chosen.get('source', '')}


def rebuild_cover(aid):
    """Portada nueva en Canva con el texto y la foto actuales."""
    from . import canva
    a = db.row('SELECT * FROM articles WHERE id=?', (aid,))
    if not a:
        raise LookupError('Noticia no encontrada')
    out = canva.create_design(a)
    db.exec_('UPDATE articles SET canva_error=NULL WHERE id=?', (aid,))
    if not out.get('exported'):
        raise ValueError('Canva creó el diseño pero no pudo exportarlo: ' + str(out.get('export_error') or '')[:200])
    return out


def cover_in_background(aid):
    """Tras rehacer texto o foto, la portada se rehace sola si Canva está conectado."""
    def run():
        from . import canva
        try:
            if canva.ready() and canva.connected():
                rebuild_cover(aid)
        except Exception as exc:
            db.exec_('UPDATE articles SET canva_error=? WHERE id=?', (str(exc)[:300], aid))
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- producciones especiales

SPECIAL_SYSTEM = '''Eres el jefe de producción visual de InfoLinense, medio digital de La Línea de la Concepción (Cádiz).
Preparas un PROMPT DE PRODUCCIÓN completo, en español, que el editor pegará tal cual en Claude para producir la pieza.
No es un prompt genérico: debe estar listo para empezar a producir.
Normas:
- Usa SOLO los datos de la noticia y de sus fuentes. No inventes cifras, fechas, nombres ni citas. Si falta un dato, indícalo como "[PENDIENTE DE CONFIRMAR: …]".
- Incluye la identidad visual exacta que se te da (tamaños, tipografías, colores HEX, márgenes).
- Sin emojis.
Devuelve JSON con: prompt (texto completo del prompt), summary (2 frases), recommended_when (cuándo publicarlo, en una frase), resources (lista de recursos gráficos o de archivo necesarios).'''

CAROUSEL_SECTIONS = ['Objetivo de la publicación', 'Enfoque editorial', 'Gancho de la primera diapositiva', 'Número recomendado de diapositivas',
                     'Textos definitivos de cada diapositiva', 'Datos contrastados', 'Fuentes originales', 'Fotografías y recursos gráficos',
                     'Mapas o gráficos necesarios', 'Instrucciones de composición', 'Identidad visual de InfoLinense', 'Tipografías y colores exactos',
                     'Última diapositiva', 'Texto para acompañar la publicación']
VIDEO_SECTIONS = ['Concepto creativo', 'Gancho inicial', 'Guion completo', 'Locución definitiva', 'Storyboard', 'Escenas con duración estimada',
                  'Dirección artística', 'Motion graphics', 'Animaciones', 'Transiciones', 'Música y diseño sonoro', 'Fotografías y vídeos de referencia',
                  'Recursos históricos', 'Fuentes contrastadas', 'Formato y duración', 'Texto para redes sociales']


def _identity_text(a):
    fam = layout.family_for(a.get('section') or '', a.get('headline') or '')
    base = ', '.join('%s %s' % (k, v) for k, v in IDENTITY['base_colors'].items())
    return ('Formatos: feed %s y Stories %s. Titular: %s. Subtítulo: %s. Márgenes: %s. Texto sobre foto: %s. '
            'Colores base: %s (no usar azul marino). Color de la sección %s: fondo %s con texto %s. '
            'Historia y efemérides: tonos marrones de la plantilla de Historia.'
            % (IDENTITY['sizes']['feed'], IDENTITY['sizes']['stories'], IDENTITY['headline_font'], IDENTITY['subtitle_font'],
               IDENTITY['margins'], IDENTITY['text_effect'], base, fam[0], fam[2], fam[3]))


def _fallback_prompt(a, kind, sources):
    sections = CAROUSEL_SECTIONS if kind == 'carrusel' else VIDEO_SECTIONS
    src = '\n'.join('- %s: %s' % (s.get('name') or 'Fuente', s.get('url') or '') for s in sources if isinstance(s, dict)) or '- (sin enlaces guardados)'
    what = 'un carrusel de Instagram/Facebook' if kind == 'carrusel' else 'un vídeo vertical para Reels, TikTok y Shorts'
    head = ('Produce %s para InfoLinense sobre esta noticia. Usa solo estos datos; lo que falte márcalo como [PENDIENTE DE CONFIRMAR].\n\n'
            'NOTICIA\nTitular: %s\nSubtítulo: %s\n\n%s\n\nFUENTES\n%s\n\nIDENTIDAD VISUAL\n%s\n\nENTREGA, punto por punto:\n'
            % (what, a.get('headline') or '', a.get('subtitle') or '', a.get('body') or '', src, _identity_text(a)))
    return head + '\n'.join('%d. %s' % (i + 1, s) for i, s in enumerate(sections))


def build_prompt(sp_id):
    """Genera el prompt completo de una producción especial (IA; si falla, plantilla completa con los datos)."""
    _ensure()
    sp = db.row('SELECT * FROM special_productions WHERE id=?', (sp_id,))
    if not sp:
        return
    a = db.row('SELECT * FROM articles WHERE id=?', (sp['article_id'],))
    if not a:
        return
    sources = _json(a.get('sources_json'), [])
    kind = sp['kind']
    sections = CAROUSEL_SECTIONS if kind == 'carrusel' else VIDEO_SECTIONS
    photos_list = [x for x in _json(a.get('image_candidates_json'), []) if isinstance(x, dict)][:8]
    req = ('Tipo de pieza: %s.\nMotivo editorial: %s\n\nEl prompt debe tener estos apartados, en este orden y desarrollados por completo:\n%s\n\n'
           'IDENTIDAD VISUAL (cópiala exacta en el prompt):\n%s\n\nNOTICIA\nTitular: %s\nSubtítulo: %s\nSección: %s\nCuerpo:\n%s\n\n'
           'NOTAS DE INVESTIGACIÓN:\n%s\n\nFUENTES:\n%s\n\nFOTOS DISPONIBLES:\n%s'
           % ('Carrusel (lo produce el editor con Claude)' if kind == 'carrusel' else 'Vídeo especial (lo produce el editor con Claude)',
              sp.get('justification') or '', '\n'.join('- ' + s for s in sections), _identity_text(a),
              a.get('headline') or '', a.get('subtitle') or '', a.get('section') or '', a.get('body') or '',
              (a.get('research_notes') or '')[:6000],
              '\n'.join('- %s: %s' % (s.get('name') or '', s.get('url') or '') for s in sources if isinstance(s, dict)),
              '\n'.join('- %s (%s) %s' % (p.get('source') or '', p.get('license') or 's/l', p.get('url') or '') for p in photos_list)))
    try:
        from . import ai
        if not ai.AI_ENABLED:
            raise RuntimeError('IA no configurada')
        data, provider, _ = ai.ask_json(SPECIAL_SYSTEM, req, max_tokens=6000)
        prompt = str((data or {}).get('prompt') or '').strip()
        if len(prompt) < 400:
            raise ValueError('Prompt demasiado corto')
        db.exec_('''UPDATE special_productions SET prompt=?,summary=COALESCE(NULLIF(?,''),summary),recommended_at=COALESCE(NULLIF(?,''),recommended_at),
                    resources_json=?,prompt_state='ready',prompt_error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?''',
                 (prompt, str(data.get('summary') or '')[:600], str(data.get('recommended_when') or '')[:200],
                  json.dumps([str(r)[:300] for r in (data.get('resources') or [])][:20], ensure_ascii=False), sp_id))
    except Exception as exc:
        db.exec_('''UPDATE special_productions SET prompt=?,prompt_state='fallback',prompt_error=?,updated_at=CURRENT_TIMESTAMP WHERE id=?''',
                 (_fallback_prompt(a, kind, sources), str(exc)[:300], sp_id))


def propose_special(aid, kind, justification):
    """Crea (una sola vez) la propuesta especial vinculada a la noticia. La portada informativa sigue su curso aparte."""
    _ensure()
    a = db.row('SELECT * FROM articles WHERE id=?', (aid,))
    if not a or kind not in ('carrusel', 'video'):
        return None
    c = db.row('SELECT score,editorial_priority FROM candidates WHERE id=?', (a.get('candidate_id'),)) or {}
    prio = min(100, int(c.get('score') or 50) + (20 if kind == 'video' else 0))
    lead = re.split(r'\n\s*\n', (a.get('body') or '').strip())[0][:400] if a.get('body') else ''
    sid = db.exec_('''INSERT OR IGNORE INTO special_productions(article_id,candidate_id,kind,priority,title,summary,justification,sources_json,recommended_at)
                      VALUES(?,?,?,?,?,?,?,?,?)''',
                   (aid, a.get('candidate_id'), kind, prio, a.get('headline') or '', lead, justification,
                    a.get('sources_json') or '[]', 'Tras publicar la portada informativa'))
    row = db.row('SELECT id FROM special_productions WHERE article_id=? AND kind=?', (aid, kind))
    return row['id'] if row else sid


def specials(include_closed=False):
    _ensure()
    where = '' if include_closed else "WHERE s.status IN ('propuesta','produccion')"
    rows = db.rows(f'''SELECT s.*,a.section,a.status article_status,a.brand FROM special_productions s
                       LEFT JOIN articles a ON a.id=s.article_id {where} ORDER BY CASE s.status WHEN 'produccion' THEN 0 WHEN 'propuesta' THEN 1 ELSE 2 END,
                       s.priority DESC, s.id DESC''')
    for r in rows:
        r['sources'] = _json(r.pop('sources_json', None), [])
        r['resources'] = _json(r.pop('resources_json', None), [])
        r['kind_label'] = LEVELS.get(r['kind'], r['kind'])
        r['status_label'] = SPECIAL_STATES.get(r['status'], r['status'])
    return rows


def set_special_state(sid, state):
    _ensure()
    if state not in SPECIAL_STATES:
        raise ValueError('Estado no válido')
    if not db.row('SELECT id FROM special_productions WHERE id=?', (sid,)):
        raise LookupError('Propuesta no encontrada')
    db.exec_('UPDATE special_productions SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?', (state, sid))
    return {'ok': True}


def special_resources_zip(sid):
    """ZIP con el prompt, las fuentes y las fotos candidatas ya descargadas."""
    import io
    import zipfile
    from pathlib import Path
    sp = db.row('SELECT * FROM special_productions WHERE id=?', (sid,))
    if not sp:
        raise LookupError('Propuesta no encontrada')
    a = db.row('SELECT * FROM articles WHERE id=?', (sp['article_id'],)) or {}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('prompt.txt', sp.get('prompt') or '')
        z.writestr('noticia.txt', '%s\n\n%s\n\n%s' % (a.get('headline') or '', a.get('subtitle') or '', a.get('body') or ''))
        src = _json(sp.get('sources_json'), [])
        z.writestr('fuentes.txt', '\n'.join('%s — %s' % (s.get('name') or '', s.get('url') or '') for s in src if isinstance(s, dict)))
        res = _json(sp.get('resources_json'), [])
        if res:
            z.writestr('recursos.txt', '\n'.join('- ' + str(r) for r in res))
        photos_txt = []
        for p in [x for x in _json(a.get('image_candidates_json'), []) if isinstance(x, dict)][:12]:
            photos_txt.append('%s · %s · %s · %s' % (p.get('source') or '', p.get('author') or '', p.get('license') or '', p.get('url') or ''))
        z.writestr('fotos_y_licencias.txt', '\n'.join(photos_txt))
        for i, path in enumerate([a.get('image_local'), a.get('render_path')]):
            if path and Path(path).is_file():
                z.write(path, 'imagenes/%s%s' % (('foto', 'portada')[i], Path(path).suffix or '.jpg'))
    return buf.getvalue(), 'produccion-%s-%s.zip' % (sp['kind'], sid)


# ---------------------------------------------------------------- trabajo periódico y avisos

_tick_lock = threading.Lock()


def tick(max_prompts=2):
    """Cada pocos minutos: clasifica las nuevas, crea propuestas especiales y manda los avisos que tocan."""
    if not _tick_lock.acquire(blocking=False):
        return
    try:
        _ensure()
        from . import alerts
        new = db.rows(f"""SELECT a.*,c.score,c.title ctitle,c.editorial_priority FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id
                          WHERE a.status IN ({','.join('?' * len(INBOX_STATUSES))}) AND a.format_level IS NULL
                          AND TRIM(COALESCE(a.headline,''))!='' AND LENGTH(TRIM(COALESCE(a.body,'')))>=120 ORDER BY a.id LIMIT 40""", INBOX_STATUSES)
        for a in new:
            cand = {'score': a.get('score'), 'title': a.get('ctitle'), 'editorial_priority': a.get('editorial_priority')}
            level, why = level_for(a, cand)
            db.exec_('UPDATE articles SET format_level=?,format_level_reason=? WHERE id=?', (level, why, a['id']))
            if level in ('carrusel', 'video'):
                sid = propose_special(a['id'], level, why)
                if sid:
                    alerts.notify('special', 'Propuesta de %s: %s' % ('vídeo' if level == 'video' else 'carrusel', (a.get('headline') or '')[:90]),
                                  why, '/#specials', key='special:%s' % sid)
        for sp in db.rows("SELECT id FROM special_productions WHERE prompt_state='pending' ORDER BY priority DESC, id LIMIT ?", (max_prompts,)):
            build_prompt(sp['id'])
        # Avisos: lo urgente uno a uno; lo demás agrupado cuando se acumula
        pending = inbox()
        for it in pending:
            if it['urgency'] == 'urgente' and it['verification'] in ('verificada', 'una_fuente'):
                alerts.notify('urgent', 'Última hora: ' + it['headline'][:100], 'Lista para aprobar · ' + (it['verification_note'] or ''),
                              '/#inbox/%s' % it['id'], key='inbox_urgent:%s' % it['id'])
        threshold = max(1, int(db.get_setting('inbox_notify_threshold', '5') or 5))
        if len(pending) >= threshold:
            bucket = len(pending) // threshold
            day = datetime.now(TZ).strftime('%Y-%m-%d')
            alerts.notify('pending', '%d noticias esperan tu decisión' % len(pending),
                          ' · '.join(x['headline'][:40] for x in pending[:3]), '/#inbox', key='inbox_pending:%s:%s' % (day, bucket))
        # Novedades importantes de historias ya publicadas
        for c in db.rows("""SELECT c.id,c.title,c.update_of FROM candidates c JOIN articles a ON a.candidate_id=c.update_of AND a.status='published'
                            WHERE c.update_of IS NOT NULL AND c.created_at>=datetime('now','-1 day')"""):
            alerts.notify('update', 'Novedad en una noticia publicada', (c['title'] or '')[:160], '/#sort', key='update:%s' % c['id'])
    except Exception as exc:
        db.log('newsroom_error', str(exc)[:250])
    finally:
        _tick_lock.release()


def loop():
    time.sleep(20)
    while True:
        tick()
        time.sleep(120)

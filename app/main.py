import os, json, re, threading, time, ipaddress, zipfile
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from io import BytesIO
from pathlib import Path
from uuid import UUID
from contextlib import closing
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Depends, Request
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from . import db, sources, pipeline, publishers, photos, canva, ai, planner, layout, social, social_publish, brands, ocr, storage, learn, alerts, topics, agenda, stats, formats
from . import video as videos
from . import efemerides
from . import review as checks
from .chatgpt_import import router as chatgpt_import_router
from .auth import login, require_auth
from starlette.concurrency import run_in_threadpool
from .config import BASE_DIR, RENDER_DIR, UPLOAD_DIR, SCAN_INTERVAL_MINUTES, AUTO_PIPELINE, OPENAI_API_KEY, ADMIN_PASSWORD, JWT_SECRET, PUBLISH_MODE, CORS_ORIGINS, PUBLIC_BASE_URL, AUTO_PUBLISH

VERSION='7.14.0'
app=FastAPI(title='InfoLinense Desk',version=VERSION)
app.include_router(chatgpt_import_router)

from fastapi.responses import JSONResponse as _JR
@app.exception_handler(OSError)
async def _disk_full(request,exc):
    if getattr(exc,'errno',None)==28:
        try: await run_in_threadpool(storage.cleanup,True)
        except Exception: pass
        return _JR({'detail':'El disco del servidor estaba lleno: ya se ha liberado espacio. Vuelve a intentarlo.'},status_code=507)
    raise exc

@app.middleware('http')
async def _space_before_uploads(request,call_next):
    """Antes de recibir fotos o zips: si el disco está casi lleno, se borra lo que ya no hace falta."""
    if request.method=='POST' and 'multipart' in (request.headers.get('content-type') or ''):
        try: await run_in_threadpool(storage.ensure_space)
        except Exception: pass
    return await call_next(request)
app.add_middleware(CORSMiddleware,allow_origins=CORS_ORIGINS,allow_credentials=False,allow_methods=['*'],allow_headers=['Authorization','Content-Type'])
db.init_db()
social_publish.init_tables()
brands.init_tables()

class LoginIn(BaseModel): password:str
class PublishIn(BaseModel):
    networks:list[str]|None=None
    publish_web:bool|None=None
class RepublishIn(PublishIn):
    request_id:UUID
class ScheduleIn(PublishIn):
    at:str
class StoryScheduleIn(BaseModel): at:str
class MoveIn(BaseModel): date:str; slot:str='morning'; time:str|None=None
class PageIn(BaseModel): page_id:str
class TokenIn(BaseModel): token:str
class BufferTikTokIn(BaseModel): token:str; channel_id:str=''
class BufferInstagramIn(BaseModel): token:str; channel_id:str=''
class SourceIn(BaseModel):
    name:str
    url:str
    kind:str='rss'
    priority:int=50
    official:bool=False
    local_scope:bool=False
    brand:str='infolinense'
class EditArticle(BaseModel):
    network_texts:str|None=None
    section:str|None=None; headline:str|None=None; headline_size:str|None=None; photo_zoom:float|None=None; photo_x:float|None=None; photo_y:float|None=None; subtitle:str|None=None; body:str|None=None; graphic_summary:str|None=None; image_headline:str|None=None; brand:str|None=None; section_label:str|None=None
class PhotoChoice(BaseModel): url:str; source:str=''; license:str=''; author:str=''; confirm_permission:bool=False
class TriageIn(BaseModel): priority:str; planned_at:str|None=None
class NewsSearchIn(BaseModel): query:str
class CarouselPhoto(BaseModel): url:str; source:str=''; license:str=''; author:str=''; publish_safe:bool=False
class CarouselDesignIn(BaseModel): photo_urls:list[str]



def ai_error_text(e):
    """Human message plus what the provider really answered."""
    def one(err):
        name=ai.PROVIDER_NAMES.get(err.provider,err.provider or 'IA')
        tech=' · '.join(x for x in [f'HTTP {err.status}' if err.status else '',err.code or '',err.raw or ''] if x)
        text=f'{name}: {err}'
        if tech: text+=f' (respuesta del proveedor: {tech})'
        if err.retry_after: text+=f' Reintenta en {err.retry_after} s.'
        return text
    text=one(e)
    for extra in getattr(e,'fallback_errors',[]) or []:
        text+=' — También se probó '+one(extra)
    return text

@app.exception_handler(ai.AIProviderError)
async def ai_error_handler(request,exc):
    status=503 if exc.kind in ('rate_limit','overloaded','network','empty','error') else 502
    headers={'Retry-After':str(exc.retry_after)} if exc.retry_after else None
    return JSONResponse(status_code=status,content={'detail':ai_error_text(exc),'error':exc.as_dict()},headers=headers)

@app.post('/api/auth/login')
def auth_login(body:LoginIn): return {'token':login(body.password)}
@app.get('/api/health')
def health():
    return {'ok':True,'version':VERSION,'auth_configured':bool(ADMIN_PASSWORD and JWT_SECRET),'openai_configured':bool(OPENAI_API_KEY),'claude_configured':bool(ai.ANTHROPIC_API_KEY),'ai_configured':ai.AI_ENABLED,'ai_provider':ai.ACTIVE_PROVIDER or None,'ai_fallback':[p for p in ai.provider_chain()[1:]],'draft_provider':ai.ACTIVE_PROVIDER or 'source_draft','draft_mode':'ai' if ai.AI_ENABLED else 'source_draft','web_search':{p:ai.web_enabled(p) for p in ai.provider_chain()},'publish_mode':PUBLISH_MODE,'auto_publish':bool(AUTO_PUBLISH and PUBLISH_MODE!='none'),'paid_ai_allowed':ai.AI_ALLOW_PAID,'ocr':ocr.available(),'disk_free_mb':storage.free_bytes()//(1024*1024)}

@app.get('/api/ai/check',dependencies=[Depends(require_auth)])
def ai_check():
    """Real, tiny request to each configured AI provider: shows exactly what it answers."""
    return ai.check_providers()
@app.get('/api/capabilities',dependencies=[Depends(require_auth)])
def capabilities():
    return {'real_photo_only':True,'ai_image_generation':False,'max_social_chars':2200,'ai_configured':ai.AI_ENABLED,'ai_provider':ai.ACTIVE_PROVIDER or None,'draft_provider':ai.ACTIVE_PROVIDER or 'source_draft','auto_pipeline':AUTO_PIPELINE,'public_base_url':PUBLIC_BASE_URL,'canva_configured':canva.ready(),'canva_connected':canva.connected(),'canva_redirect_uri':canva.callback_url(),'primary_template':'canva' if canva.ready() and canva.connected() else 'unavailable','canva_template_url':'https://www.canva.com/brand/brand-templates/'+canva.TEMPLATE_ID if canva.TEMPLATE_ID else None}

@app.get('/api/sections',dependencies=[Depends(require_auth)])
def sections():
    return [{'name':l,'family':fam,'background':bg,'color':col} for l,fam,bg,col in layout.all_labels()]

@app.get('/api/canva/connect',dependencies=[Depends(require_auth)])
def connect_canva():
    try: return {'url':canva.authorization_url()}
    except ValueError as e: raise HTTPException(400,str(e))

@app.get('/api/canva/template',dependencies=[Depends(require_auth)])
def canva_template_status():
    try: return canva.template_status()
    except ValueError as e: raise HTTPException(400,str(e))

@app.get('/api/canva/permissions',dependencies=[Depends(require_auth)])
def canva_permissions():
    try: return canva.permission_status()
    except ValueError as e: raise HTTPException(400,str(e))

@app.get('/api/canva/callback')
def canva_callback(code:str='',state:str='',error:str=''):
    if error: raise HTTPException(400,'Canva no autorizó la conexión')
    try: canva.complete(code,state)
    except ValueError as e: raise HTTPException(400,str(e))
    return RedirectResponse((PUBLIC_BASE_URL or '')+'/#settings',status_code=303)

@app.post('/api/articles/{aid}/canva',dependencies=[Depends(require_auth)])
def create_canva_design(aid:int):
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    try: return canva.create_design(a)
    except ValueError as e: raise HTTPException(400,str(e))
@app.post('/api/articles/{aid}/canva/export',dependencies=[Depends(require_auth)])
def export_canva_design(aid:int):
    with _publication_locks[aid % len(_publication_locks)]:
        a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
        if not a: raise HTTPException(404)
        try: return canva.export_design(a)
        except ValueError as e: raise HTTPException(400,str(e))
@app.get('/api/dashboard',dependencies=[Depends(require_auth)])
def dashboard():
    return {'counts':{'new':db.row("SELECT COUNT(*) n FROM candidates WHERE status='new'")['n'],
                      'researched':db.row("SELECT COUNT(*) n FROM candidates WHERE status='researched'")['n'],
                      'draft':db.row("SELECT COUNT(*) n FROM candidates WHERE status='draft'")['n'],
                      'review':db.row("SELECT COUNT(*) n FROM articles WHERE status='review_ready'")['n'],
                      'approved':db.row("SELECT COUNT(*) n FROM articles WHERE status='approved'")['n'],
                      'published':db.row("SELECT COUNT(*) n FROM articles WHERE status='published'")['n']},
            'latest':db.rows("SELECT * FROM candidates WHERE status IN ('new','researched','draft') ORDER BY id DESC LIMIT 15"),
            'activity':db.rows('SELECT * FROM activity ORDER BY id DESC LIMIT 12')}
@app.get('/api/radar/stats',dependencies=[Depends(require_auth)])
def radar_stats():
    midnight=datetime.now(ZoneInfo('Europe/Madrid')).replace(hour=0,minute=0,second=0,microsecond=0)
    start=midnight.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    entries=db.rows('SELECT published_at FROM candidates WHERE created_at>=?',(start,))
    dated=[sources.publication_datetime(x['published_at']) for x in entries]
    confirmed=sum(1 for date in dated if date and date>=midnight.astimezone(timezone.utc))
    undated=sum(1 for date in dated if date is None)
    return {'date':midnight.date().isoformat(),'timezone':'Europe/Madrid','target':50,'found':confirmed,
            'discovered_today':len(entries),'undated_today':undated,
            'source_count':db.row('SELECT COUNT(*) n FROM sources WHERE active=1')['n'],
            'sources':db.rows('''SELECT s.id,s.name,s.kind,s.active,s.last_checked_at,s.last_success_at,
                       s.last_error,s.items_seen,s.items_added,
                       (SELECT COUNT(*) FROM candidates c WHERE c.source_id=s.id AND c.created_at>=?) today
                       FROM sources s ORDER BY s.priority DESC''',(start,))}
def _scan_and_plan():
    r=sources.scan_all()
    if not r.get('busy'):
        if AUTO_PIPELINE: r['pipeline']=pipeline.auto_process(r['added'])
        try: social.scan()
        except Exception as e: db.log('social_error',str(e)[:250])
        try: planner.rebuild_schedule()
        except Exception as e: db.log('schedule_error',str(e)[:250])
        r['auto_drafts_queued']=pipeline.queue_useful_pending()
    return r

@app.post('/api/scan',dependencies=[Depends(require_auth)])
def scan(wait:int=0,brand:str=''):
    """«Buscar»: empieza en segundo plano (primero Ayuntamiento, edictos y licitaciones) y el panel va mostrando lo que llega."""
    if brand == 'cofrade':
        from . import facebook_jobs
        return facebook_jobs.start(_scan_and_plan)
    if wait: return _scan_and_plan()
    if sources._scan_state['busy'] or sources._scan_lock.locked():
        return {**sources._scan_state,'started':False,'busy':True}
    sources._scan_state.update(busy=True,phase='Empezando',added=0,checked=0,total=0,started_at=time.time())  # ya «buscando» desde este momento
    threading.Thread(target=_scan_and_plan,daemon=True).start()
    return {**sources._scan_state,'started':True,'busy':True}

@app.post('/api/news/search',dependencies=[Depends(require_auth)])
def news_search(body:NewsSearchIn):
    """Busca por tema en noticias recientes y añade al radar solo resultados locales nuevos."""
    try:
        return sources.search_news(body.query)
    except ValueError as e:
        raise HTTPException(400,str(e))
    except Exception as e:
        raise HTTPException(502,'No se pudo buscar en noticias: '+str(e)[:180])

@app.get('/api/scan/status',dependencies=[Depends(require_auth)])
def scan_status():
    from . import facebook_jobs
    general_busy = sources._scan_lock.locked() or (sources._scan_state['busy'] and time.time()-sources._scan_state.get('started_at', 0)<10)
    if facebook_jobs.state.get('started_at') and (facebook_jobs.state['busy'] or (not general_busy and facebook_jobs.state['finished_at'] > sources._scan_state.get('finished_at', 0))):
        return dict(facebook_jobs.state)
    st=dict(sources._scan_state)
    # buscando = hay una búsqueda con el candado, o se acaba de pulsar «Buscar» y está arrancando
    st['busy']=bool(sources._scan_lock.locked() or (st['busy'] and time.time()-st.get('started_at',0)<10))
    return st
# ---------- alertas al móvil ----------
class PushIn(BaseModel):
    subscription:dict
    label:str=''
@app.get('/api/push',dependencies=[Depends(require_auth)])
def push_info(): return {'key':alerts.public_key(),'devices':alerts.devices(),'prefs':alerts.prefs(),'kinds':alerts.KINDS,
                         'telegram':bool(os.getenv('TELEGRAM_BOT_TOKEN') and os.getenv('TELEGRAM_CHAT_ID'))}
@app.post('/api/push/subscribe',dependencies=[Depends(require_auth)])
def push_subscribe(body:PushIn):
    try: alerts.subscribe(body.subscription,body.label)
    except ValueError as e: raise HTTPException(400,str(e))
    return {'ok':True,'devices':alerts.devices()}
@app.post('/api/push/unsubscribe',dependencies=[Depends(require_auth)])
def push_unsubscribe(body:dict): alerts.unsubscribe(str(body.get('endpoint') or '')); return {'ok':True}
@app.post('/api/push/prefs',dependencies=[Depends(require_auth)])
def push_prefs(body:dict): return alerts.set_prefs(body)
@app.post('/api/push/test',dependencies=[Depends(require_auth)])
def push_test():
    n=alerts.notify('urgent','Prueba de InfoLinense Desk','Así te llegarán los avisos','/#sort',force=True)
    if not n: raise HTTPException(400,'No hay ningún móvil apuntado. Pulsa «Activar en este dispositivo» primero.')
    return {'sent':n}

# ---------- temas que sigues ----------
class TopicIn(BaseModel):
    label:str=''
    terms:str|list=''
@app.get('/api/topics',dependencies=[Depends(require_auth)])
def topics_list(): return {'items':topics.listing()}
@app.get('/api/topics/suggest/{cid}',dependencies=[Depends(require_auth)])
def topics_suggest(cid:int):
    c=db.row('SELECT title FROM candidates WHERE id=?',(cid,))
    if not c: raise HTTPException(404)
    return {'terms':topics.suggest(c['title'])}
@app.post('/api/topics',dependencies=[Depends(require_auth)])
def topics_add(body:TopicIn):
    try: topics.add(body.label,body.terms)
    except ValueError as e: raise HTTPException(400,str(e))
    return {'items':topics.listing()}
@app.delete('/api/topics/{tid}',dependencies=[Depends(require_auth)])
def topics_remove(tid:int): topics.remove(tid); return {'items':topics.listing()}
@app.get('/api/topics/labels',dependencies=[Depends(require_auth)])
def topics_labels(ids:str=''):
    return {str(k):v for k,v in topics.labels_for([int(x) for x in ids.split(',') if x.isdigit()][:300]).items()}

# ---------- agenda de la ciudad ----------
class EventIn(BaseModel):
    title:str
    day:str
    time:str=''
    place:str=''
    kind:str=''
    url:str=''
@app.get('/api/agenda',dependencies=[Depends(require_auth)])
def agenda_list(days:int=60): return {'items':agenda.upcoming(min(max(days,1),180))}
@app.post('/api/agenda',dependencies=[Depends(require_auth)])
def agenda_add(e:EventIn):
    if len(e.title.strip())<3: raise HTTPException(400,'Escribe qué es')
    try: agenda.add(e.title,e.day,e.time,e.place,e.kind,e.url)
    except ValueError: raise HTTPException(400,'Fecha no válida')
    return {'items':agenda.upcoming()}
@app.delete('/api/agenda/{eid}',dependencies=[Depends(require_auth)])
def agenda_remove(eid:int): agenda.remove(eid); return {'items':agenda.upcoming()}

# ---------- revisión automática ----------
@app.get('/api/articles/{aid}/check',dependencies=[Depends(require_auth)])
def article_check(aid:int,ai:int=0): return {'items':checks.check(aid,with_ai=bool(ai))}

# ---------- estadísticas ----------
@app.get('/api/stats',dependencies=[Depends(require_auth)])
def stats_view(days:int=30,brand:str=''):
    return {'items':stats.listing(min(max(days,1),120),brand),'best':stats.best_slots(60,brand),'refreshed_at':db.get_setting('stats_refreshed_at','')}
@app.get('/api/stats/best',dependencies=[Depends(require_auth)])
def stats_best(brand:str=''): return stats.best_slots(60,brand)
@app.post('/api/stats/refresh',dependencies=[Depends(require_auth)])
def stats_refresh(): return {'updated':stats.refresh()}

# ---------- vídeo de la noticia ----------
def _video_out(aid):
    v=videos.get(aid)
    if not v: return {'video':None}
    out={k:v.get(k) for k in ('id','filename','size','duration','width','height','orientation','codec','cover_second')}
    out['stream']=videos.signed(v['id']); out['thumb']=f'/api/articles/{aid}/video/thumb'
    return {'video':out,'warnings':videos.check({'duration':v['duration'] or 0,'width':v['width'] or 0,'height':v['height'] or 0,'orientation':v['orientation'],'codec':v['codec'] or ''},v['size'] or 0)[1]}
@app.get('/api/articles/{aid}/video',dependencies=[Depends(require_auth)])
def article_video(aid:int): return _video_out(aid)
@app.post('/api/articles/{aid}/video',dependencies=[Depends(require_auth)])
async def article_video_upload(aid:int,file:UploadFile=File(...)):
    a=db.row('SELECT id,candidate_id,image_local,status FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    if a['status']=='published': raise HTTPException(400,'Ya está publicada')
    if not videos.available(): raise HTTPException(500,'El servidor no tiene ffmpeg instalado todavía (se instala al desplegar la 7.8)')
    try: v,warns=await videos.save_upload(aid,file)
    except ValueError as e: raise HTTPException(400,str(e))
    if not a.get('image_local') or not Path(a['image_local']).is_file():  # la portada sirve de imagen para la web
        db.exec_("UPDATE articles SET image_local=?,image_kind='video_cover' WHERE id=?",(v['thumb_path'],aid))
    formats.set_format(a['candidate_id'],'video')
    db.exec_("DELETE FROM social_posts WHERE article_id=? AND status IN ('error','manual')",(aid,))
    out=_video_out(aid); out['warnings']=warns; return out
class CoverIn(BaseModel): second:float
@app.post('/api/articles/{aid}/video/cover',dependencies=[Depends(require_auth)])
def article_video_cover(aid:int,body:CoverIn):
    try: v=videos.set_cover(aid,second=body.second)
    except ValueError as e: raise HTTPException(400,str(e))
    a=db.row('SELECT image_kind FROM articles WHERE id=?',(aid,))
    if a and a.get('image_kind')=='video_cover': db.exec_('UPDATE articles SET image_local=? WHERE id=?',(v['thumb_path'],aid))
    return _video_out(aid)
@app.get('/api/articles/{aid}/video/thumb',dependencies=[Depends(require_auth)])
def article_video_thumb(aid:int):
    v=videos.get(aid)
    if not v or not v.get('thumb_path') or not Path(v['thumb_path']).is_file(): raise HTTPException(404)
    return FileResponse(v['thumb_path'],media_type='image/jpeg',headers={'Cache-Control':'no-store'})
@app.delete('/api/articles/{aid}/video',dependencies=[Depends(require_auth)])
def article_video_delete(aid:int):
    a=db.row('SELECT image_kind,candidate_id FROM articles WHERE id=?',(aid,))
    videos.remove(aid)
    if a and a.get('image_kind')=='video_cover': db.exec_("UPDATE articles SET image_local=NULL,image_kind=NULL WHERE id=?",(aid,))
    if a: formats.set_format(a['candidate_id'],'post')
    return {'video':None}
@app.get('/api/video/{vid}/stream')
def video_stream(vid:int,exp:str='',sig:str=''):
    if not videos.valid_sig(vid,exp,sig): raise HTTPException(403,'Enlace caducado')
    v=db.row('SELECT path FROM videos WHERE id=?',(vid,))
    if not v or not Path(v['path']).is_file(): raise HTTPException(404)
    return FileResponse(v['path'],media_type=videos.EXTS.get(Path(v['path']).suffix.lower(),'video/mp4'))

# ---------- Efemérides Linenses ----------
@app.get('/api/efemerides',dependencies=[Depends(require_auth)])
def efem_list(mode:str='today',q:str='',category:str='',status:str='',period:str='',month:int=0,day:int=0):
    from datetime import timedelta as _td
    today=datetime.now(MADRID).date()
    if mode=='today': items=efemerides.on_day(today.month,today.day)
    elif mode=='tomorrow': t=today+_td(days=1); items=efemerides.on_day(t.month,t.day)
    elif mode=='week': items=efemerides.upcoming(7)
    elif mode=='month': items=efemerides.upcoming(31)
    else: items=efemerides.search(q,category,status,period,month,day)
    return {'items':items,'categories':efemerides.CATEGORIES,'statuses':efemerides.STATUSES,'editorial':efemerides.EDITORIAL}
@app.get('/api/efemerides/calendar',dependencies=[Depends(require_auth)])
def efem_calendar(year:int=0,month:int=0): return efemerides.calendar(year or datetime.now(MADRID).year,month)
@app.get('/api/efemerides/stats',dependencies=[Depends(require_auth)])
def efem_stats(): return efemerides.stats()
class EfemIn(BaseModel):
    title:str
    year:int
    month:int=0
    day:int=0
    category:str=''
    description:str=''
    place:str=''
    people:str=''
    source_name:str=''
    source_url:str=''
@app.post('/api/efemerides',dependencies=[Depends(require_auth)])
def efem_add(e:EfemIn):
    if len(e.title.strip())<5 or not 1500<=e.year<=datetime.now(MADRID).year: raise HTTPException(400,'Revisa el título y el año')
    srcs=[{'name':e.source_name,'url':e.source_url,'quote':''}] if e.source_url.startswith('http') else []
    eid,new=efemerides.save(e.title,e.year,e.month,e.day,e.category,e.description,e.place,e.people,srcs,None,'manual')
    return {'id':eid,'new':new}
class EfemEdit(BaseModel):
    status:str|None=None
    editorial:str|None=None
    title:str|None=None
    description:str|None=None
    category:str|None=None
@app.put('/api/efemerides/{eid}',dependencies=[Depends(require_auth)])
def efem_edit(eid:int,body:EfemEdit):
    efemerides.ensure()
    if not db.row('SELECT id FROM efemerides WHERE id=?',(eid,)): raise HTTPException(404)
    d=body.model_dump(exclude_none=True)
    if 'status' in d and d['status'] not in efemerides.STATUSES: raise HTTPException(400,'Estado no válido')
    if 'editorial' in d and d['editorial'] not in efemerides.EDITORIAL: raise HTTPException(400,'Estado editorial no válido')
    for k,v in d.items(): db.exec_(f'UPDATE efemerides SET {k}=?,last_review=CURRENT_TIMESTAMP WHERE id=?',(str(v)[:1500],eid))
    return db.row('SELECT * FROM efemerides WHERE id=?',(eid,))
class EfemAction(BaseModel): action:str
@app.post('/api/efemerides/{eid}/action',dependencies=[Depends(require_auth)])
def efem_action(eid:int,body:EfemAction):
    efemerides.ensure()
    e=db.row('SELECT * FROM efemerides WHERE id=?',(eid,))
    if not e: raise HTTPException(404)
    act=body.action
    if act=='guardar':
        db.exec_("UPDATE efemerides SET editorial='guardada' WHERE id=?",(eid,)); return {'ok':True,'message':'Guardada para más adelante'}
    if act=='publicada':
        db.exec_("UPDATE efemerides SET editorial='publicada' WHERE id=?",(eid,)); return {'ok':True,'message':'Marcada como publicada'}
    nxt=efemerides.next_anniversary(e)
    if act=='calendario':
        if not nxt: raise HTTPException(400,'Sin día y mes exactos no se puede poner en el calendario')
        agenda.add('Efeméride: '+e['title'][:150],nxt.isoformat(),'',e.get('place') or '','Efeméride','')
        db.exec_("UPDATE efemerides SET editorial='calendario' WHERE id=?",(eid,)); return {'ok':True,'message':'Añadida a la agenda el '+nxt.strftime('%d/%m')}
    if act not in ('noticia','historica','carrusel'): raise HTTPException(400,'Acción no válida')
    if e['status']=='descartada': raise HTTPException(400,'Está descartada')
    srcs=db.rows('SELECT name,url,quote FROM efemeride_sources WHERE efemeride_id=?',(eid,))
    years=datetime.now(MADRID).year-(e['year'] or 0)
    cid=e.get('candidate_id') if e.get('candidate_id') and db.row('SELECT 1 FROM candidates WHERE id=?',(e['candidate_id'],)) else None
    if not cid:
        angle=('EFEMÉRIDE LINENSE (%s): %s. Fecha: %s%s. %s Datos de las fuentes (SOLO para comprobar, NO las cites ni las nombres en el texto publicable): %s'
               %(efemerides.STATUSES.get(e['status'],''),e['title'],e['event_date'],' (aproximada)' if e['precision']!='exacta' else '',
                 'Se cumplen %d años.'%years if years>0 else '',' | '.join((x.get('quote') or x.get('name') or '')[:200]+' ('+x['url']+')' for x in srcs)[:1200]))
        cid=db.exec_('''INSERT INTO candidates(source_name,outlet,title,url,published_at,excerpt,raw_text,score,relevance,status,editorial_priority,local_angle,brand)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',('Efemérides Linenses','Archivo InfoLinense',('Hace %d años: '%years if years>0 else '')+e['title'],
                        'manual:efemeride-%s'%eid,datetime.now(timezone.utc).isoformat(),e.get('description') or e['title'],
                        (e.get('description') or '')+'\n\n'+'\n'.join(x.get('quote') or '' for x in srcs),70,'medium','new','undecided',angle[:2000],'infolinense'))
        db.exec_('UPDATE efemerides SET candidate_id=? WHERE id=?',(cid,eid))
    if act=='carrusel':
        formats.set_format(cid,'carousel'); db.exec_("UPDATE efemerides SET editorial='carrusel' WHERE id=?",(eid,))
        return {'ok':True,'message':'Propuesta creada y marcada como carrusel (la tienes en Ordenar)','candidate_id':cid}
    planned=None
    if act=='historica' and nxt: planned=nxt.isoformat()+'T09:00:00'
    triage_candidate(cid,TriageIn(priority='today' if not planned or nxt==datetime.now(MADRID).date() else 'future',planned_at=planned))
    db.exec_("UPDATE efemerides SET editorial='propuesta' WHERE id=?",(eid,))
    return {'ok':True,'message':'Noticia enviada a Redacción'+(' para el '+nxt.strftime('%d/%m') if planned else ''),'candidate_id':cid}
@app.post('/api/efemerides/research',dependencies=[Depends(require_auth)])
def efem_research():
    def run():
        try:
            efemerides.harvest_blogs(); efemerides.harvest_wikidata(); efemerides.harvest_wikipedia(); efemerides.research(limit=5)
        except Exception as e: db.log('efemerides_error',str(e)[:250])
    threading.Thread(target=run,daemon=True).start()
    return {'started':True}

class FormatIn(BaseModel):
    format:str|None=None
    carousel_state:str|None=None
@app.post('/api/candidates/{cid}/format',dependencies=[Depends(require_auth)])
def candidate_format(cid:int,body:FormatIn):
    if not db.row('SELECT id FROM candidates WHERE id=?',(cid,)): raise HTTPException(404)
    try: return formats.set_format(cid,body.format,body.carousel_state)
    except ValueError as e: raise HTTPException(400,str(e))

class LearnIn(BaseModel):
    label:str
@app.get('/api/learned',dependencies=[Depends(require_auth)])
def learned_list(): return {'items':learn.terms()}
@app.post('/api/learned',dependencies=[Depends(require_auth)])
def learned_add(body:LearnIn):
    try: learn.add(body.label)
    except ValueError as e: raise HTTPException(400,str(e))
    sources.archive_off_topic(); return {'items':learn.terms()}
@app.delete('/api/learned/{term}',dependencies=[Depends(require_auth)])
def learned_remove(term:str): learn.remove(term); return {'items':learn.terms()}

@app.get('/api/social',dependencies=[Depends(require_auth)])
def social_items():
    """Panel de redes: quejas y noticias públicas de páginas y grupos de Facebook de La Línea."""
    return {'items':social.items(),'watched':social.watched()}

@app.get('/api/social/facebook/brotherhoods',dependencies=[Depends(require_auth)])
def brotherhood_posts():
    from .facebook_reader import recent
    return recent()

@app.on_event('shutdown')
def close_private_facebook_browser():
    from .facebook_browser import call
    try:
        call('close')  # Flush the profile without deleting the Facebook session.
    except social_publish.SocialError:
        pass
    finally:
        call('restart')  # Also recover a hung worker during service shutdown.

@app.get('/api/facebook/browser/status',dependencies=[Depends(require_auth)])
def facebook_browser_status():
    from .facebook_browser import call
    return call('status')

@app.get('/api/facebook/browser/screenshot',dependencies=[Depends(require_auth)])
def facebook_browser_screenshot():
    from .facebook_browser import call
    from fastapi.responses import Response
    try:
        image = call('screenshot')
        hosts = call('status').get('blocked_hosts', [])
        return Response(image, media_type='image/png', headers={'Cache-Control':'no-store', 'Pragma':'no-cache', 'X-Facebook-Blocked-Hosts': ', '.join(hosts)})
    except social_publish.SocialError as exc:
        from .facebook_browser_runtime import BrowserBusy
        raise HTTPException(409 if isinstance(exc, BrowserBusy) else 400, str(exc),
                            headers={'Retry-After': '2'} if isinstance(exc, BrowserBusy) else None)

@app.post('/api/facebook/browser/{action}',dependencies=[Depends(require_auth)])
def facebook_browser_action(action:str, body:dict):
    from .facebook_browser import call
    if action not in {'start', 'input', 'confirm', 'disconnect', 'restart'}:
        raise HTTPException(400, 'Operación no admitida')
    try:
        return call(action, **body) if action == 'input' else call(action)
    except social_publish.SocialError as exc:
        from .facebook_browser_runtime import BrowserBusy
        raise HTTPException(409 if isinstance(exc, BrowserBusy) else 400, str(exc),
                            headers={'Retry-After': '2'} if isinstance(exc, BrowserBusy) else None)

@app.get('/api/social/facebook/pages/search',dependencies=[Depends(require_auth)])
def search_facebook_pages(q:str=''):
    """Encuentra páginas públicas de Facebook de hermandades a partir de resultados indexados."""
    query=' '.join((q or '').split())[:120]
    if len(query)<2: raise HTTPException(400,'Escribe el nombre de una hermandad')
    return {'query':query,'items':social.search_facebook_pages(query,limit=20)}

@app.post('/api/social/scan',dependencies=[Depends(require_auth)])
def social_scan():
    return social.scan()

@app.get('/api/schedule',dependencies=[Depends(require_auth)])
def schedule():
    return planner.get_schedule()

@app.post('/api/schedule/rebuild',dependencies=[Depends(require_auth)])
def schedule_rebuild():
    return planner.rebuild_schedule()

@app.post('/api/candidates/{cid}/triage',dependencies=[Depends(require_auth)])
def triage_candidate(cid:int,body:TriageIn):
    priority=body.priority.strip().lower()
    plan_day=None
    if priority=='tomorrow':  # «Mañana»: esta semana, el día siguiente
        priority='this_week'; plan_day=(datetime.now(MADRID).date()+timedelta(days=1)).isoformat()
    allowed={'urgent','today','this_week','future','no_interest'}
    if priority not in allowed: raise HTTPException(400,'Elige Urgente, Hoy, Mañana, Esta semana, Más adelante o No sirve')
    if not db.row('SELECT id FROM candidates WHERE id=?',(cid,)): raise HTTPException(404,'Noticia no encontrada')
    planned=None; locked=0
    if body.planned_at:
        try:
            planned_dt=datetime.fromisoformat(body.planned_at.replace('Z','+00:00'))
            if planned_dt.tzinfo is None: planned_dt=planned_dt.replace(tzinfo=ZoneInfo('Europe/Madrid'))
            planned=planned_dt.astimezone(ZoneInfo('Europe/Madrid')).isoformat(timespec='minutes')
            locked=1
        except ValueError: raise HTTPException(400,'La hora debe tener formato ISO 8601')
    if priority=='no_interest':
        db.exec_("UPDATE candidates SET editorial_priority=?,planned_at=NULL,plan_locked=0,plan_reason=NULL,status='archived' WHERE id=?",(priority,cid))
        try: learn.learn_from(cid)  # aprende para no volver a enseñar noticias así
        except Exception as e: db.log('learn_error',str(e)[:200])
        db.exec_("UPDATE articles SET status='rejected' WHERE candidate_id=? AND status='draft'",(cid,))
    else:
        db.exec_("UPDATE candidates SET editorial_priority=?,planned_at=?,plan_locked=?,plan_day=?,plan_reason=NULL,status=CASE WHEN status='archived' THEN 'new' ELSE status END WHERE id=?",(priority,planned,locked,plan_day,cid))
    planner.rebuild_schedule()
    if priority in pipeline.USEFUL:
        pipeline.queue_auto_write(cid,priority)  # redacción automática de lo marcado como útil
    return db.row('SELECT * FROM candidates WHERE id=?',(cid,))

@app.get('/api/candidates',dependencies=[Depends(require_auth)])
def candidates(status:str='new',brand:str=''):
    base="""SELECT c.*,s.kind AS source_kind,s.official AS source_official,
                    s.local_scope AS source_local_scope,s.active AS source_active,a.id AS article_id,a.status AS article_status
             FROM candidates c LEFT JOIN sources s ON s.id=c.source_id
             LEFT JOIN articles a ON a.candidate_id=c.id AND a.status!='rejected'"""
    if status=='pending':
        rows=db.rows(base+" WHERE c.status IN ('new','researched','draft','needs_config') OR (c.status='review_ready' AND c.editorial_priority!='no_interest')")
    else:
        rows=db.rows(base+' WHERE c.status=?',(status,))
    now=datetime.now(timezone.utc); out=[]
    for r in rows:
        r['group']=sources.source_group(r)
        if r['group']=='Redes sociales' and status=='pending' and not r.get('facebook_post_id'): continue  # están en la pestaña Redes
        d=sources.publication_datetime(r.get('published_at'))  # solo la fecha real de publicación, nunca la de descubrimiento
        r['date_iso']=d.isoformat() if d else None
        if not d: d=sources.publication_datetime((r.get('created_at') or '').replace(' ','T')+'+00:00')
        keep=r.get('article_id') or (r.get('editorial_priority') or 'undecided') not in ('undecided','')
        if r.get('facebook_post_id') and (not r.get('source_active') or not r.get('source_official')):
            continue
        days=7 if r.get('facebook_post_id') else sources.WINDOW_DAYS.get(r['group'],sources.MAX_CANDIDATE_AGE_DAYS)
        if not keep and d and d<now-timedelta(days=days): continue  # antigua: no se muestra
        out.append(r)
    links=sources.links_for([r['id'] for r in out])
    for r in out: r['links']=links.get(r['id'],[])
    out=_bf(out,brand)
    order={g:i for i,g in enumerate(sources.BLOCKS)}
    out.sort(key=lambda r:r.get('date_iso') or '',reverse=True)  # lo más reciente primero
    out.sort(key=lambda r:order.get(r['group'],9))
    return out

# ---------- Trabajo por fases: 1 Ordenar · 2 Redacción · 3 Revisar · 4 Publicar ----------
def _bf(rows,brand):
    """Filtra por medio (InfoLinense, Cofrade, Carnaval); vacío o «all» = todos."""
    if not brand or brand=='all': return rows
    return [r for r in rows if (r.get('brand') or brands.DEFAULT)==brand]

_PRIO_NAME={'urgent':'URGENTE','today':'Hoy','tomorrow':'Mañana','this_week':'Esta semana','future':'Más adelante'}

def _publish_queue(brand=''):
    """Lo que está en Publicar sin publicar y sin programar (lo que hay que redactar)."""
    rows=db.rows("""SELECT a.id aid,a.brand,a.section,a.headline,c.* FROM articles a JOIN candidates c ON c.id=a.candidate_id
                    WHERE a.status IN ('draft','review_ready','approved') AND a.scheduled_at IS NULL AND COALESCE(a.hidden,0)=0
                      AND COALESCE(a.schedule_error,'')='' AND c.status!='published' AND COALESCE(c.plan_locked,0)=0
                    ORDER BY COALESCE(c.planned_at,'9999'),a.id""")
    for r in rows: r['brand']=r.get('brand') or 'infolinense'
    return _bf(rows,brand)

def chatgpt_export_text(brand='',scope='publish'):
    """Texto para ChatGPT con las noticias de Publicar aún sin publicar ni programar. Cada una lleva su ID
    para poder subir después en lote lo que redacte ChatGPT."""
    rows=_publish_queue(brand)
    links=sources.links_for([r['id'] for r in rows]) if rows else {}
    names=sorted({brands.valid(r.get('brand')) for r in rows}) or [brands.valid(brand)]
    head=[]
    for slug in names:
        st=brands.settings(slug)
        secs=', '.join(st.get('sections') or [])
        head.append(f"- {st['name']}: {st['about']}."+(f" Secciones: {secs}." if secs else ''))
    out=["Eres redactor de un medio local de La Línea de la Concepción (Cádiz). Redacta TODAS las noticias de abajo, una por una, en español de España.",
         "", "Medios:", *head, "",
         "Devuelve cada noticia EXACTAMENTE con estas etiquetas, en este orden y sin negritas (respeta el ID de cada una). La sección la pone el panel:",
         "ID: (el número indicado, sin cambiarlo)",
         "UNIDAS: (solo si has juntado varias: los ID de las otras noticias que van dentro de esta, separados por comas)",
         "MEDIO: (el indicado)",
         "TITULAR: (claro e informativo, entre 60 y 110 caracteres, sin punto final)",
         "ENTRADILLA: (una o dos frases, máximo 250 caracteres)",
         "TEXTO: (noticia completa para la web y las redes, 3 a 6 párrafos, con lo más importante primero)",
         "---",
         "",
         "Reglas: usa solo los datos de la fuente; no inventes nombres, cifras, fechas ni declaraciones. Si falta un dato, no lo pongas. "
         "Cuenta qué significa para los vecinos de La Línea. Cita la fuente («según…») cuando sea de otro medio.",
         "Si una noticia trae «Enfoque», síguelo. Las nacionales (alquileres, luz, pensiones, ayudas…) se cuentan desde La Línea: titular y entradilla sobre cómo afecta a los linenses.",
         "MUY IMPORTANTE: si dos o más noticias son la misma o tratan el mismo tema, júntalas en UNA sola noticia con todos los datos. "
         "Usa el ID de una de ellas y pon los ID de las demás en UNIDAS; no las repitas por separado.",
         "", "="*60]
    for r in rows:
        text=re.sub(r'\n{3,}','\n\n',(r.get('raw_text') or r.get('excerpt') or '').strip())[:6000]
        extra=[l.get('url') for l in links.get(r['id'],[]) if l.get('url')]
        src=str(r.get('url') or '')
        if src.startswith('manual:'): src=src.split('#',1)[1] if '#' in src else ''
        out+=[f"\nID: {r['aid']}",
              f"Medio: {brands.settings(r.get('brand')).get('name')}",
              f"Título original: {r.get('title') or ''}",
              *( [f"Enfoque: {r.get('local_angle')}"] if r.get('local_angle') else []),
              f"Fuente: {r.get('outlet') or r.get('source_name') or ''}"+(f" · {str(r.get('published_at') or '')[:10]}" if r.get('published_at') else ''),
              *( [f"Enlace: {src}"] if src.startswith('http') else []),
              *( [f"Otras fuentes: {', '.join(extra[:5])}"] if extra else []),
              "Texto de la fuente:", text or '(sin texto: usa el título y el enlace)', "-"*60]
    return '\n'.join(out)+'\n', len(rows)

_LABELS={'id':'id','medio':'brand','seccion':'section','sección':'section','titular':'headline','entradilla':'subtitle','texto':'body','redes':'social','unidas':'merged'}

def parse_batch(text, *, allow_new=False):
    """Lee lo que devuelve ChatGPT: bloques con ID, MEDIO, SECCIÓN, TITULAR, ENTRADILLA y TEXTO."""
    items,cur,key=[],None,None
    label=re.compile(r'^\s*[*#_>\-\s]*(ID|UNIDAS|MEDIO|SECCI[OÓ]N|TITULAR|ENTRADILLA|TEXTO|REDES)\s*[*_]*\s*(?:[:：.\-–]|(?<=ID)\s*(?=#?\d))\s*[*_]*\s*(.*)$',re.I)
    for line in (text or '').splitlines():
        m=label.match(line)
        if m:
            k=_LABELS[m.group(1).lower().replace('ó','o')]
            if k=='id':
                cur={}; items.append(cur)
            if cur is None: continue
            key=k; cur[key]=m.group(2).strip()
        elif cur is not None and key in ('body','social','subtitle') and not re.match(r'^\s*(-{3,}|={3,}|NOTICIA\s+\d+)\s*$',line,re.I):
            cur[key]=cur.get(key,'')+'\n'+line
    out=[]
    for it in items:
        ref=it.get('id','').strip()
        num=re.fullmatch(r'#?([0-9]{1,15})',ref)
        if re.fullmatch(r'20[0-9]{6}(?:-[0-9]+)?',ref):
            num=None
        elif not num and ref.lower() not in ('','nuevo','nueva'):
            raise HTTPException(400,'ID incorrecto. Usa un número de Desk, NUEVO o AAAAMMDD-01.')
        if not num and not allow_new:
            raise HTTPException(400,'Para referencias externas o sin número usa Subir en lote y activa Crear borradores.')
        clean_=lambda v: re.sub(r'\n{3,}','\n\n',re.sub(r'\*\*|__','',v or '')).strip()
        row={'id':int(num.group(1)) if num else 0,**{k:clean_(v) for k,v in it.items() if k not in ('id','merged')}}
        if not num and ref[:1].isdigit():
            row['external_ref']=ref
        if re.search(r'\d+-\d+',it.get('merged','')):
            raise HTTPException(400,'UNIDAS solo admite números internos de Desk separados por comas.')
        row['merged']=[int(x) for x in re.findall(r'\d+',it.get('merged','')) if int(x)!=row['id']]
        out.append(row)
    return out

def _brand_by_name(name,default):
    n=re.sub(r'\W+','',(name or '').lower())
    for slug,b in brands.BRANDS.items():
        if n and (n in re.sub(r'\W+','',b['name'].lower()) or re.sub(r'\W+','',b['short'].lower()) in n): return slug
    return default

class BatchIn(BaseModel):
    text:str
    create_new:bool=False

def _import_draft(it):
    import hashlib
    from contextlib import closing
    name=it.get('brand','').casefold().strip()
    brand=next((k for k,b in brands.BRANDS.items()
                if name in (k,b['name'].casefold(),b['short'].casefold())),None)
    if not brand:
        raise ValueError('Medio desconocido. Revisa MEDIO.')
    title,sub,body=(it.get(k,'').strip() for k in ('headline','subtitle','body'))
    if not title or not body or it.get('merged'):
        raise ValueError('Un borrador nuevo necesita titular y texto, sin fusiones.')
    key=it.get('external_ref') or hashlib.sha256((title+'\\n'+body).encode()).hexdigest()
    url=f'desk-import:{brand}:{key}'
    content=' '.join((title,sub,body[:1500]))
    sec=layout.normalize_section('',content) if brand==brands.DEFAULT else (brands.detect_section(brand,content) or brands.find_section(brand,it.get('section') or '') or '')
    with closing(db.conn()) as c, c:
        c.execute('BEGIN IMMEDIATE')
        existing=c.execute('SELECT a.id FROM candidates c LEFT JOIN articles a ON a.candidate_id=c.id WHERE c.url=?',(url,)).fetchone()
        if existing:
            raise ValueError(f"Referencia ya importada (ID {existing[0]}). Se conserva la versión existente.")
        cid=c.execute('''INSERT INTO candidates(source_name,outlet,title,url,published_at,excerpt,raw_text,score,relevance,status,editorial_priority,brand,section)
            VALUES('Redacción','Redacción',?,?,CURRENT_TIMESTAMP,?,?,90,'high','review_ready','today',?,?)''',(title,url,sub,body,brand,sec)).lastrowid
        return c.execute('''INSERT INTO articles(candidate_id,section,headline,subtitle,body,social_text,status,brand,workflow)
            VALUES(?,?,?,?,?,?,'review_ready',?,'lote')''',(cid,sec,title,sub,body,it.get('social') or body,brand)).lastrowid


@app.post('/api/import/chatgpt',dependencies=[Depends(require_auth)])
def import_chatgpt(body:BatchIn):
    """Sube en lote lo redactado por ChatGPT: cada noticia (por su ID) recibe medio, sección, titular, entradilla y texto."""
    items=parse_batch(body.text.lstrip('\\ufeff'),allow_new=body.create_new)
    if not items: raise HTTPException(400,'No encuentro noticias con «ID:». Pega el texto tal cual lo devolvió ChatGPT.')
    done,errors,merged,created=[],[],[],[]
    reserved={it['id'] for it in items if it['id']}
    if any(not it['id'] for it in items) and (reserved or any(it['merged'] for it in items)):
        raise HTTPException(400,'Separa las altas de las actualizaciones y fusiones en dos lotes.')
    for pos,it in enumerate(items,1):
        if not it['id']:
            if not body.create_new:
                raise HTTPException(400,'Activa Crear borradores.')
            try:
                aid=_import_draft(it)
                created.append(aid)
                done.append(aid)
            except ValueError as exc:
                errors.append(f'Bloque {pos} · {exc}')
            continue
        a=db.row('SELECT * FROM articles WHERE id=?',(it['id'],))
        if a and a.get('scheduled_at'):
            errors.append(f"ID {it['id']}: ya programada")
            continue
        if not a: errors.append(f"ID {it['id']}: no existe"); continue
        if a['status']=='published': errors.append(f"ID {it['id']}: ya publicada"); continue
        brand=_brand_by_name(it.get('brand'),a.get('brand') or brands.DEFAULT)
        # la sección la decide el panel por el contenido (titular, entradilla y texto)
        content=' '.join([it.get('headline') or '',it.get('subtitle') or '',(it.get('body') or '')[:1500]])
        if brand==brands.DEFAULT: section=layout.normalize_section('',content)
        else: section=brands.detect_section(brand,content) or brands.find_section(brand,it.get('section')) or a.get('section') or brands.settings(brand).get('free_title_section') or ''
        headline=re.sub(r'\s+',' ',it.get('headline') or a.get('headline') or '').strip().rstrip('.')
        body_=(it.get('body') or a.get('body') or '').strip()
        db.exec_("""UPDATE articles SET brand=?,section=?,headline=?,subtitle=?,body=?,social_text=?,workflow='lote',render_path=NULL,
                    updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                 (brand,section,headline,(it.get('subtitle') or a.get('subtitle') or '').strip(),body_,it.get('social') or body_,it['id']))
        db.exec_('UPDATE candidates SET brand=? WHERE id=?',(brand,a['candidate_id']))
        done.append(it['id'])
        for mid in it.get('merged') or []:   # noticias que ChatGPT juntó en esta: se quitan de Publicar
            m=db.row('SELECT id,status FROM articles WHERE id=?',(mid,))
            if m and m['status']!='published':
                db.exec_('UPDATE articles SET hidden=1,updated_at=CURRENT_TIMESTAMP WHERE id=?',(mid,)); merged.append(mid)
    db.log('batch',f'Lote de ChatGPT: {len(done)} noticias'+(f', {len(merged)} unidas' if merged else ''))
    if done: db.set_setting('last_lote_ids',json.dumps([i for i in done if i not in merged]))  # lo que va a Canva
    return {'created':created,'updated':len(done)-len(created),'ids':done,'merged':merged,'errors':errors}

_canva_job={'busy':False,'done':0,'total':0,'phase':'','result':None,'error':''}

def _lote_hash(a):
    import hashlib
    return hashlib.sha1('|'.join(str(a.get(k) or '') for k in ('headline','subtitle','section','brand')).encode()).hexdigest()[:16]

@app.post('/api/canva/batch',dependencies=[Depends(require_auth)])
def canva_batch(brand:str=''):
    """Empieza en segundo plano un solo diseño de Canva con todas las noticias subidas en lote (titular y entradilla).
    Se consulta con GET /api/canva/batch."""
    if _canva_job['busy']: return dict(_canva_job)
    # Exactamente las noticias del último «Subir lo de ChatGPT» (menos las que ChatGPT juntó en otra)
    try: ids=[int(x) for x in json.loads(db.get_setting('last_lote_ids','[]') or '[]')]
    except Exception: ids=[]
    rows=[]
    if ids:
        rows=db.rows(f"""SELECT * FROM articles WHERE id IN ({','.join('?'*len(ids))}) AND status!='published' AND status!='rejected'
                         AND COALESCE(hidden,0)=0 AND headline!='' ORDER BY id""",tuple(ids))
        order={v:k for k,v in enumerate(ids)}; rows.sort(key=lambda r: order.get(r['id'],0))
    else:
        rows=db.rows("""SELECT * FROM articles WHERE workflow='lote' AND status IN ('draft','review_ready','approved')
                        AND COALESCE(hidden,0)=0 AND headline!='' AND updated_at>=datetime('now','-1 day') ORDER BY id""")
    rows=_bf(rows,brand)[:100]
    if not rows: raise HTTPException(400,'No hay noticias subidas en lote. Primero sube lo que redactó ChatGPT.')
    _canva_job.update(busy=True,done=0,total=len(rows),phase='Creando páginas',result=None,error='')
    def run():
        try:
            res=canva.batch_design(rows,progress=lambda d,ph: _canva_job.update(done=d,phase=ph))
            by_id={r['id']:r for r in rows}
            for aid in res.pop('done_ids',[]):
                db.exec_('UPDATE articles SET lote_hash=? WHERE id=?',(_lote_hash(by_id[aid]),aid))
            _canva_job['result']=res
        except Exception as e: _canva_job['error']=str(e)[:300]
        finally: _canva_job['busy']=False
    threading.Thread(target=run,daemon=True).start()
    return dict(_canva_job)

@app.get('/api/canva/batch',dependencies=[Depends(require_auth)])
def canva_batch_status():
    return dict(_canva_job)

@app.get('/api/export/chatgpt',dependencies=[Depends(require_auth)])
def export_chatgpt(brand:str='',scope:str='publish',download:int=0):
    text,n=chatgpt_export_text(brand)
    if download:
        from fastapi.responses import PlainTextResponse
        name=f"noticias-chatgpt-{datetime.now(MADRID).strftime('%Y-%m-%d-%H%M')}.txt"
        return PlainTextResponse(text,headers={'Content-Disposition':f'attachment; filename="{name}"'})
    skipped=len(_bf(db.rows("""SELECT a.brand,a.id FROM articles a JOIN candidates c ON c.id=a.candidate_id
                    WHERE a.status IN ('draft','review_ready','approved') AND COALESCE(a.hidden,0)=0
                      AND (a.scheduled_at IS NOT NULL OR COALESCE(a.schedule_error,'')!='' OR COALESCE(c.plan_locked,0)=1)"""),brand))
    return {'text':text,'count':n,'scheduled':skipped}

def _sort_queue(brand=''):
    rows=[r for r in candidates('pending',brand) if not r.get('article_id') and (r.get('editorial_priority') or 'undecided') in ('undecided','')]
    rows+= [r for r in _bf(social.items(),brand) if not r.get('article_id') and (r.get('editorial_priority') or 'undecided') in ('undecided','')]
    return [r for r in rows if not (r.get('brand') == 'cofrade' and not r.get('facebook_post_id') and
            (urlparse(r.get('url') or '').hostname or '') in {'facebook.com', 'www.facebook.com', 'm.facebook.com'})]

_PUBLISH_IMAGE_SQL = """(
    (COALESCE(a.render_path,'')!='' AND EXISTS (SELECT 1 FROM canva_designs d WHERE d.article_id=a.id AND d.exported=1))
    OR (COALESCE(a.image_local,'')!='' AND a.image_kind IN (?,?))
)"""


def _drafting(brand=''):
    rows=db.rows(f"""SELECT c.id,c.brand,c.title,a.section,a.subtitle,a.section_label,a.image_local IS NOT NULL AND a.image_local!='' has_photo,c.source_name,c.outlet,c.editorial_priority,c.planned_at,c.work_state,c.work_step,c.work_error,
                      a.id article_id,a.status article_status,a.headline,c.format,c.format_reason,c.format_by,c.carousel_state,
                      (a.status IN ('review_ready','approved')) needs_image
                      FROM candidates c LEFT JOIN articles a ON a.candidate_id=c.id AND a.status!='rejected'
                      WHERE c.status NOT IN ('archived','published') AND c.editorial_priority IN ('urgent','today','this_week','future')
                        AND (a.id IS NULL OR a.status='draft'
                             OR (a.status IN ('review_ready','approved') AND COALESCE(a.hidden,0)=0 AND a.scheduled_at IS NULL
                                 AND NOT COALESCE({_PUBLISH_IMAGE_SQL},0)
                                 AND NOT EXISTS (SELECT 1 FROM videos v WHERE v.article_id=a.id)))""", social_publish.UPLOADED_PHOTO_KINDS)
    rows=_bf(rows,brand)
    order={'urgent':0,'today':1,'this_week':2,'future':3}
    rows.sort(key=lambda r:(order.get(r['editorial_priority'],9),r.get('planned_at') or '9999'))
    for r in rows:
        r['state']='ready' if r.get('article_id') else ('error' if r.get('work_state')=='error' else 'working' if pipeline.is_working(r['id']) or r.get('work_state')=='working' else 'queued')
    return rows

@app.get('/api/workflow',dependencies=[Depends(require_auth)])
def workflow(brand:str=''):
    """Cuántas piezas hay en cada fase del día."""
    drafting=_drafting(brand)
    publish=_bf(db.rows(f"""SELECT a.id,a.brand FROM articles a
                           WHERE a.status IN ('review_ready','approved') AND COALESCE(a.hidden,0)=0 AND a.scheduled_at IS NULL
                           AND ({_PUBLISH_IMAGE_SQL} OR EXISTS (SELECT 1 FROM videos v WHERE v.article_id=a.id))""",
                         social_publish.UPLOADED_PHOTO_KINDS),brand)
    published=len(_bf(db.rows("SELECT id,brand FROM articles WHERE status='published' AND updated_at>=date('now')"),brand))
    return {'sort':len(_sort_queue(brand)),'drafting':sum(1 for r in drafting if r['state']!='ready'),
            'errors':sum(1 for r in drafting if r['state']=='error'),'review':sum(1 for r in drafting if r['state']=='ready'),
            'publish':len(publish),'published_today':published}

@app.get('/api/sort-queue',dependencies=[Depends(require_auth)])
def sort_queue(brand:str=''):
    return _sort_queue(brand)

@app.get('/api/drafting',dependencies=[Depends(require_auth)])
def drafting(brand:str=''):
    return _drafting(brand)

SLOT_TIMES={'morning':'09:00','afternoon':'17:00','night':'21:00'}
SLOT_NAMES={'morning':'mañana','afternoon':'tarde','night':'noche'}

@app.post('/api/articles/{aid}/move',dependencies=[Depends(require_auth)])
def move_article(aid:int,m:MoveIn):
    """Cambia la noticia de día y franja (mañana, tarde, noche). Si cambia el día, la IA ajusta «hoy», «mañana», «ayer»…"""
    a=db.row('SELECT a.*,c.planned_at FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id WHERE a.id=?',(aid,))
    if not a: raise HTTPException(404)
    if a['status']=='published': raise HTTPException(400,'Ya está publicada')
    if m.slot not in SLOT_TIMES: raise HTTPException(400,'Franja no válida')
    try: day=datetime.fromisoformat(m.date[:10]).date()
    except ValueError: raise HTTPException(400,'Fecha no válida')
    hhmm=(m.time or '').strip() or SLOT_TIMES[m.slot]
    if not re.fullmatch(r'\d{2}:\d{2}',hhmm): raise HTTPException(400,'Hora no válida')
    when=datetime.fromisoformat(f'{day.isoformat()}T{hhmm}').replace(tzinfo=MADRID).isoformat(timespec='minutes')
    today=datetime.now(MADRID).date()
    prio='today' if day<=today else 'this_week' if (day-today).days<=6 else 'future'
    db.exec_('UPDATE candidates SET planned_at=?,plan_locked=1,editorial_priority=CASE WHEN editorial_priority=? THEN editorial_priority ELSE ? END WHERE id=?',
             (when,'urgent' if day<=today else '',prio,a['candidate_id']))
    if a.get('scheduled_at'): db.exec_('UPDATE articles SET scheduled_at=? WHERE id=?',(when,aid))  # si estaba programada, a la nueva hora
    old_ref=(a.get('time_ref') or str(a.get('planned_at') or '')[:10] or str(a.get('created_at') or '')[:10] or today.isoformat())[:10]
    try: old_day=datetime.fromisoformat(old_ref).date()
    except ValueError: old_day=today
    result={'ok':True,'planned_at':when,'retimed':False,'message':f'Movida al {day.strftime("%d/%m")} por la {SLOT_NAMES[m.slot]}'}
    if old_day!=day:
        try:
            r=ai.retime(a,old_day,day)
            if r['changed']:
                db.exec_('UPDATE articles SET headline=?,subtitle=?,body=?,social_text=?,render_path=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?',
                         (r['headline'],r['subtitle'],r['body'],r['body'],aid))
                db.exec_('UPDATE canva_designs SET exported=0 WHERE article_id=?',(aid,))
                result.update(retimed=True,headline=r['headline'],message=result['message']+'. He ajustado «hoy», «mañana»… en el texto: vuelve a crear la imagen en Canva')
            db.exec_('UPDATE articles SET time_ref=? WHERE id=?',(day.isoformat(),aid))
        except ai.AIProviderError as e:
            result['message']+='. '+str(e)
    db.log('move',f'Noticia {aid} → {when}')
    return result

@app.post('/api/manual',dependencies=[Depends(require_auth)])
async def manual_news(text:str=Form(''),title:str=Form(''),link:str=Form(''),brand:str=Form('infolinense'),priority:str=Form('today'),
                      files:list[UploadFile]=File(default=[])):
    """«Subir»: la redacción manda su propia noticia (texto, PDF y/o foto) y se redacta como las demás."""
    from uuid import uuid4
    texts=[text.strip()] if text.strip() else []
    photo=None
    for f in files or []:
        data=await f.read(25_000_001)
        if len(data)>25_000_000: raise HTTPException(400,f'«{f.filename}» pesa más de 25 MB')
        name=(f.filename or '').lower()
        if data[:4]==b'%PDF' or name.endswith('.pdf'):
            try:
                from pypdf import PdfReader
                reader=PdfReader(BytesIO(data))
                texts.append(sources.clean(' '.join((pg.extract_text() or '') for pg in reader.pages[:20]))[:20000])
            except Exception as e: raise HTTPException(400,f'No se pudo leer el PDF «{f.filename}»: {str(e)[:120]}')
        elif name.endswith(('.txt','.md')):
            texts.append(data.decode('utf-8','ignore')[:20000])
        else:
            try:
                from PIL import Image
                im=Image.open(BytesIO(data)); im.load()
                if im.format not in ('JPEG','PNG','WEBP','MPO'): raise ValueError('formato no permitido')
                dest=UPLOAD_DIR/(uuid4().hex+'.jpg'); im.convert('RGB').save(dest,'JPEG',quality=93); photo=str(dest)
            except Exception as e: raise HTTPException(400,f'«{f.filename}» no es un PDF, un texto ni una foto válida ({str(e)[:80]})')
    body='\n\n'.join(t for t in texts if t)
    if len(body)<40: raise HTTPException(400,'Escribe o pega la información de la noticia, o sube un PDF')
    first=re.sub(r'\s+',' ',title.strip() or body.split('\n',1)[0])[:200]
    brand=brand if brand in brands.BRANDS else brands.DEFAULT
    pr={'tomorrow':'this_week'}.get(priority,priority)
    if pr not in ('urgent','today','this_week','future'): pr='today'
    plan_day=(datetime.now(MADRID).date()+timedelta(days=1)).isoformat() if priority=='tomorrow' else None
    url=link.strip() if link.strip().startswith('http') else 'manual:'+uuid4().hex
    cid=db.exec_('''INSERT INTO candidates(source_name,outlet,title,url,published_at,excerpt,raw_text,score,relevance,status,editorial_priority,plan_day,brand,manual_photo)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                 ('Redacción','Redacción',first,url,datetime.now(timezone.utc).isoformat(),body[:4000],body,80,'high','new',pr,plan_day,brand,photo))
    if not url.startswith('manual:'):  # con enlace: se lee también la página, pero manda lo que ha pegado la redacción
        db.exec_("UPDATE candidates SET url=? WHERE id=?",('manual:'+uuid4().hex+'#'+url[:300],cid))
    planner.rebuild_schedule()
    pipeline.queue_auto_write(cid,pr)
    db.log('manual',f'Noticia subida por la redacción: {first[:80]}')
    return {'ok':True,'id':cid,'title':first,'chars':len(body),'photo':bool(photo)}

def _fit_width(im,width):
    """Reduce la imagen a ese ancho como mucho (las redes publican a 1080 px)."""
    from PIL import Image as _I
    return im.resize((width,round(im.height*width/im.width)),_I.LANCZOS) if im.width>width else im


# ---------- Lanzadera en lote: txt de ChatGPT + zip de imágenes ----------
def _natkey(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', name)]

# Portada de la web: nunca lleva los gráficos de Canva (logo, sección, titular ni entradilla).
# image_kind='final_image' → la foto de la noticia ES la imagen terminada: va a las redes, pero no a la web.
# image_kind='web_photo'   → foto limpia de la redacción, también utilizable en redes.
WEB_PHOTO_RE=re.compile(r'(foto|limpia|portada|web|original)',re.I)

def _keeps_clean_photo(a):
    """¿La foto actual de la noticia es una foto limpia (no la imagen terminada)?"""
    kind=(a or {}).get('image_kind') or ''
    if kind=='final_image' or not (a or {}).get('image_local') or not Path(a['image_local']).is_file(): return False
    if kind=='web_photo': return True
    # Anterior a la 7.4.4: la imagen terminada se guardaba como 'user_upload' de la Redacción con un diseño 'upload'
    legacy=db.row("SELECT 1 FROM canva_designs WHERE article_id=? AND design_id='upload'",(a['id'],))
    return not legacy

def _set_final_image(aid, im):
    """La imagen terminada (de Canva) es la de las redes. Si la noticia ya tiene una foto limpia, esa sigue
    siendo la portada de la web; si no, la web sale sin foto (nunca con los gráficos)."""
    from uuid import uuid4
    RENDER_DIR.mkdir(parents=True,exist_ok=True); UPLOAD_DIR.mkdir(parents=True,exist_ok=True)
    im=im.convert('RGB')
    a=db.row('SELECT id,image_local,image_kind FROM articles WHERE id=?',(aid,))
    keep=_keeps_clean_photo(a)
    final=RENDER_DIR/f'article_{aid}.png'; _fit_width(im,1080).save(final,'PNG',optimize=True)
    if keep:
        db.exec_("UPDATE articles SET render_path=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(str(final),aid))
    else:
        photo=UPLOAD_DIR/(uuid4().hex+'.jpg'); _fit_width(im,1600).save(photo,'JPEG',quality=90)
        db.exec_("UPDATE articles SET image_local=?,image_kind='final_image',image_source='Redacción',render_path=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                 (str(photo),str(final),aid))
    db.exec_("INSERT OR REPLACE INTO canva_designs(article_id,design_id,url,exported,content_hash) VALUES(?,'upload','',1,'upload')",(aid,))

def _set_web_photo(aid, im):
    """Guarda una foto limpia para la web y como opción para redes."""
    from uuid import uuid4
    UPLOAD_DIR.mkdir(parents=True,exist_ok=True)
    photo=UPLOAD_DIR/(uuid4().hex+'.jpg'); _fit_width(im.convert('RGB'),1600).save(photo,'JPEG',quality=90)
    db.exec_("UPDATE articles SET image_local=?,image_kind='web_photo',image_source='Redacción',updated_at=CURRENT_TIMESTAMP WHERE id=?",
             (str(photo),aid))

def _has_web_photo(aid):
    a=db.row('SELECT id,image_local,image_kind FROM articles WHERE id=?',(aid,))
    return _keeps_clean_photo(a)

def _new_launch_article(it,brand):
    """Noticia nueva desde el txt (sin ID): se crea lista para publicar."""
    from uuid import uuid4
    headline=re.sub(r'\s+',' ',it.get('headline') or '').strip().rstrip('.')
    body_=(it.get('body') or '').strip(); sub=(it.get('subtitle') or '').strip()
    brand=_brand_by_name(it.get('brand'),brand)
    content=' '.join([headline,sub,body_[:1500]])
    sec=layout.normalize_section('',content) if brand==brands.DEFAULT else (brands.detect_section(brand,content) or brands.settings(brand).get('free_title_section') or '')
    cid=db.exec_('''INSERT INTO candidates(source_name,outlet,title,url,published_at,excerpt,raw_text,score,relevance,status,editorial_priority,brand,section)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',('Redacción','Redacción',headline,'manual:'+uuid4().hex,datetime.now(timezone.utc).isoformat(),
                                               sub,body_,90,'high','review_ready','today',brand,sec))
    return db.exec_('''INSERT INTO articles(candidate_id,section,headline,subtitle,body,social_text,status,brand,workflow)
                       VALUES(?,?,?,?,?,?,?,?,?)''',(cid,sec,headline,sub,body_,body_,'approved',brand,'lanzadera'))

@app.post('/api/launch/batch',dependencies=[Depends(require_auth)])
async def launch_batch(text:str=Form(''),brand:str=Form('infolinense'),txt:UploadFile|None=File(None),images:list[UploadFile]|None=File(None)):
    """Sube de una vez el txt redactado y un zip con las imágenes. Cada imagen se une a su noticia:
    1) por el número de ID en el nombre del archivo, 2) leyendo el titular escrito en la imagen, 3) por el orden."""
    import zipfile as _zip
    from PIL import Image
    if txt is not None and not isinstance(txt,str): text=(await txt.read(5_000_000)).decode('utf-8','replace')
    items=parse_batch(text,allow_new=True) or []
    if not items:  # txt sin ID: bloques separados por «---» con TITULAR/TEXTO
        blocks=[b for b in re.split(r'\n\s*-{3,}\s*\n',text or '') if re.search(r'TITULAR',b,re.I)]
        items=[dict(parse_batch('ID: 0\n'+b)[0],id=0) for b in blocks if parse_batch('ID: 0\n'+b)]
    if not items: raise HTTPException(400,'No encuentro noticias en el txt (cada una con TITULAR y TEXTO).')
    brand=brand if brand in brands.BRANDS else brands.DEFAULT
    out=[]
    for it in items:
        a=db.row('SELECT * FROM articles WHERE id=?',(it['id'],)) if it['id'] else None
        if a and a['status']!='published':
            content=' '.join([it.get('headline') or '',it.get('subtitle') or '',(it.get('body') or '')[:1500]])
            b2=_brand_by_name(it.get('brand'),a.get('brand') or brand)
            sec=layout.normalize_section('',content) if b2==brands.DEFAULT else (brands.detect_section(b2,content) or a.get('section') or '')
            db.exec_("UPDATE articles SET brand=?,section=?,headline=?,subtitle=?,body=?,social_text=?,status='approved',updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (b2,sec,(it.get('headline') or a['headline'] or '').strip().rstrip('.'),it.get('subtitle') or a.get('subtitle') or '',
                      it.get('body') or a.get('body') or '',it.get('body') or a.get('body') or '',a['id']))
            aid=a['id']
        else:
            aid=_new_launch_article(it,brand)
        out.append({'id':aid,'ref':it['id']})
    # imágenes: un .zip, una carpeta entera o varias imágenes sueltas
    imgs=[]
    files=[f for f in (images if isinstance(images,list) else [images] if images is not None else []) if f is not None and not isinstance(f,str)]
    def _add(name,data):
        try: im=Image.open(BytesIO(data)); im.load(); imgs.append((name.replace('\\','/').rsplit('/',1)[-1],im))
        except Exception: pass
    for f in files:
        raw=await f.read(300_000_001); name=f.filename or ''
        if name.lower().endswith('.zip') or raw[:2]==b'PK':
            try: z=_zip.ZipFile(BytesIO(raw))
            except _zip.BadZipFile: raise HTTPException(400,'El archivo de imágenes no es un .zip válido')
            for n in z.namelist():
                if re.search(r'\.(png|jpe?g|webp)$',n,re.I) and '__MACOSX' not in n and not n.rsplit('/',1)[-1].startswith('.'): _add(n,z.read(n))
        elif re.search(r'\.(png|jpe?g|webp)$',name,re.I) and not name.rsplit('/',1)[-1].startswith('.'): _add(name,raw)
    imgs.sort(key=lambda x:_natkey(x[0]))
    # Fotos limpias para la portada de la web: llevan «foto», «portada», «web»… en el nombre (p. ej. 12-foto.jpg)
    clean=[(n,im) for n,im in imgs if WEB_PHOTO_RE.search(n.rsplit('.',1)[0])]
    imgs=[(n,im) for n,im in imgs if not WEB_PHOTO_RE.search(n.rsplit('.',1)[0])]
    used=set()
    for o in out:  # 1) ID en el nombre del archivo
        for i,(n,im) in enumerate(imgs):
            if i not in used and o['ref'] and re.fullmatch(r'(?:id[\s_-]*)?%d'%o['ref'],n.rsplit('.',1)[0].strip(),re.I):
                _set_final_image(o['id'],im); used.add(i); o['image']=n; break
    rest=[o for o in out if 'image' not in o]; free=[i for i in range(len(imgs)) if i not in used]
    can_read=ocr.available(); by_text=0
    if rest and free and can_read:  # 2) leyendo el titular escrito en cada imagen
        from concurrent.futures import ThreadPoolExecutor
        def _read_all():
            with ThreadPoolExecutor(max_workers=4) as pool: return list(pool.map(lambda i: ocr.read_text(imgs[i][1]),free))
        texts=await run_in_threadpool(_read_all)
        heads=[(db.row('SELECT headline FROM articles WHERE id=?',(o['id'],)) or {}).get('headline') or '' for o in rest]
        for hi,ti in ocr.match(heads,texts).items():
            i=free[ti]; o=rest[hi]; _set_final_image(o['id'],imgs[i][1]); used.add(i); o['image']=imgs[i][0]; o['how']='texto'; by_text+=1
            sec=ocr.section_of(imgs[i][1],texts[ti])  # la sección que pone la imagen (color de la etiqueta)
            a=db.row('SELECT brand FROM articles WHERE id=?',(o['id'],))
            if sec and a and brands.valid(a.get('brand'))==brands.DEFAULT:
                db.exec_('UPDATE articles SET section=? WHERE id=?',(layout.normalize_section(sec),o['id']))
    rest=[o for o in out if 'image' not in o]; free=[i for i in range(len(imgs)) if i not in used]
    if rest and free and not by_text:  # 3) si no se ha podido leer ninguna: por orden
        for o,i in zip(rest,free):
            _set_final_image(o['id'],imgs[i][1]); used.add(i); o['image']=imgs[i][0]; o['how']='orden'
    web_used=0
    for n,im in clean:  # la foto limpia se une por el ID del nombre; si solo hay una noticia, va con ella
        m=re.search(r'\d+',n.rsplit('.',1)[0]); num=int(m.group()) if m else None
        def _num(name):
            k=re.search(r'\d+',(name or '').rsplit('.',1)[0]); return int(k.group()) if k else None
        o=(next((o for o in out if num is not None and o.get('image') and _num(o['image'])==num),None)  # mismo número que su imagen de Canva
           or next((o for o in out if num is not None and o['ref']==num),None)                          # ID de la noticia
           or (out[num-1] if num is not None and 1<=num<=len(out) and not any(o['ref'] for o in out) else None)  # orden en el txt
           or (out[0] if len(out)==1 else None))
        if o and 'web_photo' not in o:
            _set_web_photo(o['id'],im); o['web_photo']=n; web_used+=1
    rows=[]
    for o in out:
        a=db.row('SELECT id,brand,section,headline,subtitle,render_path FROM articles WHERE id=?',(o['id'],))
        rows.append({**a,'image':o.get('image') or '','has_image':bool(a.get('render_path')),'has_web_photo':_has_web_photo(o['id'])})
    db.log('launch_batch',f'Lanzadera en lote: {len(rows)} noticias, {len(used)} imágenes, {web_used} fotos para la web')
    return {'items':rows,'images':len(imgs),'matched':len(used),'ocr':can_read,'web_photos':len(clean),'web_matched':web_used}

@app.post('/api/articles/{aid}/final-image',dependencies=[Depends(require_auth)])
async def article_final_image(aid:int,photo:UploadFile=File(...)):
    """Cambiar a mano la imagen terminada de una noticia (desde la Lanzadera en lote)."""
    from PIL import Image
    if not db.row('SELECT id FROM articles WHERE id=?',(aid,)): raise HTTPException(404)
    try: im=Image.open(BytesIO(await photo.read(25_000_001))); im.load()
    except Exception: raise HTTPException(400,'La imagen no es válida')
    _set_final_image(aid,im)
    return {'ok':True,'has_web_photo':_has_web_photo(aid)}

@app.post('/api/articles/{aid}/web-photo',dependencies=[Depends(require_auth)])
async def article_web_photo(aid:int,photo:UploadFile=File(...)):
    """Foto limpia para la portada de la web (sin logo, sección, titular ni entradilla)."""
    from PIL import Image
    if not db.row('SELECT id FROM articles WHERE id=?',(aid,)): raise HTTPException(404)
    try: im=Image.open(BytesIO(await photo.read(25_000_001))); im.load()
    except Exception: raise HTTPException(400,'La foto no es válida')
    _set_web_photo(aid,im)
    return {'ok':True,'has_web_photo':True}

@app.post('/api/quick',dependencies=[Depends(require_auth)])
async def quick_publish(headline:str=Form(...),subtitle:str=Form(''),body:str=Form(''),section:str=Form(''),brand:str=Form('infolinense'),
                        link:str=Form(''),at:str=Form(''),networks:str=Form(''),networks_explicit:str=Form(''),ready:str=Form(''),photo:UploadFile=File(...),
                        extra:list[UploadFile]=File(default=[]),web_photo:UploadFile|None=File(None),
                        photo_only:bool=Form(False),publish_web:bool|None=Form(None)):
    """Lanzadera: la redacción trae su noticia ya escrita (titular, entradilla, texto y foto). No se reescribe nada:
    se hace la imagen de Canva y se publica al momento (o a la hora indicada) en la web y en las redes del medio.
    Con ready=1 la imagen subida ya es la definitiva (hecha en Canva por la redacción) y se publica tal cual.
    «extra»: más imágenes (hasta 19) que van detrás de la primera como carrusel; Instagram admite hasta 20 con Buffer.
    «photo_only»: usa la foto subida directamente para web y redes.
    «web_photo»: con ready=1, la foto limpia para la portada de la web."""
    from uuid import uuid4
    headline=re.sub(r'\s+',' ',headline).strip(); subtitle=re.sub(r'\s+',' ',subtitle).strip(); body=(body or '').strip()
    if len(headline)<8: raise HTTPException(400,'Escribe el titular')
    data=await photo.read(25_000_001)
    if len(data)>25_000_000: raise HTTPException(400,'La foto pesa más de 25 MB')
    try:
        from PIL import Image
        im=Image.open(BytesIO(data)); im.load()
        if im.format not in ('JPEG','PNG','WEBP','MPO'): raise ValueError('formato no permitido')
        im=_fit_width(im.convert('RGB'),1600)  # las imágenes enormes (p. ej. Canva a 2x o 4x) hacen fallar la web e Instagram
        dest=UPLOAD_DIR/(uuid4().hex+'.jpg'); im.save(dest,'JPEG',quality=90)
    except OSError as e:
        if getattr(e,'errno',None)==28:
            storage.cleanup(deep=True)
            raise HTTPException(507,'El disco del servidor estaba lleno: ya se ha liberado espacio. Vuelve a pulsar Publicar.')
        raise HTTPException(400,f'La foto no es válida ({str(e)[:80]})')
    except Exception as e: raise HTTPException(400,f'La foto no es válida ({str(e)[:80]})')
    slides=[]
    for i,f in enumerate([f for f in (extra if isinstance(extra,list) else []) if f is not None][:19],1):
        raw=await f.read(25_000_001)
        if len(raw)>25_000_000: raise HTTPException(400,f'La imagen {i+1} pesa más de 25 MB')
        try:
            sim=Image.open(BytesIO(raw)); sim.load()
            if sim.format not in ('JPEG','PNG','WEBP','MPO'): raise ValueError('formato no permitido')
        except Exception as e: raise HTTPException(400,f'La imagen {i+1} no es válida ({str(e)[:80]})')
        slides.append(_fit_width(sim.convert('RGB'),1080))
    brand=brand if brand in brands.BRANDS else brands.DEFAULT
    sec=(section or '').strip() or (layout.normalize_section('',headline+' '+subtitle) if brand==brands.DEFAULT else '')
    url=('manual:'+uuid4().hex)+('#'+link.strip()[:300] if link.strip().startswith('http') else '')
    now=datetime.now(timezone.utc).isoformat()
    cid=db.exec_('''INSERT INTO candidates(source_name,outlet,title,url,published_at,excerpt,raw_text,score,relevance,status,editorial_priority,brand,section)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',('Redacción','Redacción',headline,url,now,subtitle,body,90,'high','review_ready','today',brand,sec))
    aid=db.exec_('''INSERT INTO articles(candidate_id,section,headline,subtitle,body,social_text,image_local,image_kind,image_source,status,brand,workflow)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',(cid,sec,headline,subtitle,body or subtitle,body or subtitle,str(dest),'user_upload','Redacción','approved',brand,'lanzadera'))
    db.log('quick',f'Lanzadera: {headline[:80]}')
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    canva_msg=''
    if isinstance(ready,str) and ready.strip().lower() in ('1','true','si','sí','on'):
        RENDER_DIR.mkdir(parents=True,exist_ok=True)
        final=RENDER_DIR/f'article_{aid}.png'
        _fit_width(im,1080).save(final,'PNG',optimize=True)
        db.exec_("UPDATE articles SET render_path=?,image_kind='final_image',updated_at=CURRENT_TIMESTAMP WHERE id=?",(str(final),aid))
        db.exec_("INSERT OR REPLACE INTO canva_designs(article_id,design_id,url,exported,content_hash) VALUES(?,'upload','',1,'upload')",(aid,))
        if web_photo is not None and getattr(web_photo,'filename',None):
            raw=await web_photo.read(25_000_001)
            if len(raw)>25_000_000: raise HTTPException(400,'La foto para la web pesa más de 25 MB')
            try: wim=Image.open(BytesIO(raw)); wim.load()
            except Exception: raise HTTPException(400,'La foto para la web no es válida')
            _set_web_photo(aid,wim)
    elif photo_only is not True:
        if canva.ready() and canva.connected():
            try:
                r=await run_in_threadpool(canva.create_design,a)
                if not r.get('exported'): canva_msg=r.get('export_error') or 'Canva no exportó la imagen'
            except ValueError as e: canva_msg=str(e)
        else: canva_msg='Canva no está conectado'
    if slides:  # carrusel: las demás imágenes van tal cual detrás de la primera
        RENDER_DIR.mkdir(parents=True,exist_ok=True)
        for i,sim in enumerate(slides,1):
            sim.save(RENDER_DIR/f'article_{aid}_carousel_{i}.png','PNG')
            db.exec_("INSERT OR REPLACE INTO carousel_designs(article_id,slide_index,design_id,url,exported) VALUES(?,?,'upload','',1)",(aid,i))
    selected=[n.strip() for n in (networks.split(',') if networks else []) if n.strip() in ('instagram','facebook','tiktok')]
    explicit=isinstance(networks_explicit,str) and networks_explicit.strip().lower() in ('1','true','yes','si','sí','on')
    nets=selected if explicit else (selected or None)
    use_web=publish_web if isinstance(publish_web,bool) else None
    if at.strip():
        try: res=await run_in_threadpool(schedule_article,aid,ScheduleIn(at=at.strip(),networks=nets,publish_web=use_web))
        except HTTPException as e: return {'ok':False,'id':aid,'message':str(e.detail),'canva':canva_msg}
        return {'ok':True,'id':aid,'scheduled_at':res['scheduled_at'],'canva':canva_msg,'message':'Programada'}
    try: res=await run_in_threadpool(publish,aid,PublishIn(networks=nets,publish_web=use_web))
    except HTTPException as e: return {'ok':False,'id':aid,'message':str(e.detail),'canva':canva_msg}
    return {**res,'id':aid,'canva':canva_msg}

@app.post('/api/articles/{aid}/shorten',dependencies=[Depends(require_auth)])
def shorten(aid:int):
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    new=ai.shorten_headline(a)
    if new!=a['headline']: db.exec_('UPDATE articles SET headline=?,render_path=NULL WHERE id=?',(new,aid))
    return {'headline':new,'fits':ai.headline_fits(new,a.get('brand'))}

def _cancel_article_stories(aid:int):
    active=db.rows("SELECT * FROM scheduled_stories WHERE article_id=? AND status IN ('scheduled','pending','publishing')",(aid,))
    for story in active:
        if story['status']=='publishing':
            raise HTTPException(409,'Buffer está publicando la Story; no se puede quitar la noticia ahora.')
        if story['status']=='pending' and story.get('remote_id'):
            try:
                with social_publish.use_brand(story.get('brand') or brands.DEFAULT):
                    social_publish.delete_buffer_story(story['remote_id'])
            except social_publish.SocialError as e:
                raise HTTPException(400,'No se pudo cancelar la Story en Buffer: '+str(e))
        _remove_story_snapshot(story.get('image_path'))
    db.exec_("UPDATE scheduled_stories SET status='cancelled',error=NULL,updated_at=CURRENT_TIMESTAMP WHERE article_id=? AND status IN ('scheduled','pending')",(aid,))

def _remove_story_snapshot(path):
    if not path: return
    try:
        p=Path(path)
        if p.parent.resolve()==UPLOAD_DIR.resolve() and p.name.startswith('scheduled_story_'):
            p.unlink(missing_ok=True)
    except OSError: pass

@app.delete('/api/articles/{aid}',dependencies=[Depends(require_auth)])
def delete_article(aid:int):
    """Eliminar de la planificación: no se publica y no vuelve a aparecer en Ordenar."""
    a=db.row('SELECT id,candidate_id,status FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    _cancel_article_stories(aid)
    if a['status']=='published':  # se quita del panel; lo publicado sigue en la web y las redes
        db.exec_("UPDATE articles SET hidden=1,scheduled_at=NULL WHERE id=?",(aid,))
        db.log('delete',f'Noticia publicada {aid} quitada del panel')
        return {'ok':True,'hidden':True}
    db.exec_("UPDATE articles SET status='rejected',scheduled_at=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?",(aid,))
    db.exec_("UPDATE candidates SET status='archived',editorial_priority='no_interest',planned_at=NULL WHERE id=?",(a['candidate_id'],))
    try: learn.learn_from(a['candidate_id'])
    except Exception as e: db.log('learn_error',str(e)[:200])
    db.log('delete',f'Noticia {aid} eliminada')
    return {'ok':True}

@app.post('/api/articles/{aid}/ready',dependencies=[Depends(require_auth)])
def mark_ready(aid:int):
    """Revisada: pasa a la fase Publicar."""
    a=db.row('SELECT id,candidate_id,status FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    if a['status']=='draft':
        db.exec_("UPDATE articles SET status='review_ready',updated_at=CURRENT_TIMESTAMP WHERE id=?",(aid,))
        db.exec_("UPDATE candidates SET status='review_ready' WHERE id=?",(a['candidate_id'],))
    return {'ok':True}

@app.get('/api/to-publish',dependencies=[Depends(require_auth)])
def to_publish(brand:str=''):
    rows=db.rows(f"""SELECT a.id,a.brand,COALESCE(NULLIF(a.headline,''),''||c.title) headline,a.section,a.status,a.image_local,a.image_kind,a.publish_url,c.planned_at,c.editorial_priority,c.id candidate_id,c.format,c.carousel_state,
                      a.scheduled_at,a.scheduled_networks,a.scheduled_web,a.schedule_error,a.updated_at,d.exported canva_exported,
                      (SELECT scheduled_at FROM scheduled_stories s WHERE s.article_id=a.id AND s.status IN ('scheduled','publishing','pending') ORDER BY s.id DESC LIMIT 1) story_scheduled_at,
                      (SELECT status FROM scheduled_stories s WHERE s.article_id=a.id AND s.status IN ('scheduled','publishing','pending','published','error') ORDER BY s.id DESC LIMIT 1) story_status,
                      (SELECT error FROM scheduled_stories s WHERE s.article_id=a.id AND s.status='error' ORDER BY s.id DESC LIMIT 1) story_error,
                      (SELECT url FROM scheduled_stories s WHERE s.article_id=a.id AND s.status='published' ORDER BY s.id DESC LIMIT 1) story_url
                      FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id
                      LEFT JOIN canva_designs d ON d.article_id=a.id
                      WHERE (a.status IN ('review_ready','approved') AND COALESCE(a.hidden,0)=0
                             AND ({_PUBLISH_IMAGE_SQL} OR EXISTS (SELECT 1 FROM videos v WHERE v.article_id=a.id)))
                         OR (a.status='published' AND a.updated_at>=datetime('now','-40 day') AND COALESCE(a.hidden,0)=0)""",
                 social_publish.UPLOADED_PHOTO_KINDS)
    rows=_bf(rows,brand)
    posts=social_publish.posts_for([r['id'] for r in rows])
    for r in rows:
        r['networks']=posts.get(r['id'],{})
        if social_publish.uploaded_photo(r):
            r['schedule_error']=social_publish.uploaded_photo_retry_notice(r['schedule_error'])
            for state in r['networks'].values():
                if state['status']=='error':
                    state['message']=social_publish.uploaded_photo_retry_notice(state['message'])
        r.pop('image_kind',None)
        r['has_photo']=bool(r.pop('image_local',None))
        r['family']=stats._family(r.get('section'),r.get('headline'))
    rows.sort(key=lambda r:(r['status']=='published',r.get('planned_at') or '9999'))
    return rows

@app.get('/api/articles',dependencies=[Depends(require_auth)])
def list_articles(brand:str=''):
    """Todas las noticias redactadas que siguen vivas (borrador, revisión, aprobadas y publicadas recientes)."""
    rows=db.rows("""SELECT a.id,a.brand,a.candidate_id,a.section,a.headline,a.status,a.image_url,a.updated_at,a.publish_url,
                    c.planned_at,c.editorial_priority,c.source_name,c.outlet,d.exported canva_exported
                    FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id LEFT JOIN canva_designs d ON d.article_id=a.id
                    WHERE a.status IN ('draft','review_ready','approved') OR (a.status='published' AND a.updated_at>=datetime('now','-3 day') AND COALESCE(a.hidden,0)=0)""")
    rows=_bf(rows,brand)
    order={'urgent':0,'today':1,'this_week':2,'future':3}
    rows.sort(key=lambda r:(r['status']=='published',order.get(r.get('editorial_priority'),9),r.get('planned_at') or '9999'))
    return rows
@app.post('/api/candidates/{cid}/investigate',dependencies=[Depends(require_auth)])
def investigate(cid:int):
    try: return {'ok':True,'research':pipeline.investigate_candidate(cid)}
    except ValueError as e: raise HTTPException(400,str(e))
    except RuntimeError as e: raise HTTPException(404,str(e))
@app.post('/api/candidates/{cid}/draft',dependencies=[Depends(require_auth)])
def draft_candidate(cid:int):
    try:
        aid=pipeline.draft_candidate(cid)
        return db.row('SELECT * FROM articles WHERE id=?',(aid,))
    except ValueError as e: raise HTTPException(400,str(e))
    except RuntimeError as e: raise HTTPException(404,str(e))

@app.get('/api/candidates/{cid}/draft',dependencies=[Depends(require_auth)])
def get_candidate_draft(cid:int):
    a=pipeline.existing_article(cid)
    if not a: raise HTTPException(404,'Borrador no disponible')
    return a

def _work_status(cid):
    c=db.row('SELECT id,status,work_state,work_step,work_error FROM candidates WHERE id=?',(cid,))
    if not c: raise HTTPException(404,'Noticia no encontrada')
    a=pipeline.existing_article(cid)
    if pipeline.is_working(cid):
        state='working'
    elif not a and c.get('work_state')=='queued':
        state='working'
    elif a:
        state='done'
    else:
        state=c.get('work_state') if c.get('work_state')=='error' else 'idle'
    error=None
    if state=='error' and c.get('work_error'):
        try: error=json.loads(c['work_error'])
        except Exception: error={'message':c['work_error']}
        if error.get('provider') is not None and error.get('message'):
            err=ai.AIProviderError(error['message'],error.get('provider',''),error.get('http_status'),error.get('code',''),error.get('kind','error'),error.get('retry_after_seconds'),error.get('provider_message',''))
            error['detail']=ai_error_text(err)
        else:
            error['detail']=error.get('message')
    step_text={'queued':'En cola: se redactará automáticamente…','investigating':'Investigando la noticia y sus fuentes…','drafting':'Redactando el borrador…'}
    return {'candidate_id':cid,'state':state,'step':c.get('work_step') if state=='working' else None,
            'step_text':step_text.get(c.get('work_step') or '','Trabajando…') if state=='working' else None,
            'next_action':'open' if a else ('draft' if c['status']=='researched' else 'investigate_and_draft'),
            'article_id':a['id'] if a else None,'article':a if state=='done' else None,'error':error}

@app.get('/api/candidates/{cid}/write',dependencies=[Depends(require_auth)])
def write_status(cid:int):
    """Estado del botón Redactar: idle | working | done | error."""
    return _work_status(cid)

@app.post('/api/candidates/{cid}/write',dependencies=[Depends(require_auth)])
def write_candidate(cid:int,wait:int=100):
    """Botón «Redactar»: abre el borrador si existe; si no, investiga (si hace falta) y redacta.

    Espera hasta `wait` segundos. Si aún trabaja devuelve 202 con state=working:
    consulta GET /api/candidates/{id}/write cada pocos segundos.
    """
    if not db.row('SELECT id FROM candidates WHERE id=?',(cid,)): raise HTTPException(404,'Noticia no encontrada')
    a=pipeline.existing_article(cid)
    if a: return {**_work_status(cid),'action':'opened','article':a}
    if pipeline.is_working(cid): return JSONResponse(status_code=202,content=_work_status(cid))
    holder={}
    def run():
        try: holder['result']=pipeline.write_candidate(cid)
        except Exception as e: holder['error']=e
    t=threading.Thread(target=run,daemon=True); t.start()
    t.join(max(0,min(int(wait),240)))
    if t.is_alive(): return JSONResponse(status_code=202,content=_work_status(cid))
    err=holder.get('error')
    if isinstance(err,ai.AIProviderError): raise err
    if isinstance(err,ValueError) and str(err)=='busy': return JSONResponse(status_code=202,content=_work_status(cid))
    if isinstance(err,ValueError): raise HTTPException(400,str(err))
    if isinstance(err,RuntimeError): raise HTTPException(404,str(err))
    if err: raise HTTPException(500,'No se pudo redactar: '+str(err)[:200])
    result=holder['result']
    return {**_work_status(cid),'action':result['action'],'article':db.row('SELECT * FROM articles WHERE id=?',(result['article_id'],))}
@app.post('/api/candidates/{cid}/submit',dependencies=[Depends(require_auth)])
def submit_candidate(cid:int):
    try: return {'id':pipeline.submit_candidate(cid)}
    except ValueError as e: raise HTTPException(400,str(e))
@app.post('/api/candidates/{cid}/archive',dependencies=[Depends(require_auth)])
def archive_candidate(cid:int):
    c=db.row('SELECT id,status FROM candidates WHERE id=?',(cid,))
    if not c: raise HTTPException(404)
    if c['status'] not in ('new','researched','draft'): raise HTTPException(400,'Esta pieza ya está en revisión')
    db.exec_("UPDATE candidates SET status='archived',editorial_priority='no_interest' WHERE id=?",(cid,))
    db.exec_("UPDATE articles SET status='rejected' WHERE candidate_id=? AND status='draft'",(cid,))
    try: learn.learn_from(cid)
    except Exception as e: db.log('learn_error',str(e)[:200])
    return {'ok':True}
@app.post('/api/candidates/{cid}/prepare',dependencies=[Depends(require_auth)])
def prepare(cid:int,research:bool=False):
    try:
        aid=pipeline.process_candidate(cid,force_research=research); return db.row('SELECT * FROM articles WHERE id=?',(aid,))
    except Exception as e: raise HTTPException(500,str(e))
@app.get('/api/review',dependencies=[Depends(require_auth)])
def review(brand:str=''):
    return _bf(db.rows("""SELECT a.*,c.title source_title,c.url source_url,c.score,c.source_name,d.url canva_url,d.exported canva_exported FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id LEFT JOIN canva_designs d ON d.article_id=a.id WHERE a.status IN ('review_ready','approved') ORDER BY a.id DESC"""),brand)
@app.get('/api/articles/{aid}',dependencies=[Depends(require_auth)])
def article(aid:int):
    a=db.row('SELECT a.*,c.url source_url,c.score,c.source_name,c.outlet,c.planned_at,c.format,c.format_reason,c.format_by,c.carousel_state FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id WHERE a.id=?',(aid,))
    if not a: raise HTTPException(404)
    return a
@app.get('/api/articles/{aid}/carousel',dependencies=[Depends(require_auth)])
def get_carousel(aid:int):
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404,'Noticia no encontrada')
    try: data=json.loads(a.get('carousel_json') or '{}')
    except Exception: data={}
    designs=db.rows('SELECT slide_index,design_id,url,exported,image_url,image_source,image_license FROM carousel_designs WHERE article_id=? ORDER BY slide_index',(aid,))
    uploaded=db.rows('SELECT slide_index FROM article_carousel_uploads WHERE article_id=? ORDER BY slide_index',(aid,))
    data.update({'article_id':aid,'carousel_suitable':bool(a.get('carousel_suitable')),'carousel_reason':a.get('carousel_reason') or '',
                 'designs':designs,'uploaded_count':len(uploaded),
                 'download_url':'/api/articles/%s/carousel/download' % aid if designs or uploaded else None})
    return data

@app.post('/api/articles/{aid}/carousel/upload',dependencies=[Depends(require_auth)])
async def upload_carousel(aid:int,files:list[UploadFile]=File(...)):
    if not db.row('SELECT id FROM articles WHERE id=?',(aid,)): raise HTTPException(404,'Noticia no encontrada')
    if not files: raise HTTPException(400,'Selecciona al menos una imagen')
    if len(files)>20: raise HTTPException(400,'El carrusel admite como máximo 20 imágenes')
    from PIL import Image
    from uuid import uuid4
    UPLOAD_DIR.mkdir(parents=True,exist_ok=True)
    staged=[]; total=0
    try:
        for i,file in enumerate(files,1):
            raw=await file.read(20_000_001)
            total+=len(raw)
            if len(raw)>20_000_000: raise ValueError('Cada imagen debe pesar menos de 20 MB')
            if total>100_000_000: raise ValueError('El carrusel completo no puede superar 100 MB')
            im=Image.open(BytesIO(raw))
            if im.format not in ('JPEG','PNG','WEBP'): raise ValueError('Solo se admiten imágenes JPG, PNG o WEBP')
            if im.width*im.height>40_000_000: raise ValueError('Una imagen tiene demasiados píxeles')
            im.load()
            dest=UPLOAD_DIR/('article_%s_carousel_%02d_%s.jpg' % (aid,i,uuid4().hex))
            im.convert('RGB').save(dest,'JPEG',quality=92)
            staged.append((i,str(dest)))
    except Exception as e:
        for _,path in staged: Path(path).unlink(missing_ok=True)
        raise HTTPException(400,'No se pudo leer el carrusel: '+str(e))
    c=db.conn()
    try:
        c.execute('BEGIN IMMEDIATE')
        old=[r[0] for r in c.execute('SELECT path FROM article_carousel_uploads WHERE article_id=?',(aid,))]
        c.execute('DELETE FROM article_carousel_uploads WHERE article_id=?',(aid,))
        c.executemany('INSERT INTO article_carousel_uploads(article_id,slide_index,path) VALUES(?,?,?)',
                      [(aid,i,path) for i,path in staged])
        c.commit()
    except Exception:
        c.rollback()
        for _,path in staged: Path(path).unlink(missing_ok=True)
        raise HTTPException(500,'No se pudo guardar el carrusel')
    finally:
        c.close()
    for path in old:
        try: Path(path).unlink(missing_ok=True)
        except OSError: pass
    return {'ok':True,'count':len(staged),'limit':20}

@app.delete('/api/articles/{aid}/carousel/upload',dependencies=[Depends(require_auth)])
def delete_carousel_upload(aid:int):
    rows=db.rows('SELECT path FROM article_carousel_uploads WHERE article_id=?',(aid,))
    db.exec_('DELETE FROM article_carousel_uploads WHERE article_id=?',(aid,))
    for row in rows:
        try: Path(row['path']).unlink(missing_ok=True)
        except OSError: pass
    return {'ok':True}

@app.post('/api/articles/{aid}/headlines',dependencies=[Depends(require_auth)])
def alternate_headlines(aid:int):
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404,'Noticia no encontrada')
    headlines=ai.alternate_headlines(a)
    db.exec_('UPDATE articles SET headline_options_json=? WHERE id=?',(json.dumps(headlines,ensure_ascii=False),aid))
    return {'headlines':headlines}

@app.get('/api/articles/{aid}/headlines',dependencies=[Depends(require_auth)])
def get_headlines(aid:int):
    a=db.row('SELECT headline,headline_options_json FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404,'Noticia no encontrada')
    try: options=json.loads(a.get('headline_options_json') or '[]')
    except Exception: options=[]
    return {'current':a.get('headline'),'headlines':options}

@app.post('/api/articles/{aid}/carousel',dependencies=[Depends(require_auth)])
def generate_carousel(aid:int):
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404,'Noticia no encontrada')
    result=ai.generate_carousel(a)
    db.exec_('UPDATE articles SET carousel_suitable=?,carousel_reason=?,carousel_json=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',
             (int(result['suitable']),result['reason'],json.dumps(result,ensure_ascii=False),aid))
    return result

@app.post('/api/articles/{aid}/carousel/design',dependencies=[Depends(require_auth)])
def design_carousel(aid:int,body:CarouselDesignIn):
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404,'Noticia no encontrada')
    try: data=json.loads(a.get('carousel_json') or '{}')
    except Exception: data={}
    slides=data.get('slides') or []
    if not data.get('suitable') or not slides: raise HTTPException(400,'Primero analiza y crea el texto del carrusel')
    try: candidates=json.loads(a.get('image_candidates_json') or '[]')
    except Exception: candidates=[]
    by_url={item.get('url'):item for item in candidates if isinstance(item,dict)}
    if not 1<=len(body.photo_urls)<=6: raise HTTPException(400,'Selecciona entre una y seis fotos')
    selected=[]
    for url in body.photo_urls:
        photo=by_url.get(url) or {'url':url,'source':'','kind':'web','publish_safe':True}
        if str(url).startswith('upload:'):
            raise HTTPException(400,'Para el carrusel elige fotos de la búsqueda')
        selected.append(photo)
    try: return canva.create_carousel_designs(a,slides,selected)
    except ValueError as e: raise HTTPException(400,str(e))
    except Exception as e: raise HTTPException(502,'Canva no pudo terminar el carrusel: '+str(e)[:180]) from e

@app.get('/api/articles/{aid}/carousel/slide/{slide_index}',dependencies=[Depends(require_auth)])
def carousel_slide(aid:int,slide_index:int):
    if not db.row('SELECT article_id FROM carousel_designs WHERE article_id=? AND slide_index=? AND exported=1',(aid,slide_index)):
        raise HTTPException(404,'Diapositiva no disponible')
    path=RENDER_DIR/('article_%s_carousel_%s.png' % (aid,slide_index))
    if not path.is_file(): raise HTTPException(404,'Diapositiva no disponible')
    return FileResponse(path,media_type='image/png',filename='infolinense-%s-carrusel-%s.png' % (aid,slide_index))

@app.get('/api/articles/{aid}/carousel/download',dependencies=[Depends(require_auth)])
def download_carousel(aid:int):
    a=db.row('SELECT carousel_json FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404,'Noticia no encontrada')
    uploads=db.rows('SELECT slide_index,path FROM article_carousel_uploads WHERE article_id=? ORDER BY slide_index',(aid,))
    if uploads:
        archive=RENDER_DIR/('infolinense-carrusel-%s.zip' % aid)
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as zf:
            for row in uploads:
                path=Path(row['path'])
                if not path.is_file(): raise HTTPException(404,'Falta una imagen del carrusel')
                zf.write(path,'infolinense-carrusel-%02d.jpg' % row['slide_index'])
        return FileResponse(archive,media_type='application/zip',filename='infolinense-carrusel-%s.zip' % aid)
    designs=db.rows('SELECT slide_index,exported FROM carousel_designs WHERE article_id=? ORDER BY slide_index',(aid,))
    if len(designs)<3 or any(not row.get('exported') for row in designs):
        raise HTTPException(400,'Primero exporta todas las diapositivas en Canva')
    archive=RENDER_DIR/('infolinense-carrusel-%s.zip' % aid)
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as zf:
        for row in designs:
            path=RENDER_DIR/('article_%s_carousel_%s.png' % (aid,row['slide_index']))
            if not path.is_file(): raise HTTPException(404,'Falta una diapositiva exportada')
            zf.write(path,'infolinense-carrusel-%02d.png' % row['slide_index'])
    return FileResponse(archive,media_type='application/zip',filename='infolinense-carrusel-%s.zip' % aid)

@app.get('/api/articles/{aid}/kit',dependencies=[Depends(require_auth)])
def kit(aid:int):
    a=article(aid)
    design=db.row('SELECT url,exported FROM canva_designs WHERE article_id=?',(aid,)) or {}
    render=RENDER_DIR/f'article_{aid}.png'
    exported=bool(design.get('exported')) and render.is_file()
    body=(a.get('body') or '')[:2200]
    copy_text='\n\n'.join(x for x in [a.get('headline') or '',a.get('subtitle') or '',body] if x.strip())
    try: options=json.loads(a.get('headline_options_json') or '[]')
    except Exception: options=[]
    try: missing=json.loads(a.get('missing_data_json') or '[]')
    except Exception: missing=[]
    try: srcs=json.loads(a.get('sources_json') or '[]')
    except Exception: srcs=[]
    photo_ok=bool(a.get('image_local')) and Path(a['image_local']).is_file()
    carousel=db.rows('SELECT slide_index,exported FROM carousel_designs WHERE article_id=? ORDER BY slide_index',(aid,))
    return {'id':aid,'section':a.get('section'),'headline':a.get('headline'),'subtitle':a.get('subtitle'),'text':body,'chars':len(body),
            'copy_text':copy_text,'headline_options':options,'missing_data':missing,'sources':srcs,
            'image_url':f'/media/render/{aid}.png?v={render.stat().st_mtime_ns}' if exported else None,'status':a.get('status'),'source_url':a.get('source_url'),
            'image_source':a.get('image_source'),'image_license':a.get('image_license'),'image_author':a.get('image_author') or '',
            'image_kind':a.get('image_kind') or '','image_credit':photo_credit(a),
            'photo_query':a.get('photo_query') or photos.photo_query_for(a.get('headline') or '',a.get('section') or ''),
            'photo_zoom':a.get('photo_zoom') or 1,'photo_x':a.get('photo_x',50),'photo_y':a.get('photo_y',50),
            'photo_download_url':f'/api/articles/{aid}/photo/file' if photo_ok else None,
            'ai_image_suggestion':a.get('ai_image_suggestion') or '','canva_url':design.get('url'),'canva_exported':exported,
            'carousel_slides':[f'/api/articles/{aid}/carousel/slide/{r["slide_index"]}' for r in carousel if r.get('exported')],
            'carousel_download_url':f'/api/articles/{aid}/carousel/download' if carousel and all(r.get('exported') for r in carousel) else None,
            'auto_publish':False}

def photo_credit(a):
    """De dónde salió la foto (solo informativo)."""
    if (a.get('image_kind') or '') in ('user_upload','final_image','web_photo') or str(a.get('image_url') or '').startswith('upload:'): return 'Foto subida por ti'
    host=urlparse(a.get('image_source') or a.get('image_url') or '').hostname or ''
    return host.replace('www.','')

@app.get('/api/articles/{aid}/photo/file',dependencies=[Depends(require_auth)])
def photo_file(aid:int):
    a=db.row('SELECT image_local FROM articles WHERE id=?',(aid,))
    if not a or not a.get('image_local') or not Path(a['image_local']).is_file(): raise HTTPException(404,'No hay foto seleccionada')
    p=Path(a['image_local'])
    if UPLOAD_DIR.resolve() not in p.resolve().parents: raise HTTPException(404)
    return FileResponse(p,media_type='image/jpeg',filename=f'infolinense-{aid}-foto.jpg')
@app.put('/api/articles/{aid}',dependencies=[Depends(require_auth)])
def edit_article(aid:int,body:EditArticle):
    original=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not original: raise HTTPException(404)
    fields=[]; vals=[]
    brand=body.brand if body.brand in brands.BRANDS else original.get('brand') or brands.DEFAULT
    def norm_section(v):
        if brand==brands.DEFAULT: return layout.normalize_section(v)
        return brands.find_section(brand,v) or re.sub(r'\s+',' ',str(v or '')).strip()[:60] or (brands.settings(brand)['sections'] or ['Noticias'])[0]
    norm=lambda x: re.sub(r'\s+',' ',str(x or '')).strip()
    changes={}
    for k,v in body.model_dump(exclude_none=True).items():
        if k=='brand':
            if v not in brands.BRANDS or v==(original.get('brand') or brands.DEFAULT): continue
        if k=='headline_size' and v not in ('auto','small','large'):
            raise HTTPException(400,'Tamaño de titular no válido')
        if k=='photo_zoom': v=max(1.0,min(2.5,float(v)))
        if k in ('photo_x','photo_y'): v=max(0.0,min(100.0,float(v)))
        if k=='section':
            v=norm_section(v)
            if brand==(original.get('brand') or brands.DEFAULT) and v==norm_section(original.get('section')): continue
        if k=='section_label':
            v=re.sub(r'\s+',' ',v).strip()[:40]
        if k=='network_texts':
            try: v=json.dumps({n:str(t)[:2200] for n,t in json.loads(v or '{}').items() if n in social_publish.NETWORKS},ensure_ascii=False)
            except (ValueError,AttributeError): raise HTTPException(400,'Textos por red no válidos')
        if k=='body':
            v=v[:2200]
            if v==(original.get('body') or ''): continue
            fields.append('social_text=?'); vals.append(v)
        if k in ('headline','subtitle','section_label') and norm(v)==norm(original.get(k)): continue
        if original.get(k)==v: continue
        fields.append(f'{k}=?'); vals.append(v)
        changes[k]=v
    if fields:
        # La imagen de Canva solo se invalida si cambia algo que aparece en ella (titular, entradilla, sección).
        uploaded_final=bool(db.row("SELECT 1 FROM canva_designs WHERE article_id=? AND design_id='upload'",(aid,)))
        image_changed=not uploaded_final and any(k in changes and norm(changes[k])!=norm(original.get(k)) for k in ('headline','headline_size','subtitle','section','brand','section_label')) or not uploaded_final and any(
            k in changes and abs(float(changes[k])-float(original.get(k) if original.get(k) is not None else default))>0.001
            for k,default in (('photo_zoom',1),('photo_x',50),('photo_y',50)))
        db.exec_(f"UPDATE articles SET {','.join(fields)}{',render_path=NULL' if image_changed else ''},updated_at=CURRENT_TIMESTAMP WHERE id=?",tuple(vals+[aid]))
        if image_changed: db.exec_('UPDATE canva_designs SET exported=0 WHERE article_id=?',(aid,))
        if 'brand' in changes and changes['brand']!=original.get('brand'):
            db.exec_('UPDATE candidates SET brand=? WHERE id=?',(changes['brand'],original['candidate_id']))
            db.exec_('DELETE FROM canva_designs WHERE article_id=?',(aid,))  # otra plantilla de Canva
        if original['status']=='approved':
            db.exec_("UPDATE articles SET status='review_ready' WHERE id=?",(aid,))
    return db.row('SELECT * FROM articles WHERE id=?',(aid,))
@app.get('/api/articles/{aid}/photos',dependencies=[Depends(require_auth)])
def article_photos(aid:int,refresh:bool=False,q:str=''):
    a=db.row('SELECT a.*,c.title source_title,c.url source_url,c.excerpt,c.source_id FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id WHERE a.id=?',(aid,))
    if not a: raise HTTPException(404)
    if q.strip():
        # Búsqueda libre de fotos en internet.
        try: cached=json.loads(a.get('image_candidates_json') or '[]')
        except Exception: cached=[]
        found=photos.search_photos(q.strip()[:120])
        known={x.get('url') for x in cached}
        merged=cached+[x for x in found if x.get('url') not in known]
        db.exec_('UPDATE articles SET image_candidates_json=? WHERE id=?',(json.dumps(merged,ensure_ascii=False),aid))
        return found
    if not refresh:
        try: cached=json.loads(a.get('image_candidates_json') or '[]')
        except Exception: cached=[]
        if cached: return cached
    hint=(db.row('SELECT image_hint FROM candidates WHERE id=?',(a.get('candidate_id'),)) or {}).get('image_hint')
    cand={'title':a.get('headline') or a.get('source_title'),'url':a.get('source_url'),'image_hint':hint}
    imgs=photos.search_real_photos(cand,a.get('section') or 'CIUDAD',a.get('photo_query'))
    db.exec_('UPDATE articles SET image_candidates_json=? WHERE id=?',(json.dumps(imgs,ensure_ascii=False),aid)); return imgs
@app.post('/api/articles/{aid}/photo',dependencies=[Depends(require_auth)])
def choose_photo(aid:int,p:PhotoChoice):
    a=db.row('SELECT image_candidates_json FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    url=p.url.strip()
    parsed=urlparse(url)
    if parsed.scheme not in ('http','https') or not parsed.hostname: raise HTTPException(400,'La foto debe tener una URL web')
    try: allowed=json.loads(a.get('image_candidates_json') or '[]')
    except Exception: allowed=[]
    item=next((x for x in allowed if x.get('url')==url),None)
    if not item:
        item={'url':url,'source':p.source or url,'source_name':parsed.hostname or '','license':'','author':p.author,'kind':'web','publish_safe':True}
        allowed=allowed+[item]
    try: local=photos.download_image(url,min_width=700,min_height=500)
    except ValueError as e: raise HTTPException(400,'Esa foto es pequeña para la imagen (1080x1350). Elige otra más grande. '+str(e)[:120])
    except Exception as e: raise HTTPException(400,'No se pudo descargar la foto: '+str(e)[:200])
    db.exec_("UPDATE articles SET image_url=?,image_source=?,image_license=?,image_author=?,image_kind=?,image_local=?,image_candidates_json=?,photo_zoom=1,photo_x=50,photo_y=50,render_path=NULL,ai_image_suggestion='',status=CASE WHEN status='approved' THEN 'review_ready' ELSE status END,updated_at=CURRENT_TIMESTAMP WHERE id=?",
             (url,item.get('source') or p.source,item.get('license') or p.license,item.get('author') or p.author,item.get('kind') or '',local,json.dumps(allowed,ensure_ascii=False),aid))
    db.exec_('UPDATE canva_designs SET exported=0 WHERE article_id=?',(aid,))
    return {'ok':True}

@app.post('/api/articles/{aid}/photo/auto',dependencies=[Depends(require_auth)])
def auto_photo(aid:int):
    """Busca fotos en internet y pone automáticamente la primera que se pueda usar."""
    a=db.row('SELECT a.*,c.title source_title,c.url source_url,c.source_id,c.image_hint FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id WHERE a.id=?',(aid,))
    if not a: raise HTTPException(404)
    cand={'title':a.get('headline') or a.get('source_title'),'url':a.get('source_url'),'image_hint':a.get('image_hint')}
    query=a.get('photo_query') or ''
    if not query and ai.AI_ENABLED and ai.ACTIVE_PROVIDER!='gemini':  # en el plan gratis no se gasta una petición en esto
        try:
            query=ai.photo_query(a)
            db.exec_('UPDATE articles SET photo_query=? WHERE id=?',(query,aid))
        except ai.AIProviderError: query=''
    imgs=photos.search_real_photos(cand,a.get('section') or '',query)
    try: previous=json.loads(a.get('image_candidates_json') or '[]')
    except Exception: previous=[]
    known={x.get('url') for x in imgs}
    imgs=imgs+[x for x in previous if x.get('url') not in known and not str(x.get('url','')).startswith('upload:')]
    chosen,local=photos.first_usable(imgs)
    db.exec_('UPDATE articles SET image_candidates_json=? WHERE id=?',(json.dumps(imgs,ensure_ascii=False),aid))
    if not chosen: raise HTTPException(404,'No se encontró ninguna foto en internet. Prueba con otra búsqueda o sube una.')
    db.exec_("UPDATE articles SET image_url=?,image_source=?,image_license='',image_author=?,image_kind=?,image_local=?,photo_zoom=1,photo_x=50,photo_y=50,render_path=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?",
             (chosen['url'],chosen.get('source') or '',chosen.get('author') or '',chosen.get('kind') or '',local,aid))
    db.exec_('UPDATE canva_designs SET exported=0 WHERE article_id=?',(aid,))
    return {'ok':True,'photo':chosen,'found':len(imgs)}

@app.get('/api/photos/check',dependencies=[Depends(require_auth)])
def photos_check():
    return {'providers':photos.providers_check()}

@app.post('/api/articles/{aid}/photo/upload',dependencies=[Depends(require_auth)])
async def upload_article_photo(aid:int,file:UploadFile=File(...),license:str=Form(''),source:str=Form('Fotografía propia'),author:str=Form('')):
    if not db.row('SELECT id FROM articles WHERE id=?',(aid,)): raise HTTPException(404)
    source=source or 'Fotografía propia'
    data=await file.read(20_000_001)
    if len(data)>20_000_000: raise HTTPException(400,'La fotografía debe pesar menos de 20 MB')
    try:
        from PIL import Image
        from uuid import uuid4
        im=Image.open(BytesIO(data))
        if im.format not in ('JPEG','PNG','WEBP'): raise ValueError('Formato no permitido')
        if im.width*im.height>40_000_000: raise ValueError('La imagen tiene demasiados píxeles')
        im.load()
        dest=UPLOAD_DIR/(uuid4().hex+'.jpg')
        im.convert('RGB').save(dest,'JPEG',quality=92)
    except Exception as e: raise HTTPException(400,'No se pudo leer la fotografía: '+str(e))
    selected={'url':'upload:'+dest.stem,'source':source.strip()[:180],'license':license.strip()[:180],
              'author':author.strip()[:120],'kind':'user_upload','publish_safe':True}
    try: previous=json.loads((db.row('SELECT image_candidates_json FROM articles WHERE id=?',(aid,)) or {}).get('image_candidates_json') or '[]')
    except Exception: previous=[]
    db.exec_("UPDATE articles SET image_url=?,image_source=?,image_license=?,image_author=?,image_kind='user_upload',image_local=?,image_candidates_json=?,photo_zoom=1,photo_x=50,photo_y=50,render_path=NULL,status=CASE WHEN status='approved' THEN 'review_ready' ELSE status END,updated_at=CURRENT_TIMESTAMP WHERE id=?",
             (selected['url'],selected['source'],selected['license'],selected['author'],str(dest),json.dumps(previous+[selected],ensure_ascii=False),aid))
    db.exec_('UPDATE canva_designs SET exported=0 WHERE article_id=?',(aid,))
    return {'ok':True,'photo':selected}
@app.post('/api/articles/{aid}/render',dependencies=[Depends(require_auth)])
def rerender(aid:int):
    artwork=db.row('SELECT exported FROM canva_designs WHERE article_id=?',(aid,))
    if artwork and artwork['exported']:
        p=RENDER_DIR/f'article_{aid}.png'
        if p.is_file(): return {'path':str(p),'url':f'/media/render/{aid}.png'}
    raise HTTPException(409,'Crea o vuelve a exportar el diseño en Canva antes de obtener el PNG')
@app.post('/api/articles/{aid}/approve',dependencies=[Depends(require_auth)])
def approve(aid:int):
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    if a['status']!='review_ready': raise HTTPException(400,'Solo se puede aprobar una pieza en revisión')
    if not a.get('image_local') or not Path(a['image_local']).is_file():
        raise HTTPException(400,'Elige una foto antes de aprobar')
    artwork=db.row('SELECT exported FROM canva_designs WHERE article_id=?',(aid,))
    has_artwork=artwork and artwork['exported'] and (RENDER_DIR/f'article_{aid}.png').is_file()
    if not has_artwork and not social_publish.uploaded_photo(a):
        raise HTTPException(400,'Sube una foto o añade una imagen lista para publicar')
    db.exec_("UPDATE articles SET status='approved',updated_at=CURRENT_TIMESTAMP WHERE id=?",(aid,))
    return {'ok':True}
@app.post('/api/articles/{aid}/reject',dependencies=[Depends(require_auth)])
def reject(aid:int): db.exec_("UPDATE articles SET status='rejected',updated_at=CURRENT_TIMESTAMP WHERE id=?",(aid,)); return {'ok':True}
@app.post('/api/articles/{aid}/research-more',dependencies=[Depends(require_auth)])
def research_more(aid:int):
    a=db.row('SELECT candidate_id FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    db.exec_('DELETE FROM articles WHERE id=?',(aid,)); db.exec_("UPDATE candidates SET status='new' WHERE id=?",(a['candidate_id'],))
    new_aid=pipeline.process_candidate(a['candidate_id'],force_research=True)
    return db.row('SELECT * FROM articles WHERE id=?',(new_aid,))
def _has_media(a):
    return any(path and Path(path).is_file() for path in (a.get('render_path'), a.get('image_local')))


def _ready_to_publish(a,nets):
    if not (a.get('headline') or '').strip() or not (a.get('body') or '').strip(): raise HTTPException(400,'Falta el titular o el texto')
    if not _has_media(a): raise HTTPException(400,'Elige una foto o una imagen antes de publicar')
    if nets:
        video=videos.get(a['id'])
        if video and Path(video['path']).is_file(): return
        try: social_publish.article_images(a)
        except social_publish.SocialError as e: raise HTTPException(400,str(e))

_publication_locks = [threading.Lock() for _ in range(64)]


def _start_republication(aid, request_id, networks):
    if 'facebook' in networks:
        from . import facebook_publishing
        facebook_publishing._init()
    with closing(db.conn()) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        posts = [dict(row) for row in connection.execute(
            "SELECT * FROM social_posts WHERE article_id=? AND status='published'", (aid,)
        ) if row['network'] in networks]
        connection.execute(
            'INSERT INTO republications(article_id,request_id,previous_posts) VALUES(?,?,?)',
            (aid, request_id, json.dumps(posts)),
        )
        for post in posts:
            connection.execute('DELETE FROM social_posts WHERE article_id=? AND network=?',
                               (aid, post['network']))
            if post['network']=='facebook':
                connection.execute('DELETE FROM facebook_delivery WHERE article_id=?', (aid,))


def do_publish(aid,nets,publish_web=True,request_id=None):
    with _publication_locks[aid % len(_publication_locks)]:
        return _deliver_article(aid,nets,publish_web,request_id)


def _deliver_article(aid,nets,publish_web,request_id):
    a=db.row('SELECT a.*,c.url source_url,c.source_name,c.outlet FROM articles a LEFT JOIN candidates c ON c.id=a.candidate_id WHERE a.id=?',(aid,))
    if not a: raise HTTPException(404)
    previously_published = a['status']=='published'
    if request_id:
        previous = db.row('SELECT result FROM republications WHERE article_id=? AND request_id=?', (aid,request_id))
        if previous:
            if previous['result']: return json.loads(previous['result'])
            raise HTTPException(409,'Comprueba el estado del envío anterior en las redes seleccionadas.')
        if not previously_published: raise HTTPException(409,'La noticia aún está pendiente de publicar')
    if request_id or not previously_published:
        if not (a.get('headline') or '').strip() or not (a.get('body') or '').strip(): raise HTTPException(400,'Falta el titular o el texto')
        if not _has_media(a): raise HTTPException(400,'Elige una foto o una imagen antes de publicar')
    if request_id and nets:
        # Validate media before opening a new round of delivery for already published posts.
        _ready_to_publish(a,nets)
    if request_id:
        _start_republication(aid,request_id,nets)

    url=a.get('publish_url') or ''
    web={'network':'web','ok':False,'skipped':True}
    if publish_web and brands.web_enabled(a.get('brand')):
        if not request_id and (a.get('web_published') or url):
            web={'network':'web','ok':True,'url':url,'message':'Ya estaba en la web'}
        else:
            try:
                new_url=publishers.publish(a,refresh=True) if request_id else publishers.publish(a)
                url=new_url or url
                db.exec_("UPDATE articles SET publish_url=?,web_published=1 WHERE id=?",(url,aid))
                db.log('publish',f'Noticia {aid} publicada en la web')
                web={'network':'web','ok':True,'url':url,'message':'Actualizada en la web' if request_id else 'Publicada en la web'}
            except Exception as e:
                web={'network':'web','ok':False,'message':'La web no aceptó la noticia: '+str(e)[:250]}
    results=[web]
    for n in nets: results.append(social_publish.publish(n,a))
    published=any(r['ok'] for r in results)
    if published:
        db.exec_("""UPDATE articles SET status='published',scheduled_at=NULL,schedule_error=NULL,
                    updated_at=CURRENT_TIMESTAMP WHERE id=?""",(aid,))
        db.exec_("UPDATE candidates SET status='published' WHERE id=?",(a['candidate_id'],))
    summary='; '.join(r.get('message') or '' for r in results if r.get('message'))
    result={'ok':True,'published':published,'url':url,'results':results,'message':summary or 'Pendiente de publicación'}
    if request_id:
        db.exec_('UPDATE republications SET result=? WHERE article_id=? AND request_id=?',(json.dumps(result),aid,request_id))
    return result

@app.post('/api/articles/{aid}/publish',dependencies=[Depends(require_auth)])
def publish(aid:int,body:PublishIn|None=None):
    """«Publicar ahora»: publica en la web y en las redes elegidas (solo al pulsar el botón)."""
    return _publish_selected(aid,body)


@app.post('/api/articles/{aid}/republish',dependencies=[Depends(require_auth)])
def republish(aid:int,body:RepublishIn):
    return _publish_selected(aid,body,str(body.request_id))


def _publish_selected(aid,body,request_id=None):
    a=db.row('SELECT brand,scheduled_at,scheduled_web FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    brand=a.get('brand') or brands.DEFAULT
    ok=social_publish.connected_networks(brand)  # solo las redes de su medio que estén conectadas
    wanted=ok if body is None or body.networks is None else list(body.networks)
    nets=list(dict.fromkeys(n for n in wanted if n in ok))
    missing=[n for n in wanted if n not in ok and n in social_publish.NETWORKS]
    use_web=body.publish_web if body and body.publish_web is not None else (bool(a['scheduled_web']) if a['scheduled_at'] else True)
    has_web=brands.web_enabled(brand)
    if not nets and not (use_web and has_web):
        if not ok and not has_web:
            name=brands.settings(brand)['name']
            raise HTTPException(400,f'{name} no tiene un destino activo. Ve a Ajustes → {name} → Conectar.')
        raise HTTPException(400,'Marca la web o al menos una red conectada para publicar.')
    out=do_publish(aid,nets,publish_web=use_web,request_id=request_id)
    name=brands.settings(brand)['name']
    for n in missing:
        out['results'].append({'network':n,'ok':False,'message':f'{social_publish.NAMES[n]} de {name} sin conectar (Ajustes → {name} → Conectar)'})
    return out

MADRID=ZoneInfo('Europe/Madrid')

@app.post('/api/articles/{aid}/schedule',dependencies=[Depends(require_auth)])
def schedule_article(aid:int,body:ScheduleIn):
    """«Programar»: se publicará sola en la web y en las redes elegidas a la hora indicada (hora de España)."""
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    if a['status']=='published': raise HTTPException(400,'Ya está publicada')
    try:
        when=datetime.fromisoformat(body.at.strip().replace('Z','+00:00'))
    except ValueError: raise HTTPException(400,'Elige día y hora')
    if when.tzinfo is None: when=when.replace(tzinfo=MADRID)
    if when<datetime.now(timezone.utc)-timedelta(minutes=2): raise HTTPException(400,'Esa hora ya ha pasado: elige una hora futura o pulsa «Publicar ahora»')
    ok=social_publish.connected_networks(a.get('brand') or brands.DEFAULT)
    nets=ok if body.networks is None else [n for n in body.networks if n in ok]  # sin elegir: todas las de su medio
    use_web=body.publish_web if body.publish_web is not None else (bool(a['scheduled_web']) if a['scheduled_at'] else True)
    if not nets and not (use_web and brands.web_enabled(a.get('brand'))) and (body.publish_web is not None or brands.valid(a.get('brand'))!=brands.DEFAULT):
        raise HTTPException(400,'Marca la web o al menos una red conectada para programar.')
    _ready_to_publish(a,nets)
    local=when.astimezone(MADRID).isoformat(timespec='minutes')
    db.exec_("UPDATE articles SET status='approved',scheduled_at=?,scheduled_networks=?,scheduled_web=?,schedule_error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?",
             (local,json.dumps(nets),int(use_web),aid))
    try: db.exec_('UPDATE articles SET schedule_auto=0 WHERE id=?',(aid,))  # hora fijada a mano: la reorganización no la toca
    except Exception: pass
    db.exec_("UPDATE candidates SET planned_at=?,plan_locked=1 WHERE id=?",(local,a['candidate_id']))
    db.log('schedule',f'Noticia {aid} programada para {local}')
    return {'ok':True,'scheduled_at':local,'networks':nets,'publish_web':use_web}

@app.post('/api/articles/{aid}/unschedule',dependencies=[Depends(require_auth)])
def unschedule_article(aid:int):
    db.exec_("UPDATE articles SET scheduled_at=NULL,schedule_error=NULL WHERE id=?",(aid,)); return {'ok':True}

@app.post('/api/articles/{aid}/story/schedule',dependencies=[Depends(require_auth)])
def schedule_story(aid:int,body:StoryScheduleIn):
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404,'Noticia no encontrada')
    try: when=datetime.fromisoformat(body.at.strip().replace('Z','+00:00'))
    except ValueError: raise HTTPException(400,'Elige día y hora')
    if when.tzinfo is None: when=when.replace(tzinfo=MADRID)
    if when<datetime.now(timezone.utc)-timedelta(minutes=2):
        raise HTTPException(400,'Esa hora ya ha pasado: elige una hora futura')
    brand=a.get('brand') or brands.DEFAULT
    try:
        with social_publish.use_brand(brand): account=social_publish._buffer_instagram_account()
    except social_publish.SocialError as e: raise HTTPException(400,str(e))
    if not account:
        raise HTTPException(400,'Para programar Stories, conecta Instagram en Buffer → Channels y vincula la clave de Buffer en Ajustes → Instagram → Stories.')
    try:
        source_path=social_publish.story_image(a)
        from shutil import copyfile
        from uuid import uuid4
        UPLOAD_DIR.mkdir(parents=True,exist_ok=True)
        snapshot=UPLOAD_DIR/('scheduled_story_%s_%s.jpg' % (aid,uuid4().hex))
        copyfile(source_path,snapshot)
        image_path=str(snapshot)
    except social_publish.SocialError as e: raise HTTPException(400,str(e))
    except Exception as e: raise HTTPException(400,'No se pudo preparar la imagen de la Story: '+str(e)[:200])
    active=db.row("SELECT id,status,image_path FROM scheduled_stories WHERE article_id=? AND status IN ('scheduled','publishing','pending') ORDER BY id DESC LIMIT 1",(aid,))
    if active and active['status']!='scheduled':
        _remove_story_snapshot(image_path)
        raise HTTPException(409,'Esta Story ya se está enviando a Buffer; cancélala antes de programar otra.')
    local=when.astimezone(MADRID).isoformat(timespec='minutes')
    if active:
        db.exec_("UPDATE scheduled_stories SET scheduled_at=?,image_path=?,error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                 (local,image_path,active['id']))
        _remove_story_snapshot(active.get('image_path'))
        story_id=active['id']
    else:
        db.exec_("UPDATE scheduled_stories SET status='cancelled',updated_at=CURRENT_TIMESTAMP WHERE article_id=? AND status='error'",(aid,))
        story_id=db.exec_("INSERT INTO scheduled_stories(article_id,brand,scheduled_at,image_path,status) VALUES(?,?,?,?,'scheduled')",
                          (aid,brand,local,image_path))
    db.log('schedule',f'Story de Instagram de la noticia {aid} programada para {local}')
    return {'ok':True,'id':story_id,'scheduled_at':local,'network':'instagram'}

@app.post('/api/articles/{aid}/story/unschedule',dependencies=[Depends(require_auth)])
def unschedule_story(aid:int):
    story=db.row("SELECT * FROM scheduled_stories WHERE article_id=? AND status IN ('scheduled','publishing','pending') ORDER BY id DESC LIMIT 1",(aid,))
    if not story: return {'ok':True}
    if story['status']=='publishing': raise HTTPException(409,'Buffer ya está publicando esta Story; no se puede cancelar ahora.')
    if story['status']=='pending' and story.get('remote_id'):
        try:
            with social_publish.use_brand(story.get('brand') or brands.DEFAULT):
                social_publish.delete_buffer_story(story['remote_id'])
        except social_publish.SocialError as e: raise HTTPException(400,str(e))
    db.exec_("UPDATE scheduled_stories SET status='cancelled',error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?",(story['id'],))
    _remove_story_snapshot(story.get('image_path'))
    return {'ok':True}

def publish_stories_due():
    """Envía a Buffer las Stories programadas cuya hora ha llegado."""
    now=datetime.now(timezone.utc); done=[]
    for story in db.rows("SELECT * FROM scheduled_stories WHERE status='scheduled'"):
        try: when=datetime.fromisoformat(story['scheduled_at'])
        except ValueError: continue
        if when.tzinfo is None: when=when.replace(tzinfo=MADRID)
        if when>now: continue
        db.exec_("UPDATE scheduled_stories SET status='publishing',updated_at=CURRENT_TIMESTAMP WHERE id=? AND status='scheduled'",(story['id'],))
        try:
            article=db.row('SELECT * FROM articles WHERE id=?',(story['article_id'],))
            if not article: raise social_publish.SocialError('La noticia ya no existe')
            remote,url,_=social_publish.publish_story(article,story['image_path'])
            db.exec_("UPDATE scheduled_stories SET status='pending',remote_id=?,url=?,error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (remote,url,story['id']))
            _remove_story_snapshot(story.get('image_path'))
            db.log('schedule',f'Story de Instagram enviada a Buffer para la noticia {story["article_id"]}')
            done.append(story['id'])
        except Exception as e:
            message=str(getattr(e,'detail',e))[:400]
            db.exec_("UPDATE scheduled_stories SET status='error',error=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (message,story['id']))
            _remove_story_snapshot(story.get('image_path'))
            article=db.row('SELECT headline FROM articles WHERE id=?',(story['article_id'],)) or {}
            try: alerts.notify('failed','No se publicó la Story: '+(article.get('headline') or '')[:90],message[:200],'/#publish',key='story_failed:%s:%s'%(story['id'],story['scheduled_at']))
            except Exception as e: db.log('alert_error',str(e)[:200])
    return done

def publish_due():
    """Publica lo programado cuya hora ya ha llegado."""
    now=datetime.now(timezone.utc); done=[]
    for a in db.rows("SELECT id,scheduled_at,scheduled_networks,scheduled_web FROM articles WHERE scheduled_at IS NOT NULL AND status!='published' AND status!='rejected'"):
        try: when=datetime.fromisoformat(a['scheduled_at'])
        except ValueError: continue
        if when.tzinfo is None: when=when.replace(tzinfo=MADRID)
        if when>now: continue
        try: nets=[n for n in json.loads(a['scheduled_networks'] or '[]') if n in social_publish.NETWORKS]
        except ValueError: nets=[]
        try:
            r=do_publish(a['id'],nets,publish_web=bool(a['scheduled_web']))
            if not r['published']:
                why='; '.join(x.get('message') or '' for x in r['results'] if not x.get('ok') and not x.get('skipped') and x.get('message')) or 'No había web ni redes donde publicarla'
                db.exec_("UPDATE articles SET scheduled_at=NULL,schedule_error=? WHERE id=?",(why[:400],a['id']))
            db.log('schedule',f"Noticia {a['id']} publicada a su hora: {r['message']}"[:400]); done.append(a['id'])
        except HTTPException as e:
            db.exec_("UPDATE articles SET scheduled_at=NULL,schedule_error=? WHERE id=?",(str(e.detail)[:400],a['id']))
        except Exception as e:
            db.exec_("UPDATE articles SET scheduled_at=NULL,schedule_error=? WHERE id=?",(('Error: '+str(e))[:400],a['id']))
        failed=db.row("SELECT headline,schedule_error FROM articles WHERE id=? AND COALESCE(schedule_error,'')!=''",(a['id'],))
        if failed:
            try: alerts.notify('failed','No se publicó a su hora: '+(failed['headline'] or '')[:90],failed['schedule_error'][:200],'/#publish',key='failed:%s:%s'%(a['id'],a['scheduled_at']))
            except Exception as e: db.log('alert_error',str(e)[:200])
    return done

def publish_loop():
    time.sleep(20)
    while True:
        try: publish_due()
        except Exception as e: db.log('schedule_error',str(e)[:250])
        try: publish_stories_due()
        except Exception as e: db.log('story_schedule_error',str(e)[:250])
        try: social_publish.refresh_buffer_posts()
        except Exception as e: db.log('social_error','Buffer: '+str(e)[:200])
        try: social_publish.refresh_buffer_stories()
        except Exception as e: db.log('social_error','Buffer Stories: '+str(e)[:200])
        try: social_publish.check_processing()  # vídeos que las redes están procesando
        except Exception as e: db.log('social_error','Vídeos: '+str(e)[:200])
        time.sleep(30)

@app.post('/api/articles/{aid}/networks/{network}',dependencies=[Depends(require_auth)])
def publish_network(aid:int,network:str):
    """Reintentar o publicar en una sola red."""
    with _publication_locks[aid % len(_publication_locks)]:
        a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
        if not a: raise HTTPException(404)
        if network not in social_publish.NETWORKS: raise HTTPException(404)
        return social_publish.publish(network,a)

@app.get('/privacidad')
def legal_privacy(): return FileResponse(BASE_DIR/'static'/'legal'/'privacidad.html',media_type='text/html')
@app.get('/eliminar-datos')
def legal_delete(): return FileResponse(BASE_DIR/'static'/'legal'/'eliminar-datos.html',media_type='text/html')
@app.get('/terminos')
def legal_terms(): return FileResponse(BASE_DIR/'static'/'legal'/'terminos.html',media_type='text/html')

_LEGAL_CSS='body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:760px;margin:0 auto;padding:32px 18px;line-height:1.6;color:#1b1f24;background:#fff}h1{font-size:1.6rem}h2{font-size:1.15rem;margin-top:1.6em}a{color:#0150FE}'

@app.get('/privacidad',include_in_schema=False)
def privacy_policy():
    """Política de privacidad pública (la pide Meta para publicar la app que conecta las páginas)."""
    from fastapi.responses import HTMLResponse
    return HTMLResponse(f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Política de privacidad · InfoLinense</title><style>{_LEGAL_CSS}</style></head><body>
<h1>Política de privacidad</h1>
<p>Esta política explica cómo la herramienta de redacción de <b>InfoLinense</b>, <b>El Cofrade Linense</b> y <b>Carnavalinense</b> (medios de La Línea de la Concepción, Cádiz) trata los datos cuando se conecta a Facebook e Instagram.</p>
<h2>Para qué sirve la aplicación</h2>
<p>Es una herramienta interna de la redacción. Solo publica noticias, con su imagen y su texto, en las páginas de Facebook y cuentas de Instagram de estos medios, siempre que una persona de la redacción lo ordena.</p>
<h2>Qué datos usamos</h2>
<ul><li>El identificador y el nombre de las páginas de Facebook y cuentas de Instagram que administra la redacción.</li>
<li>El permiso de acceso (token) que Facebook entrega al conectar la página, necesario para publicar en ella.</li></ul>
<p>No recogemos datos de seguidores, lectores ni de ninguna otra persona. No leemos mensajes ni comentarios.</p>
<h2>Cómo los guardamos</h2>
<p>Los datos se guardan cifrados en tránsito y solo en nuestro servidor. No se venden ni se ceden a terceros y no se usan para publicidad.</p>
<h2>Cuánto tiempo</h2>
<p>Mientras la página siga conectada. Si se retira el permiso en Facebook deja de funcionar al momento, y borramos la copia guardada cuando nos lo pidas.</p>
<h2>Borrar tus datos</h2>
<p>Consulta las <a href="/eliminar-datos">instrucciones para eliminar los datos</a>.</p>
<h2>Contacto</h2>
<p>Para cualquier consulta sobre privacidad escribe a la redacción a través de <a href="https://infolinense.com/contacto">infolinense.com/contacto</a>.</p>
<p><small>Última actualización: 13 de octubre de 2026.</small></p></body></html>""")

@app.get('/eliminar-datos',include_in_schema=False)
def data_deletion():
    """Instrucciones para eliminar los datos (las pide Meta)."""
    from fastapi.responses import HTMLResponse
    return HTMLResponse(f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Eliminar datos · InfoLinense</title><style>{_LEGAL_CSS}</style></head><body>
<h1>Cómo eliminar tus datos</h1>
<p>La herramienta de InfoLinense solo guarda el nombre, el identificador y el permiso de publicación de las páginas de Facebook e Instagram que conecta la propia redacción.</p>
<ol><li>En Facebook, entra en <b>Configuración y privacidad → Configuración → Integraciones empresariales</b> (o «Apps y sitios web»).</li>
<li>Busca la app de InfoLinense y pulsa <b>Eliminar</b>. El permiso deja de funcionar al momento.</li>
<li>Si quieres que borremos también la copia guardada, escríbenos desde <a href="https://infolinense.com/contacto">infolinense.com/contacto</a> y la eliminamos en un máximo de 30 días.</li></ol>
<p><a href="/privacidad">Política de privacidad</a></p></body></html>""")

@app.get('/p/{name}')
def public_media(name:str):
    """Imagen pública temporal para que Instagram, Facebook y TikTok la descarguen."""
    if social_publish.TIKTOK_VERIFY_FILE and name==social_publish.TIKTOK_VERIFY_FILE:
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(social_publish.TIKTOK_VERIFY_CONTENT)  # verificación de la URL en TikTok
    if name.startswith('tiktok') and name.endswith('.txt') and (BASE_DIR/'static'/'verify'/name).is_file():
        return FileResponse(BASE_DIR/'static'/'verify'/name,media_type='text/plain')
    token,ext=(name.rsplit('.',1)+[''])[:2]
    path=social_publish.public_file(token)
    if not path: raise HTTPException(404)
    kind={'mp4':'video/mp4','m4v':'video/mp4','mov':'video/quicktime'}.get(ext.lower(),'image/jpeg')
    return FileResponse(path,media_type=kind)

@app.get('/api/networks',dependencies=[Depends(require_auth)])
def networks_status(brand:str='infolinense'):
    with social_publish.use_brand(brand): return social_publish.status()

@app.post('/api/networks/tiktok/buffer',dependencies=[Depends(require_auth)])
def networks_buffer_tiktok(data:BufferTikTokIn,brand:str='infolinense'):
    try:
        with social_publish.use_brand(brand): return social_publish.connect_buffer_tiktok(data.token,data.channel_id)
    except social_publish.SocialError as e: raise HTTPException(400,str(e))

@app.post('/api/networks/instagram/buffer',dependencies=[Depends(require_auth)])
def networks_buffer_instagram(data:BufferInstagramIn,brand:str='infolinense'):
    try:
        with social_publish.use_brand(brand): return social_publish.connect_buffer_instagram(data.token,data.channel_id)
    except social_publish.SocialError as e: raise HTTPException(400,str(e))

@app.delete('/api/networks/instagram/buffer',dependencies=[Depends(require_auth)])
def networks_buffer_instagram_disconnect(brand:str='infolinense'):
    with social_publish.use_brand(brand): social_publish.disconnect('buffer_instagram')
    return {'ok':True}

@app.get('/api/networks/{network}/connect',dependencies=[Depends(require_auth)])
def networks_connect(network:str,brand:str='infolinense'):
    with social_publish.use_brand(brand): return _networks_connect(network)
def _networks_connect(network):
    try:
        if network=='meta': return {'url':social_publish.meta_login_url()}
        if network=='tiktok': return {'url':social_publish.tiktok_login_url()}
        if network=='instagram': return {'url':social_publish.instagram_login_url()}
    except social_publish.SocialError as e: raise HTTPException(400,str(e))
    raise HTTPException(404)

def _network_done(error=''):
    return RedirectResponse((PUBLIC_BASE_URL or '')+'/#settings'+('?error='+error if error else ''),status_code=303)

def _oauth_problem(network,message,params):
    """Página clara (no JSON) con todo lo que devolvió la red, para saber qué falta."""
    import html as _h
    from fastapi.responses import HTMLResponse
    extra=''.join(f'<li><b>{_h.escape(k)}</b>: {_h.escape(str(v)[:300])}</li>' for k,v in params.items() if k not in ('code','state') and v)
    db.log('social_error',f'{network}: {message} {dict((k,v) for k,v in params.items() if k not in ("code","state"))}'[:400])
    return HTMLResponse(f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<body style="font-family:system-ui;max-width:640px;margin:40px auto;padding:0 16px;color:#061e5c">
<h1 style="font-size:1.4rem">No se pudo conectar {_h.escape(network)}</h1><p>{_h.escape(message)}</p>
{('<p>Datos que devolvió ' + _h.escape(network) + ':</p><ul>' + extra + '</ul>') if extra else '<p>No devolvió ningún motivo. Suele pasar si se cancela el inicio de sesión o si la app no tiene permisos activos.</p>'}
<p><a href="/#settings">Volver a Ajustes</a></p></body>""",status_code=400)

@app.get('/api/networks/meta/callback')
def meta_callback(request:Request):
    params=dict(request.query_params)
    code=params.get('code','')
    if not code or params.get('error') or params.get('error_code'):
        msg=params.get('error_message') or params.get('error_description') or params.get('error_reason') or params.get('error') or 'Facebook no devolvió la autorización.'
        return _oauth_problem('Facebook',msg,params)
    try: social_publish.meta_complete(code,params.get('state',''))
    except social_publish.SocialError as e: return _oauth_problem('Facebook',str(e),{})
    return _network_done()

@app.get('/api/networks/tiktok/callback')
def tiktok_callback(request:Request):
    params=dict(request.query_params)
    code=params.get('code','')
    if not code or params.get('error'):
        return _oauth_problem('TikTok',params.get('error_description') or params.get('error') or 'TikTok no devolvió la autorización.',params)
    try: social_publish.tiktok_complete(code,params.get('state',''))
    except social_publish.SocialError as e: return _oauth_problem('TikTok',str(e),{})
    return _network_done()

@app.get('/api/networks/instagram/callback')
def instagram_callback(request:Request):
    params=dict(request.query_params)
    code=params.get('code','')
    if not code or params.get('error'):
        return _oauth_problem('Instagram',params.get('error_description') or params.get('error_reason') or params.get('error') or 'Instagram no devolvió la autorización.',params)
    try: social_publish.instagram_complete(code,params.get('state',''))
    except social_publish.SocialError as e: return _oauth_problem('Instagram',str(e),{})
    return _network_done()

@app.get('/api/articles/{aid}/share',dependencies=[Depends(require_auth)])
def share_kit(aid:int):
    """Texto e imágenes para compartir a mano (Facebook personal): no publica nada."""
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    try: urls=[social_publish.public_image(p) for p in social_publish.article_images(a)]
    except social_publish.SocialError as e: raise HTTPException(400,str(e))
    with social_publish.use_brand(a.get('brand') or brands.DEFAULT): text=social_publish.caption(a,5000)
    return {'text':text,'images':urls,'link':a.get('publish_url') or ''}

@app.get('/api/networks/facebook/check',dependencies=[Depends(require_auth)])
def facebook_check(brand:str='infolinense'):
    with social_publish.use_brand(brand):
        return social_publish.facebook_check()

@app.get('/api/networks/facebook/diagnose',dependencies=[Depends(require_auth)])
def facebook_diagnose(brand:str='infolinense',photo_ids:str=''):
    ids = [item.strip() for item in photo_ids.split(',') if item.strip()]
    if len(ids)>2 or any(not re.fullmatch(r'[0-9]{1,30}', item) for item in ids):
        raise HTTPException(400, 'Indica como máximo dos IDs numéricos de fotos, separados por coma.')
    from .facebook_diagnostics import diagnose
    with social_publish.use_brand(brand):
        return diagnose(ids)

@app.get('/api/networks/facebook/audit',dependencies=[Depends(require_auth)])
def facebook_audit():
    from .facebook_publishing import audit
    return {'accounts': audit()}

@app.post('/api/networks/meta/token',dependencies=[Depends(require_auth)])
def meta_token(t:TokenIn,brand:str='infolinense'):
    """Conexión alternativa: pegar el token del Explorador de la API Graph de Meta."""
    try:
        with social_publish.use_brand(brand): page=social_publish.meta_from_user_token(t.token)
    except social_publish.SocialError as e: raise HTTPException(400,str(e))
    return {'ok':True,'name':page.get('name'),'instagram':page.get('instagram_username')}

@app.post('/api/networks/meta/page',dependencies=[Depends(require_auth)])
def meta_page(p:PageIn,brand:str='infolinense'):
    try:
        with social_publish.use_brand(brand): page=social_publish.meta_choose_page(p.page_id)
        return {'ok':True,'name':page.get('name'),'instagram':page.get('instagram_username')}
    except social_publish.SocialError as e: raise HTTPException(400,str(e))

@app.post('/api/networks/{network}/disconnect',dependencies=[Depends(require_auth)])
def networks_disconnect(network:str,brand:str='infolinense'):
    if network not in ('meta','tiktok','instagram'): raise HTTPException(404)
    with social_publish.use_brand(brand): social_publish.disconnect(network)
    return {'ok':True}
class BrandIn(BaseModel):
    templates:dict|None=None; hashtags:str|None=None; sections:list[str]|str|None=None; page:int|None=None
    page_mode:str|None=None; carousel_page:int|None=None; headline_lines:int|None=None; line_chars:int|None=None
class PrefIn(BaseModel): auto_ayto:bool|None=None; auto_canva:bool|None=None
@app.get('/api/prefs',dependencies=[Depends(require_auth)])
def prefs(): return {'auto_ayto':db.get_setting('auto_ayto','1')=='1','auto_canva':db.get_setting('auto_canva','0')=='1'}
@app.put('/api/prefs',dependencies=[Depends(require_auth)])
def prefs_save(p:PrefIn):
    for k,v in p.model_dump(exclude_none=True).items(): db.set_setting(k,'1' if v else '0')
    return prefs()
@app.get('/api/brands',dependencies=[Depends(require_auth)])
def brands_list(): return brands.all_public()
@app.put('/api/brands/{slug}',dependencies=[Depends(require_auth)])
def brands_save(slug:str,b:BrandIn):
    if slug not in brands.BRANDS: raise HTTPException(404)
    try: brands.save_settings(slug,b.model_dump(exclude_none=True))
    except ValueError as e: raise HTTPException(400,str(e))
    return brands.public(slug)
@app.get('/api/sources',dependencies=[Depends(require_auth)])
def list_sources():
    rows=db.rows('SELECT * FROM sources ORDER BY priority DESC')
    perf={r['source_id']:r for r in db.rows("""SELECT source_id,
            SUM(CASE WHEN editorial_priority IN ('urgent','today','this_week','future') OR status='published' THEN 1 ELSE 0 END) useful,
            SUM(CASE WHEN editorial_priority='no_interest' THEN 1 ELSE 0 END) discarded, COUNT(*) total
            FROM candidates WHERE created_at>=datetime('now','-30 day') AND source_id IS NOT NULL GROUP BY source_id""")}
    for r in rows:
        p=perf.get(r['id']) or {}
        r['useful_30'],r['discarded_30'],r['total_30']=p.get('useful') or 0,p.get('discarded') or 0,p.get('total') or 0
        decided=r['useful_30']+r['discarded_30']
        r['poor']=bool(r['active'] and r['discarded_30']>=8 and r['useful_30']<=max(1,decided//10) and not r.get('official'))
    return rows
def validate_source(s):
    url=urlparse(s.url.strip())
    host=(url.hostname or '').lower()
    if url.scheme!='https' or not host or url.username or url.password or host in {'localhost','localhost.localdomain'} or host.endswith(('.local','.internal')):
        raise HTTPException(400,'La fuente debe tener una URL HTTPS pública')
    try:
        if not ipaddress.ip_address(host).is_global: raise HTTPException(400,'No se permiten direcciones privadas')
    except ValueError: pass
    if s.kind not in ('rss','html','bop','procurement','social','edictos') or not 0<=s.priority<=100 or not s.name.strip() or len(s.name)>120:
        raise HTTPException(400,'Revisa el nombre, tipo y prioridad de la fuente')
    if s.kind=='social' and host not in ('facebook.com','www.facebook.com','instagram.com','www.instagram.com'):
        raise HTTPException(400,'Las fuentes sociales aceptan páginas de Facebook o Instagram')
    if s.kind=='social' and not url.path.strip('/'):
        raise HTTPException(400,'Indica la página o cuenta pública')
    if s.kind=='procurement' and host!='contratos.gobierto.es':
        raise HTTPException(400,'El extractor de licitaciones corresponde a Gobierto')
    if s.kind=='bop' and host not in ('bopcadiz.es','www.bopcadiz.es'):
        raise HTTPException(400,'El extractor del BOP corresponde a Cádiz')
    brand=s.brand if s.brand in brands.BRANDS else brands.DEFAULT
    local=1 if brand!=brands.DEFAULT else int(s.local_scope)  # fuentes propias del medio: todo lo que publican interesa
    return s.name.strip(),s.url.strip(),s.kind,s.priority,int(s.official),local,brand
@app.post('/api/sources',dependencies=[Depends(require_auth)])
def add_source(s:SourceIn):
    values=validate_source(s)
    try:
        sid=db.exec_('INSERT INTO sources(name,url,kind,priority,official,local_scope,brand) VALUES(?,?,?,?,?,?,?)',values)
        if s.kind=='social': db.exec_("UPDATE sources SET network=? WHERE id=?",('instagram' if 'instagram.com' in s.url else 'facebook',sid))
        return {'id':sid}
    except Exception as e: raise HTTPException(400,str(e))
@app.put('/api/sources/{sid}',dependencies=[Depends(require_auth)])
def edit_source(sid:int,s:SourceIn):
    if not db.row('SELECT id FROM sources WHERE id=?',(sid,)): raise HTTPException(404)
    values=validate_source(s)
    try:
        db.exec_('''UPDATE sources SET name=?,url=?,kind=?,priority=?,official=?,local_scope=?,brand=?,
                   last_checked_at=NULL,last_error=NULL WHERE id=?''',(*values,sid))
    except Exception as e: raise HTTPException(400,str(e))
    return {'ok':True}
@app.delete('/api/sources/{sid}',dependencies=[Depends(require_auth)])
def delete_source(sid:int):
    if not db.row('SELECT id FROM sources WHERE id=?',(sid,)): raise HTTPException(404)
    db.exec_('DELETE FROM sources WHERE id=?',(sid,))
    return {'ok':True}
@app.post('/api/sources/{sid}/toggle',dependencies=[Depends(require_auth)])
def toggle_source(sid:int):
    if not db.row('SELECT id FROM sources WHERE id=?',(sid,)): raise HTTPException(404)
    db.exec_('UPDATE sources SET active=CASE active WHEN 1 THEN 0 ELSE 1 END WHERE id=?',(sid,))
    return {'ok':True}
@app.post('/api/sources/{sid}/check',dependencies=[Depends(require_auth)])
def check_source(sid:int):
    if not db.row('SELECT id FROM sources WHERE id=?',(sid,)): raise HTTPException(404)
    return sources.probe_source(sid)
@app.get('/api/templates',dependencies=[Depends(require_auth)])
def list_templates():
    return [{'id':canva.TEMPLATE_ID,'name':'Plantilla de noticias Canva','format':'4:5','active':bool(canva.ready() and canva.connected()),'type':'canva','url':'https://www.canva.com/brand/brand-templates/'+canva.TEMPLATE_ID}] if canva.TEMPLATE_ID else []
@app.post('/api/templates/{tid}/activate',dependencies=[Depends(require_auth)])
def activate_template(tid:str):
    raise HTTPException(410,'La única plantilla es la de Canva; se administra en Canva')
@app.post('/api/templates/upload',dependencies=[Depends(require_auth)])
async def upload_template():
    raise HTTPException(410,'Las plantillas se editan en Canva; no se admiten archivos PPTX')

# ---------------------------------------------------------------- Redacción IA (bandeja móvil) y producciones especiales
from . import newsroom
class DiscardIn(BaseModel): reason:str='otro'; note:str=''
class RedoIn(BaseModel): part:str; instructions:str=''
class StateIn(BaseModel): state:str
class InboxSettingsIn(BaseModel): threshold:int|None=None

@app.get('/api/inbox',dependencies=[Depends(require_auth)])
def inbox_list(brand:str=''):
    items=newsroom.inbox(brand)
    return {'items':items,'reasons':newsroom.DISCARD_REASONS,'parts':newsroom.REDO_PARTS,
            'manual_mode':db.get_setting('manual_mode','1')=='1','ai':ai.AI_ENABLED,
            'specials':len([s for s in newsroom.specials() if s['status']=='propuesta'])}
@app.get('/api/inbox/settings',dependencies=[Depends(require_auth)])
def inbox_settings():
    from . import muse
    return {'threshold':int(db.get_setting('inbox_notify_threshold','5') or 5),'muse':muse.status()}
@app.put('/api/inbox/settings',dependencies=[Depends(require_auth)])
def inbox_settings_set(body:InboxSettingsIn):
    if body.threshold is not None: db.set_setting('inbox_notify_threshold',str(max(1,min(50,body.threshold))))
    return inbox_settings()
@app.get('/api/inbox/{aid}',dependencies=[Depends(require_auth)])
def inbox_detail(aid:int):
    d=newsroom.detail(aid)
    if not d: raise HTTPException(404,'Noticia no encontrada')
    return d
@app.post('/api/inbox/{aid}/approve',dependencies=[Depends(require_auth)])
def inbox_approve(aid:int):
    """APROBAR: la noticia queda programada de verdad (web y redes conectadas) a la hora que conviene. No se vuelve a pedir permiso."""
    newsroom._ensure()
    a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404,'Noticia no encontrada')
    if a['status'] in ('published','publishing'): raise HTTPException(400,'Ya está publicada')
    if a['status']=='approved' and a.get('scheduled_at'): return {'ok':True,'scheduled_at':a['scheduled_at'],'reason':'Ya estaba programada','moved':[]}
    if a['status'] not in ('draft','review_ready','approved'): raise HTTPException(400,'Esta noticia no está en la bandeja')
    if not (a.get('headline') or '').strip() or len((a.get('body') or '').strip())<120: raise HTTPException(400,'Falta el titular o el texto')
    if not newsroom.has_cover(a):
        if canva.ready() and canva.connected() and a.get('image_local'):
            try: newsroom.rebuild_cover(aid)
            except Exception as e: raise HTTPException(400,'No se pudo crear la portada en Canva: '+str(e)[:200])
            a=db.row('SELECT * FROM articles WHERE id=?',(aid,))
        if not newsroom.has_cover(a): raise HTTPException(400,'Falta la portada terminada. Pulsa REHACER → Portada o sube la imagen final en el editor.')
    c=db.row('SELECT * FROM candidates WHERE id=?',(a.get('candidate_id'),)) or {}
    when,why=newsroom.slot_for(a,c)
    prev,prev_sched=a['status'],a.get('scheduled_at')
    r=schedule_article(aid,ScheduleIn(at=when.isoformat()))
    db.exec_('UPDATE articles SET schedule_auto=1 WHERE id=?',(aid,))
    moved=newsroom.make_room(aid,when,a.get('brand')) if newsroom.editorial_class(a,c) in ('ultima_hora','relevante') else []
    newsroom.record(aid,'approve',why,'',prev,c.get('status'),prev_sched)
    db.log('newsroom','Noticia %s aprobada: %s (%s)'%(aid,r['scheduled_at'],why))
    return {'ok':True,'scheduled_at':r['scheduled_at'],'networks':r['networks'],'web':r['publish_web'],'reason':why,'moved':moved}
@app.post('/api/inbox/{aid}/discard',dependencies=[Depends(require_auth)])
def inbox_discard(aid:int,body:DiscardIn):
    try: return newsroom.discard(aid,body.reason,body.note)
    except LookupError as e: raise HTTPException(404,str(e))
    except ValueError as e: raise HTTPException(400,str(e))
@app.post('/api/inbox/{aid}/undo',dependencies=[Depends(require_auth)])
def inbox_undo(aid:int):
    try: return newsroom.undo(aid)
    except LookupError as e: raise HTTPException(404,str(e))
    except ValueError as e: raise HTTPException(400,str(e))
@app.post('/api/inbox/{aid}/redo',dependencies=[Depends(require_auth)])
def inbox_redo(aid:int,body:RedoIn):
    try:
        if body.part=='photo':
            out=newsroom.redo_photo(aid,body.instructions); newsroom.cover_in_background(aid)
        elif body.part=='cover':
            out=newsroom.rebuild_cover(aid)
        else:
            if not ai.AI_ENABLED: raise HTTPException(400,'La IA no está configurada en Railway: no se puede rehacer el texto')
            out=newsroom.redo_text(aid,body.part,body.instructions); newsroom.cover_in_background(aid)
    except LookupError as e: raise HTTPException(404,str(e))
    except ai.AIProviderError as e: raise HTTPException(502,str(e)[:300])
    except ValueError as e: raise HTTPException(400,str(e))
    return {'ok':True,'result':out,'card':newsroom.detail(aid)}
@app.post('/api/inbox/{aid}/versions/{vid}/restore',dependencies=[Depends(require_auth)])
def inbox_restore(aid:int,vid:int):
    try: newsroom.restore(aid,vid)
    except LookupError as e: raise HTTPException(404,str(e))
    newsroom.cover_in_background(aid)
    return newsroom.detail(aid)
@app.get('/api/specials',dependencies=[Depends(require_auth)])
def specials_list(all:int=0): return newsroom.specials(bool(all))
@app.post('/api/specials/{sid}/state',dependencies=[Depends(require_auth)])
def specials_state(sid:int,body:StateIn):
    try: return newsroom.set_special_state(sid,body.state)
    except LookupError as e: raise HTTPException(404,str(e))
    except ValueError as e: raise HTTPException(400,str(e))
@app.post('/api/specials/{sid}/prompt',dependencies=[Depends(require_auth)])
def specials_prompt(sid:int):
    newsroom.build_prompt(sid)
    return db.row('SELECT id,prompt,prompt_state,prompt_error FROM special_productions WHERE id=?',(sid,))
@app.get('/api/specials/{sid}/resources',dependencies=[Depends(require_auth)])
def specials_resources(sid:int):
    from fastapi.responses import Response
    try: data,name=newsroom.special_resources_zip(sid)
    except LookupError as e: raise HTTPException(404,str(e))
    return Response(data,media_type='application/zip',headers={'Content-Disposition':'attachment; filename="%s"'%name})
@app.get('/api/calendar',dependencies=[Depends(require_auth)])
def calendar(brand:str=''):
    """Todo lo aprobado y programado, por orden de salida (para mover, cancelar o publicar ya)."""
    newsroom._ensure()
    rows=db.rows("""SELECT a.id,a.brand,a.headline,a.section,a.scheduled_at,a.scheduled_networks,a.scheduled_web,a.schedule_error,a.schedule_auto,a.format_level
                    FROM articles a WHERE a.status='approved' AND COALESCE(a.scheduled_at,'')!='' ORDER BY a.scheduled_at""")
    rows=_bf(rows,brand)
    for r in rows: r['family']=layout.family_for(r.get('section') or '',r.get('headline') or '')[0]
    return rows
@app.post('/api/calendar/{aid}/cancel',dependencies=[Depends(require_auth)])
def calendar_cancel(aid:int):
    """Cancelar la programación: vuelve a la bandeja sin perder nada."""
    a=db.row('SELECT status FROM articles WHERE id=?',(aid,))
    if not a: raise HTTPException(404)
    if a['status']!='approved': raise HTTPException(400,'Solo se cancela lo programado y aún no publicado')
    db.exec_("UPDATE articles SET status='review_ready',scheduled_at=NULL,schedule_error=NULL,schedule_auto=0,updated_at=CURRENT_TIMESTAMP WHERE id=?",(aid,))
    newsroom.record(aid,'cancel','calendar','','approved')
    return {'ok':True}

@app.get('/media/render/{aid}.png',dependencies=[Depends(require_auth)])
def render_file(aid:int):
    p=RENDER_DIR/f'article_{aid}.png'
    exported=db.row('SELECT exported FROM canva_designs WHERE article_id=?',(aid,))
    if not p.is_file() or not exported or not exported['exported']: raise HTTPException(404,'Exporta primero el diseño en Canva')
    return FileResponse(p,media_type='image/png',headers={'Cache-Control':'no-store'})
@app.get('/sw.js')
def service_worker(): return FileResponse(BASE_DIR/'static'/'sw.js',media_type='application/javascript',headers={'Service-Worker-Allowed':'/','Cache-Control':'no-cache'})
@app.get('/manifest.webmanifest')
def manifest(): return FileResponse(BASE_DIR/'static'/'manifest.webmanifest',media_type='application/manifest+json')
@app.get('/icon-{size}.png')
def app_icon(size:int):
    if size not in (192,512): raise HTTPException(404)
    return FileResponse(BASE_DIR/'static'/f'icon-{size}.png',media_type='image/png')
app.mount('/static',StaticFiles(directory=BASE_DIR/'static'),name='static')
@app.get('/')
def index(): return FileResponse(BASE_DIR/'static'/'index.html')

@app.get('/{prefix}/{name}')
def prefixed_verification(prefix:str,name:str):
    """Archivo de verificación de TikTok bajo cualquier prefijo (p. ej. /terminos/tiktokXXX.txt)."""
    return root_verification(name)

@app.get('/{name}')
def root_verification(name:str):
    """Archivo de verificación de TikTok en la raíz (si se verificó la dirección principal)."""
    if social_publish.TIKTOK_VERIFY_FILE and name==social_publish.TIKTOK_VERIFY_FILE:
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(social_publish.TIKTOK_VERIFY_CONTENT)
    f=BASE_DIR/'static'/'verify'/name  # archivos de verificación guardados en el proyecto
    if name.startswith('tiktok') and name.endswith('.txt') and '/' not in name and f.is_file():
        return FileResponse(f,media_type='text/plain')
    raise HTTPException(404)

def scheduler_loop():
    time.sleep(8)
    while True:
        try:
            r=sources.scan_all()
            if not r.get('busy'):
                if AUTO_PIPELINE: pipeline.auto_process(r['added'])
                try: social.scan()
                except Exception as e: db.log('social_error',str(e)[:250])
                planner.rebuild_schedule()
                pipeline.queue_useful_pending()
        except Exception as e: db.log('scheduler_error',str(e)[:250])
        try: storage.cleanup(deep=storage.free_bytes()<storage.LOW)
        except Exception as e: db.log('storage_error',str(e)[:250])
        try: videos.cleanup()
        except Exception as e: db.log('storage_error',str(e)[:250])
        try: efemerides.daily()
        except Exception as e: db.log('efemerides_error',str(e)[:250])
        try: agenda.remind()
        except Exception as e: db.log('agenda_error',str(e)[:250])
        try:  # cifras de Instagram y Facebook cada 3 horas
            last=db.get_setting('stats_refreshed_at','')
            if not last or (datetime.now(timezone.utc)-datetime.fromisoformat(last)).total_seconds()>3*3600: stats.refresh()
        except Exception as e: db.log('stats_error',str(e)[:250])
        # De 12:45 a 15:15 el Ayuntamiento publica lo del día: se busca cada 10 minutos
        t=datetime.now(MADRID); m=t.hour*60+t.minute
        time.sleep(600 if 765<=m<=915 else max(15,SCAN_INTERVAL_MINUTES)*60)
def restore_final_covers():
    """Deshace la portada recortada de la 7.3.8: vuelve a ser la imagen terminada."""
    from PIL import Image
    from uuid import uuid4
    for a in db.rows("SELECT id,render_path FROM articles WHERE image_kind='final_crop'"):
        try:
            p=Path(a.get('render_path') or '')
            if not p.is_file(): continue
            UPLOAD_DIR.mkdir(parents=True,exist_ok=True)
            photo=UPLOAD_DIR/(uuid4().hex+'.jpg')
            with Image.open(p) as im: _fit_width(im.convert('RGB'),1600).save(photo,'JPEG',quality=90)
            db.exec_("UPDATE articles SET image_local=?,image_kind='final_image' WHERE id=?",(str(photo),a['id']))
        except Exception: continue

def mark_final_images():
    """Noticias sin publicar subidas antes de la 7.4.4 cuya «foto» es la imagen terminada de Canva:
    se marcan para que la web no la use de portada."""
    db.exec_("""UPDATE articles SET image_kind='final_image'
                WHERE status!='published' AND image_kind='user_upload' AND image_source='Redacción'
                  AND COALESCE(render_path,'')!=''
                  AND id IN (SELECT article_id FROM canva_designs WHERE design_id='upload')""")

@app.on_event('startup')
def _backup_before_release():
    """Copia de seguridad de la base de datos antes de los cambios de esta versión (una por versión, si hay espacio)."""
    import sqlite3, shutil
    from .config import DB_PATH, DATA_DIR
    try:
        src=Path(DB_PATH)
        if not src.is_file(): return
        dest_dir=Path(DATA_DIR)/'backups'; dest_dir.mkdir(parents=True,exist_ok=True)
        dest=dest_dir/('antes-de-%s.db'%VERSION)
        if dest.exists() or shutil.disk_usage(dest_dir).free<src.stat().st_size*3: return
        with closing(sqlite3.connect(str(src))) as a, closing(sqlite3.connect(str(dest))) as b: a.backup(b)
        for old in sorted(dest_dir.glob('antes-de-*.db'),key=lambda p:p.stat().st_mtime)[:-3]: old.unlink()  # se guardan las 3 últimas
        db.log('backup','Copia de seguridad guardada: %s'%dest.name)
    except Exception as e: db.log('backup_error',str(e)[:200])
def startup():
    _backup_before_release()
    try: newsroom._ensure()
    except Exception as e: db.log('newsroom_error',str(e)[:200])
    for ensure in (videos._ensure, efemerides.ensure):  # tablas nuevas antes de la primera petición
        try: ensure()
        except Exception as e: db.log('startup_error',str(e)[:200])
    try:  # imágenes terminadas subidas que se perdieron al guardar el texto (7.8.2): se recuperan
        for r in db.rows("""SELECT a.id FROM articles a JOIN canva_designs d ON d.article_id=a.id AND d.design_id='upload'
                            WHERE a.status NOT IN ('published','rejected') AND COALESCE(a.render_path,'')=''"""):
            f=RENDER_DIR/f"article_{r['id']}.png"
            if f.is_file():
                db.exec_('UPDATE articles SET render_path=? WHERE id=?',(str(f),r['id']))
                db.exec_('UPDATE canva_designs SET exported=1 WHERE article_id=?',(r['id'],))
    except Exception as e: db.log('startup_error',str(e)[:200])
    try:  # fuera del panel lo de Facebook/Instagram que no viene de tus cuentas
        sources.archive_off_topic(); social.cleanup()
    except Exception as e: db.log('startup_error',str(e)[:200])
    def _boot_learning():
        try:
            from . import gazetteer
            gazetteer.load()  # nomenclátor de lugares (Wikidata), se guarda 30 días
            if not db.get_setting('learn_reset_77',''):  # aprendizaje por contexto: se olvida la lista de palabras antigua
                learn.reset_auto(); db.set_setting('learn_reset_77','1')
        except Exception as e: db.log('learn_error',str(e)[:200])
    threading.Thread(target=_boot_learning,daemon=True).start()
    threading.Thread(target=lambda: storage.cleanup(deep=storage.free_bytes()<storage.LOW),daemon=True).start()
    try: restore_final_covers()
    except Exception as e: db.log('cover_fix_error',str(e)[:250])
    try: mark_final_images()
    except Exception as e: db.log('cover_fix_error',str(e)[:250])
    try: social_publish.cleanup_expired_public_media()
    except Exception as e: db.log('media_cleanup_error',str(e)[:250])
    if os.getenv('DISABLE_SCHEDULER','false').lower() not in {'1','true','yes'}:
        threading.Thread(target=scheduler_loop,daemon=True).start()
        threading.Thread(target=publish_loop,daemon=True).start()
        threading.Thread(target=newsroom.loop,daemon=True).start()
        try: planner.rebuild_schedule()  # reparte lo pendiente con la parrilla actual
        except Exception as e: db.log('schedule_error',str(e)[:250])
        try: pipeline.queue_useful_pending()
        except Exception as e: db.log('auto_draft_error',str(e)[:250])

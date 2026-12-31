import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

_temp = tempfile.TemporaryDirectory()
os.environ.setdefault('DATA_DIR', _temp.name)
os.environ.setdefault('DB_PATH', str(Path(_temp.name) / 'newsroom.sqlite'))
for _k, _v in (('RENDER_DIR', 'renders'), ('UPLOAD_DIR', 'uploads'), ('TEMPLATE_DIR', 'templates')):
    os.environ.setdefault(_k, str(Path(_temp.name) / _v))
    Path(os.environ[_k]).mkdir(parents=True, exist_ok=True)

from PIL import Image  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from app import db, main, newsroom, social_publish as sp  # noqa: E402
from app.config import RENDER_DIR, UPLOAD_DIR  # noqa: E402

TZ = ZoneInfo('Europe/Madrid')
BODY = ('El Ayuntamiento de La Línea ha adjudicado las obras de mejora de la calle Real por 240.000 euros, según el BOP de Cádiz.\n\n'
        'Los trabajos durarán cuatro meses y empezarán en febrero.\n\nLa empresa adjudicataria deberá mantener el acceso a los comercios.')


class NewsroomTests(unittest.TestCase):
    def setUp(self):
        db.init_db(); sp.init_tables(); newsroom._ensure(); main.alerts._ensure()
        for t in ('social_posts', 'articles', 'candidates', 'editorial_decisions', 'article_versions', 'special_productions', 'canva_designs', 'alerts_sent'):
            db.exec_('DELETE FROM ' + t)
        photo = Path(UPLOAD_DIR) / 'p.jpg'; Image.new('RGB', (80, 100)).save(photo)
        self.cid = db.exec_("INSERT INTO candidates(title,url,status,score,editorial_priority) VALUES('Obras en la calle Real','https://x/1','draft',70,'this_week')")
        self.aid = db.exec_('''INSERT INTO articles(candidate_id,headline,subtitle,body,status,image_local,section,sources_json)
                               VALUES(?,?,?,?,?,?,?,?)''', (self.cid, 'Adjudicadas las obras de la calle Real por 240.000 euros', 'Cuatro meses de trabajos',
                                                            BODY, 'draft', str(photo), 'OBRAS', '[{"name":"BOP","url":"https://bopcadiz.es/x"}]'))

    def _cover(self, aid=None):
        aid = aid or self.aid
        p = Path(RENDER_DIR) / f'article_{aid}.png'; Image.new('RGB', (108, 135)).save(p)
        db.exec_('UPDATE articles SET render_path=? WHERE id=?', (str(p), aid))
        db.exec_("INSERT OR REPLACE INTO canva_designs(article_id,design_id,url,exported,content_hash) VALUES(?,'d','',1,'h')", (aid,))

    # --- formato editorial
    def test_most_news_is_cover_and_specials_need_real_reasons(self):
        a = db.row('SELECT * FROM articles WHERE id=?', (self.aid,))
        self.assertEqual(newsroom.classify(a, {'score': 70})[0], 'portada')
        self.assertEqual(newsroom.classify({'headline': 'Recorrido y horarios de la cabalgata de Reyes', 'body': 'La cabalgata hará este recorrido por el centro.'})[0], 'carrusel')
        self.assertEqual(newsroom.classify({'headline': 'Qué cambia con la nueva ordenanza de terrazas', 'body': 'x'})[0], 'carrusel')
        video = {'headline': 'La Línea celebra el centenario de su Feria', 'body': 'Cien años de historia.', 'section': 'PATRIMONIO'}
        self.assertEqual(newsroom.classify(video, {'score': 60})[0], 'video')
        # «centenario» con poca relevancia y fuera de Patrimonio no basta para un vídeo
        self.assertNotEqual(newsroom.classify(dict(video, section='CIUDAD'), {'score': 40})[0], 'video')

    # --- bandeja
    def test_inbox_lists_ready_drafts_with_card_fields(self):
        items = newsroom.inbox()
        self.assertEqual([i['id'] for i in items], [self.aid])
        it = items[0]
        for k in ('headline', 'subtitle', 'section', 'detected_ago', 'level', 'urgency', 'summary', 'verification', 'has_cover'):
            self.assertIn(k, it)
        self.assertEqual(it['verification'], 'verificada')  # BOP = fuente oficial
        self.assertFalse(it['has_cover'])
        # las cáscaras vacías del modo lanzador no salen
        db.exec_("INSERT INTO articles(candidate_id,headline,body,status) VALUES(NULL,'','', 'draft')")
        self.assertEqual(len(newsroom.inbox()), 1)

    def test_clean_photo_is_never_a_cover(self):
        db.exec_("UPDATE articles SET image_kind='web_photo' WHERE id=?", (self.aid,))
        a = db.row('SELECT * FROM articles WHERE id=?', (self.aid,))
        self.assertFalse(newsroom.has_cover(a))
        with patch.object(main.canva, 'ready', return_value=False):
            with self.assertRaises(HTTPException) as e:
                main.inbox_approve(self.aid)
        self.assertIn('portada', e.exception.detail)
        self.assertEqual(db.row('SELECT status FROM articles WHERE id=?', (self.aid,))['status'], 'draft')

    # --- aprobar
    def test_approve_schedules_for_real_and_can_be_undone(self):
        self._cover()
        with patch.object(sp, 'connected_networks', return_value=[]):
            r = main.inbox_approve(self.aid)
        a = db.row('SELECT status,scheduled_at,schedule_auto FROM articles WHERE id=?', (self.aid,))
        self.assertEqual((a['status'], a['schedule_auto']), ('approved', 1))
        self.assertTrue(a['scheduled_at'])
        self.assertGreater(datetime.fromisoformat(a['scheduled_at']), datetime.now(TZ))
        self.assertEqual(newsroom.inbox(), [])  # desaparece de la bandeja
        self.assertTrue(r['reason'])
        newsroom.undo(self.aid)
        a = db.row('SELECT status,scheduled_at FROM articles WHERE id=?', (self.aid,))
        self.assertEqual((a['status'], a['scheduled_at']), ('draft', None))
        self.assertEqual(len(newsroom.inbox()), 1)

    def test_breaking_news_goes_now_and_ordinary_items_make_room(self):
        now = datetime(2027, 1, 4, 9, 50, tzinfo=TZ)
        a = db.row('SELECT * FROM articles WHERE id=?', (self.aid,))
        when, why = newsroom.slot_for(dict(a, headline='Última hora: incendio en un edificio de la calle Real'), {'editorial_priority': 'urgent'}, now=now)
        self.assertLessEqual((when - now).total_seconds(), 300)
        # relevante: primera franja libre (10:00), aunque otra franja rinda más
        when, why = newsroom.slot_for(a, {'editorial_priority': 'today'}, now=now)
        self.assertEqual(when.strftime('%H:%M'), '10:00')
        # una ordinaria automática a las 10:00 se aparta si entra algo importante; la fijada a mano no
        other = db.exec_("INSERT INTO articles(headline,body,status,scheduled_at,schedule_auto) VALUES('o',?,'approved','2027-01-04T10:00+01:00',1)", (BODY,))
        fixed = db.exec_("INSERT INTO articles(headline,body,status,scheduled_at,schedule_auto) VALUES('f',?,'approved','2027-01-04T10:10+01:00',0)", (BODY,))
        moved = newsroom.make_room(self.aid, datetime(2027, 1, 4, 10, 0, tzinfo=TZ), 'infolinense')
        self.assertEqual([m['id'] for m in moved], [other])
        self.assertEqual(db.row('SELECT scheduled_at FROM articles WHERE id=?', (fixed,))['scheduled_at'], '2027-01-04T10:10+01:00')

    def test_ordinary_news_uses_best_real_slot(self):
        now = datetime(2027, 1, 4, 7, 0, tzinfo=TZ)
        table = {'overall': {'19:30': 2.5, '08:30': 0.5}, 'by_section': {}, 'samples': 40}
        a = db.row('SELECT * FROM articles WHERE id=?', (self.aid,))
        with patch.object(newsroom, 'engagement_table', return_value=(table, 'Muse')):
            when, why = newsroom.slot_for(a, {'editorial_priority': 'this_week'}, now=now)
        self.assertEqual(when.strftime('%H:%M'), '19:30')
        self.assertIn('Muse', why)

    # --- eliminar
    def test_discard_keeps_record_learns_and_undo_restores(self):
        with patch('app.learn.learn_from', return_value=['Castelldefels']) as learn:
            r = newsroom.discard(self.aid, 'no_linea')
        learn.assert_called_once_with(self.cid)
        self.assertEqual(r['learned'], ['Castelldefels'])
        self.assertEqual(db.row('SELECT status FROM articles WHERE id=?', (self.aid,))['status'], 'rejected')
        self.assertEqual(db.row('SELECT status FROM candidates WHERE id=?', (self.cid,))['status'], 'archived')
        self.assertEqual(newsroom.inbox(), [])
        newsroom.undo(self.aid)
        self.assertEqual(db.row('SELECT status FROM articles WHERE id=?', (self.aid,))['status'], 'draft')
        self.assertEqual(db.row('SELECT status FROM candidates WHERE id=?', (self.cid,))['status'], 'draft')
        with self.assertRaises(ValueError):
            newsroom.undo(self.aid)  # ya no queda nada que deshacer

    def test_quality_reasons_do_not_teach_the_radar(self):
        with patch('app.learn.learn_from') as learn:
            newsroom.discard(self.aid, 'mal_enfoque')
        learn.assert_not_called()

    # --- rehacer
    def test_redo_headline_keeps_body_and_saves_version(self):
        reply = ({'headline': 'La calle Real tendrá obras durante cuatro meses', 'subtitle': 'otro', 'body': 'otro cuerpo'}, 'test', False)
        with patch('app.ai.ask_json', return_value=reply):
            out = newsroom.redo_text(self.aid, 'headline', 'más directo')
        a = db.row('SELECT headline,subtitle,body FROM articles WHERE id=?', (self.aid,))
        self.assertEqual(a['headline'], 'La calle Real tendrá obras durante cuatro meses')
        self.assertEqual((a['subtitle'], a['body']), ('Cuatro meses de trabajos', BODY))
        v = newsroom.versions(self.aid)
        self.assertEqual(len(v), 1)
        newsroom.restore(self.aid, v[0]['id'])
        self.assertEqual(db.row('SELECT headline FROM articles WHERE id=?', (self.aid,))['headline'], 'Adjudicadas las obras de la calle Real por 240.000 euros')
        self.assertTrue(out['headline'])

    # --- producciones especiales
    def test_special_production_has_full_prompt_and_states(self):
        db.exec_("UPDATE articles SET headline='Recorrido de la cabalgata de Reyes por el centro' WHERE id=?", (self.aid,))
        with patch('app.alerts.notify', return_value=0) as notify, patch('app.ai.AI_ENABLED', False):
            newsroom.tick()
        a = db.row('SELECT format_level FROM articles WHERE id=?', (self.aid,))
        self.assertEqual(a['format_level'], 'carrusel')
        sps = newsroom.specials()
        self.assertEqual(len(sps), 1)
        sp_ = sps[0]
        self.assertEqual(sp_['prompt_state'], 'fallback')
        for section in ('Gancho de la primera diapositiva', 'Tipografías y colores exactos', '#1F5EFF', 'Poppins', 'BOP'):
            self.assertIn(section, sp_['prompt'])
        self.assertTrue(any(c.args[0] == 'special' for c in notify.call_args_list))
        newsroom.set_special_state(sp_['id'], 'produccion')
        data, name = newsroom.special_resources_zip(sp_['id'])
        self.assertTrue(data.startswith(b'PK') and name.endswith('.zip'))
        # la noticia sigue en la bandeja como portada informativa
        self.assertEqual(len(newsroom.inbox()), 1)

    def test_pending_alert_is_grouped(self):
        for i in range(5):
            db.exec_("INSERT INTO articles(headline,body,status) VALUES(?,?,'draft')", ('Noticia %d de prueba' % i, BODY))
        with patch('app.alerts.notify', return_value=1) as notify, patch('app.ai.AI_ENABLED', False):
            newsroom.tick(); newsroom.tick()
        pend = [c for c in notify.call_args_list if c.args[0] == 'pending']
        self.assertEqual(len({c.kwargs.get('key') for c in pend}), 1)  # mismo aviso agrupado, no uno por noticia


if __name__ == '__main__':
    unittest.main()

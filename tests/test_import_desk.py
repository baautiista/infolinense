"""Prueba aislada del importador y el esquema SQLite sin arrancar los trabajos de producción."""
import ast, json, re, sys, tempfile, types, unittest
from pathlib import Path
from datetime import datetime, timezone
from fastapi import HTTPException
from pydantic import BaseModel

root=Path(__file__).resolve().parents[1]
def load_module(name, replacements):
    scope=types.ModuleType(name)
    src=(root/'app'/f'{name}.py').read_text()
    for old,new in replacements.items():
        src=src.replace(old,new)
    exec(src,scope.__dict__)
    return scope

class ImportTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db=load_module('db',{'from .config import DB_PATH':'DB_PATH='+repr(tmp.name+'/test.sqlite')})
        db.init_db()
        brands=load_module('brands',{'from . import db':''})
        brands.db=db
        layout=types.SimpleNamespace(normalize_section=lambda *a:'Ciudad')
        tree=ast.parse((root/'app/main.py').read_text())
        names={'parse_batch','_import_draft','_brand_by_name','BatchIn','import_chatgpt'}
        nodes=[]
        for node in tree.body:
            if getattr(node,'name',None) in names:
                node.decorator_list=[]
                nodes.append(node)
            if isinstance(node,ast.Assign) and getattr(node.targets[0],'id',None)=='_LABELS':
                nodes.append(node)
        self.ns=dict(globals(),db=db,brands=brands,layout=layout)
        exec(compile(ast.Module(nodes,[]),'importer','exec'),self.ns)
        self.db=db
    def send(self,text,create=True):
        return self.ns['import_chatgpt'](self.ns['BatchIn'](text=text,create_new=create))
    def test_batch(self):
        txt='ID: 20261229-01\nUNIDAS: NO\nMEDIO: InfoLinense\nTITULAR: Uno\nTEXTO: La Línea\n---\nID: 20261229-02\nMEDIO: CarnavaLinense\nTITULAR: Dos\nTEXTO: Coplas'
        with self.assertRaises(HTTPException): self.send(txt,False)
        self.assertEqual(self.send(txt)['created'],[1,2])
        self.assertEqual(len(self.send(txt)['errors']),2)
        self.assertEqual(self.db.rows('SELECT brand,status FROM articles ORDER BY id'),[dict(brand=b,status='review_ready') for b in ('infolinense','carnaval')])
        self.assertEqual(self.send('ID: 1\nTITULAR: Cambio',False)['updated'],1)
        self.db.exec_("UPDATE articles SET scheduled_at='2027-01-01' WHERE id=1")
        self.assertEqual(self.send('ID: 1\nTITULAR: Otra',False)['updated'],0)
        self.assertEqual(self.send('ID: 999\nTITULAR: Otra')['created'],[])
        self.assertTrue(self.send(txt.replace('InfoLinense','FeriaLinense'))['errors'])
        with self.assertRaises(HTTPException): self.send(txt+'\nID: 2\nTITULAR: Otro')
    def test_actual_file(self):
        if not sys.argv[-1].endswith('.txt') or not Path(sys.argv[-1]).is_file(): self.skipTest('Sin lote externo')
        txt=Path(sys.argv[-1]).read_text()
        r=self.send(txt)
        self.assertEqual(len(r['created']),4,r)
        self.assertEqual(len(self.send(txt)['errors']),4)

if __name__=='__main__': unittest.main(argv=[sys.argv[0]])

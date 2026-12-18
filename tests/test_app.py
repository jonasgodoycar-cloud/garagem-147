import io, json, os, tempfile, unittest, importlib, threading, time, shutil
from pathlib import Path
from unittest.mock import patch

from services import parse_money


class AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        self.db=root/'test.db';self.photos=root/'fotos';self.backups=root/'backups'
        os.environ['GARAGEM_DB']=str(self.db);os.environ['GARAGEM_PHOTOS']=str(self.photos);os.environ['GARAGEM_BACKUP']=str(self.backups)
        import app as module
        module=importlib.reload(module)
        self.mod=module;self.client=module.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()
        for key in ('GARAGEM_DB','GARAGEM_PHOTOS','GARAGEM_BACKUP'):os.environ.pop(key,None)

    def post_service(self,payload=None,files=None):
        if files is not None:
            data=dict(payload or {});data.update(files)
            return self.client.post('/api/services',data=data,content_type='multipart/form-data')
        return self.client.post('/api/services',json=payload or {})

    def test_money_formats_and_invalid(self):
        expected={'80':8000,'120,5':12050,'120,50':12050,'120.50':12050,'1200':120000,'1.200,50':120050,'1,200.50':120050,'1.200':120000}
        for value,cents in expected.items():self.assertEqual(parse_money(value),cents)
        for value in ('abc','-4','1,234,56','1.234.56','1.234,567'):
            with self.assertRaises(ValueError):parse_money(value)
        self.assertIsNone(parse_money(''))

    def test_empty_photo_validation_and_persistence(self):
        r=self.post_service();self.assertEqual(r.status_code,201)
        good=b'\x89PNG\r\n\x1a\n'+b'bytes'
        r=self.post_service({}, {'photos':(io.BytesIO(good),'x.png')});self.assertEqual(r.status_code,201)
        self.assertEqual(len(list(self.photos.iterdir())),1)
        bad=self.post_service({}, {'photos':(io.BytesIO(b'not image'),'fake.png')});self.assertEqual(bad.status_code,400)
        self.assertEqual(len(self.client.get('/api/services').json),2)
        self.mod.initialize(self.db)
        self.assertEqual(len(self.client.get('/api/services').json),2)

    def test_multipart_without_photos_create_and_update(self):
        r=self.client.post('/api/services',data={'plate':'abc1234','amount':'80'},content_type='multipart/form-data')
        self.assertEqual(r.status_code,201,r.json)
        sid=r.json['id']
        r=self.client.put(f'/api/services/{sid}',data={'plate':'def9876','amount':'90'},content_type='multipart/form-data')
        self.assertEqual(r.status_code,200,r.json)
        item=self.client.get(f'/api/services/{sid}').json
        self.assertEqual(item['plate'],'DEF9876');self.assertEqual(item['amount_cents'],9000)

    def test_each_test_has_isolated_database(self):
        self.assertEqual(self.client.get('/api/services').json,[])

    def test_complete_cancel_reopen_duplicate_and_totals(self):
        a=self.post_service({'plate':'ABC1234','amount':'80'}).json['id']
        b=self.post_service({'plate':'XYZ1234','amount':'40'}).json['id']
        self.assertEqual(self.client.post(f'/api/services/{a}/complete',json={'amount':''}).status_code,200)
        self.assertEqual(self.client.post(f'/api/services/{a}/complete',json={'amount':''}).status_code,409)
        self.assertEqual(self.client.post(f'/api/services/{b}/cancel').status_code,200)
        day=self.client.get('/api/day').json
        self.assertEqual(day['total_cents'],8000);self.assertEqual(day['completed_count'],1)
        self.assertEqual(self.client.post(f'/api/services/{a}/reopen').status_code,200)
        self.assertEqual(self.client.post(f'/api/services/{a}/complete',json={'amount':'90'}).status_code,200)

    def test_closing_upsert(self):
        sid=self.post_service({'amount':'50'}).json['id']
        self.client.post(f'/api/services/{sid}/complete',json={'amount':''})
        day=self.client.get('/api/day').json['date']
        self.client.post('/api/day/close',json={'date':day});self.client.post('/api/day/close',json={'date':day})
        self.assertEqual(len(self.client.get('/api/closings').json),1)

    def test_backup_on_close_includes_database_and_one_shared_photo_copy(self):
        sid=self.post_service().json['id']
        good=b'\x89PNG\r\n\x1a\n'+b'backup-test'
        self.client.put(f'/api/services/{sid}',data={'amount':'12','photos':(io.BytesIO(good),'p.png')},content_type='multipart/form-data')
        day=self.client.get('/api/day').json['date']
        response=self.client.post('/api/day/close',json={'date':day})
        self.assertEqual(response.status_code,200)
        snapshots=list(self.backups.glob('backup-*'))
        self.assertEqual(len(snapshots),1)
        self.assertTrue((snapshots[0]/'garagem.db').is_file())
        self.assertEqual(len(list((self.backups/'fotos').iterdir())),1)
        self.assertFalse((snapshots[0]/'fotos').exists())

    def test_cancel_after_close_marks_stale_and_reclosing_clears_it(self):
        date='2025-06-01'
        stamp=f'{date}T12:00:00-03:00'
        sid=self.post_service().json['id']
        with patch.object(self.mod,'now',return_value=stamp),patch.object(self.mod,'create_backup',return_value=self.backups):
            closed=self.client.post('/api/day/close',json={'date':date})
            self.assertEqual(closed.status_code,200)
            self.assertEqual(self.client.post(f'/api/services/{sid}/cancel').status_code,200)
            stale=self.client.get('/api/day?date='+date).json
            self.assertEqual(stale['state'],'alterado depois do fechamento')
            self.assertEqual(self.client.post('/api/day/close',json={'date':date}).status_code,200)
        fresh=self.client.get('/api/day?date='+date).json
        self.assertEqual(fresh['state'],'fechado')

    def test_backup_retains_30_database_snapshots_and_archives_photos_once(self):
        good=b'\x89PNG\r\n\x1a\n'+b'archive-test'
        self.post_service({}, {'photos':(io.BytesIO(good),'archive.png')})
        for i in range(31):
            (self.backups/f'backup-old-{i:02d}').mkdir(parents=True)
        legacy=self.backups/'backup-old-00'/'fotos'
        legacy.mkdir()
        (legacy/'old-uuid.jpg').write_bytes(b'old-photo')
        self.mod.create_backup()
        snapshots=list(self.backups.glob('backup-*'))
        self.assertEqual(len(snapshots),30)
        self.assertEqual(len(list((self.backups/'fotos').iterdir())),2)
        self.assertEqual((self.backups/'fotos'/'old-uuid.jpg').read_bytes(),b'old-photo')

    def test_restore_backup_database_and_photo(self):
        good=b'\x89PNG\r\n\x1a\n'+b'restore-test'
        self.post_service({}, {'photos':(io.BytesIO(good),'restore.png')})
        snapshot=self.mod.create_backup()
        restored_db=Path(self.tmp.name)/'restored.db'
        restored_photos=Path(self.tmp.name)/'restored-fotos'
        source=self.mod.connect(snapshot/'garagem.db');destination=self.mod.connect(restored_db)
        try:source.backup(destination)
        finally:source.close();destination.close()
        shutil.copytree(self.backups/'fotos',restored_photos)
        db=self.mod.connect(restored_db)
        try:photo=db.execute('SELECT filename FROM photos').fetchone()['filename']
        finally:db.close()
        self.assertEqual((restored_photos/photo).read_bytes(),good)

    def test_backup_failure_is_reported_without_losing_closed_day(self):
        with patch.object(self.mod,'create_backup',side_effect=OSError('disco indisponível')):
            result=self.client.post('/api/day/close',json={'date':'2026-01-02'})
        self.assertEqual(result.status_code,200)
        self.assertIn('backup_error',result.json)
        self.assertEqual(len(self.client.get('/api/closings').json),1)

    def test_rejected_shutdown_writes_do_not_decrement_active_counter(self):
        self.mod._state['closing']=True
        response=self.client.post('/api/services',json={})
        self.assertEqual(response.status_code,503)
        self.assertEqual(self.mod._state['active'],0)

    def test_write_counter_waits_until_admitted_request_finishes(self):
        original=self.mod.create_backup
        self.mod.create_backup=lambda: self.backups.mkdir(exist_ok=True)
        self.mod._state['active']=1
        finished=[]
        def drain():
            time.sleep(.15)
            with self.mod._state['lock']:self.mod._state['active']-=1
        worker=threading.Thread(target=drain);worker.start()
        response=self.client.post('/api/shutdown')
        worker.join(2)
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.mod._state['active'],0)
        self.mod.create_backup=original

    def test_close_connections_context_closes_sqlite_handle(self):
        db=self.mod.connect(self.db)
        with db: db.execute('SELECT 1')
        with self.assertRaises(Exception):db.execute('SELECT 1')

    def test_frontend_contracts_and_local_date_are_present(self):
        with patch.object(self.mod,'local_ip',return_value='192.168.1.2'):
            html=self.client.get('/').get_data(as_text=True)
        self.assertIn('id="open-concluir"',html);self.assertIn('id="open-cancelar"',html)
        self.assertIn(f':{self.mod.PORT}',html)
        js=(Path(self.mod.ROOT)/'static'/'app.js').read_text(encoding='utf-8')
        self.assertIn("function localDate()",js)
        self.assertNotIn("new Date().toISOString().slice(0,10)",js)
        self.assertIn("x.amount_cents==null?'':(x.amount_cents/100)",js)
        self.assertIn('function readableDamage',js)
        self.assertIn("box.className='preview pending-preview'",js)
        self.assertIn("host.querySelectorAll('.pending-preview')",js)
        self.assertIn("if(b.dataset.page==='entrada'&&$('#service-form').elements.id.value)resetForm()",js)
        css=(Path(self.mod.ROOT)/'static'/'style.css').read_text(encoding='utf-8')
        self.assertIn('#notice:not(:empty){position:fixed',css)
        self.assertIn('.hidden{display:none!important}',css)


if __name__=='__main__':unittest.main()
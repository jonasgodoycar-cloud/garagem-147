from flask import Flask, jsonify, request, render_template, send_from_directory
from werkzeug.serving import make_server
from pathlib import Path
from datetime import date
import json, os, socket, threading, time
import shutil
from datetime import datetime
from database import connect, initialize
from services import now, parse_money, money, save_photo, json_value, WORK, DAMAGE

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
DB_PATH = Path(os.environ.get('GARAGEM_DB', DATA / 'garagem.db'))
PHOTO_DIR = Path(os.environ.get('GARAGEM_PHOTOS', DATA / 'fotos'))
BACKUP_DIR = Path(os.environ.get('GARAGEM_BACKUP', DATA / 'backups'))
PORT = int(os.environ.get('PORT', '8147'))
app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024
_state = {'closing': False, 'server': None, 'lock': threading.Lock(), 'active': 0, 'admitted': set()}
initialize(DB_PATH)


@app.before_request
def count_request():
    if request.method in ('POST', 'PUT', 'DELETE'):
        with _state['lock']:
            if _state['closing']:
                return jsonify(error='O sistema está encerrando e não aceita novas gravações.'), 503
            _state['active'] += 1
            request.environ['garagem_write_admitted'] = True


@app.after_request
def done_request(response):
    if request.environ.get('garagem_write_admitted'):
        with _state['lock']:
            _state['active'] -= 1
    return response


def create_backup():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    target = BACKUP_DIR / f'backup-{stamp}'
    target.mkdir()
    backup_db = target / 'garagem.db'
    try:
        source = connect(DB_PATH)
        destination = connect(backup_db)
        try:
            source.backup(destination)
        finally:
            source.close()
            destination.close()
        backup_photos = BACKUP_DIR / 'fotos'
        backup_photos.mkdir(exist_ok=True)
        legacy_photo_dirs = []
        for old_backup in BACKUP_DIR.glob('backup-*'):
            old_photos = old_backup / 'fotos'
            if old_photos.is_dir():
                legacy_photo_dirs.append(old_photos)
                for photo_path in old_photos.iterdir():
                    if photo_path.is_file():
                        destination = backup_photos / photo_path.name
                        if not destination.exists():
                            shutil.copy2(photo_path, destination)
        if PHOTO_DIR.exists():
            for photo_path in PHOTO_DIR.iterdir():
                if photo_path.is_file():
                    destination = backup_photos / photo_path.name
                    if not destination.exists():
                        shutil.copy2(photo_path, destination)
        for old_photos in legacy_photo_dirs:
            shutil.rmtree(old_photos)
        backups = sorted((p for p in BACKUP_DIR.glob('backup-*') if p.is_dir()), key=lambda p: p.name, reverse=True)
        for old in backups[30:]:
            shutil.rmtree(old)
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return target


@app.errorhandler(413)
def too_large(_): return jsonify(error='O envio ultrapassa o limite de 100 MB.'), 413


def data_of(row):
    d = dict(row)
    for key in ('work_json', 'damage_json', 'belongings_json'):
        d[key[:-5]] = json_value(d.pop(key))
    d['amount'] = money(d['amount_cents'])
    d['photos'] = []
    return d


def service_details(db, sid):
    row = db.execute('SELECT * FROM services WHERE id=?', (sid,)).fetchone()
    if not row: return None
    d = data_of(row)
    d['photos'] = [dict(p) for p in db.execute('SELECT id,filename FROM photos WHERE service_id=? ORDER BY id', (sid,))]
    return d


@app.get('/')
def index(): return render_template('index.html', work=WORK, damage=DAMAGE, phone_ip=local_ip(), port=PORT)


def payload_and_uploads():
    if request.mimetype == 'multipart/form-data':
        p = request.form.to_dict()
        for key in ('work', 'damage', 'belongings'):
            p[key] = request.form.getlist(key)
        return p, request.files.getlist('photos')
    if request.is_json:
        return request.get_json(silent=False) or {}, []
    raise ValueError('Envie os dados como JSON ou multipart/form-data.')


@app.get('/api/services')
def list_services():
    status = request.args.get('status', 'em_aberto')
    query = request.args.get('q', '').strip().upper().replace('-', '')
    day = request.args.get('date', '')
    with connect(DB_PATH) as db:
        rows = db.execute('SELECT * FROM services WHERE status=? ORDER BY id DESC', (status,)).fetchall()
        result = []
        for row in rows:
            d = data_of(row)
            if query and query not in (d['plate'] or '').upper().replace('-', ''): continue
            stamp = d['completed_at'] if status == 'concluido' else d['canceled_at']
            if day and not (stamp or '').startswith(day): continue
            result.append(d)
        return jsonify(result)


@app.get('/api/services/<int:sid>')
def get_service(sid):
    with connect(DB_PATH) as db:
        item = service_details(db, sid)
        return (jsonify(item), 200) if item else (jsonify(error='Serviço não encontrado.'), 404)


def normalize_payload(p):
    allowed = {'vehicle_type','entered_at','due_time','customer','phone','model','color','notes','other_work','other_belongings'}
    d = {k: (str(p.get(k, '')).strip() or None) for k in allowed}
    d['plate'] = (str(p.get('plate', '')).strip().upper() or None)
    d['amount_cents'] = parse_money(p.get('amount'))
    d['work_json'] = json.dumps(list(p.get('work') or []) + ([str(p['other_work']).strip()] if str(p.get('other_work','')).strip() else []), ensure_ascii=False)
    d['damage_json'] = json.dumps(p.get('damage') or [], ensure_ascii=False)
    d['belongings_json'] = json.dumps(list(p.get('belongings') or []) + ([str(p['other_belongings']).strip()] if str(p.get('other_belongings','')).strip() else []), ensure_ascii=False)
    return d


@app.post('/api/services')
def create_service():
    try:
        p, uploads = payload_and_uploads()
        d = normalize_payload(p)
        created = []
        db = connect(DB_PATH)
        try:
            cur = db.execute('INSERT INTO services(status,vehicle_type,entered_at,due_time,customer,phone,model,plate,color,amount_cents,notes,work_json,damage_json,belongings_json,other_work,other_belongings,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', ('em_aberto', d['vehicle_type'],d['entered_at'],d['due_time'],d['customer'],d['phone'],d['model'],d['plate'],d['color'],d['amount_cents'],d['notes'],d['work_json'],d['damage_json'],d['belongings_json'],d['other_work'],d['other_belongings'],now()))
            sid = cur.lastrowid
            try:
                total = 0
                for f in uploads:
                    raw = f.read(); total += len(raw)
                    if total > 100 * 1024 * 1024: raise ValueError('O envio ultrapassa o limite de 100 MB.')
                    name = save_photo(raw, PHOTO_DIR); created.append(name)
                    db.execute('INSERT INTO photos(service_id,filename,created_at) VALUES(?,?,?)', (sid,name,now()))
                db.commit()
            except Exception:
                db.rollback()
                for name in created:
                    try: (PHOTO_DIR / name).unlink()
                    except OSError: pass
                raise
        finally:
            db.close()
        return jsonify(id=sid, message='Entrada salva com sucesso.'), 201
    except ValueError as e: return jsonify(error=str(e)), 400


@app.put('/api/services/<int:sid>')
def update_service(sid):
    try:
        p, uploads = payload_and_uploads()
        d = normalize_payload(p); remove = json.loads(p.get('remove_photos','[]')) if isinstance(p.get('remove_photos','[]'), str) else p.get('remove_photos',[])
        created=[]; deleted=[]
        db = connect(DB_PATH)
        try:
            row=db.execute('SELECT status FROM services WHERE id=?',(sid,)).fetchone()
            if not row:return jsonify(error='Serviço não encontrado.'),404
            if row['status']!='em_aberto':return jsonify(error='Somente serviços em aberto podem ser editados.'),409
            photos=db.execute('SELECT id,filename FROM photos WHERE service_id=?',(sid,)).fetchall()
            for photo in photos:
                if str(photo['id']) in [str(v) for v in remove]:
                    deleted.append(photo['filename']);db.execute('DELETE FROM photos WHERE id=?',(photo['id'],))
            db.execute('UPDATE services SET vehicle_type=?,entered_at=?,due_time=?,customer=?,phone=?,model=?,plate=?,color=?,amount_cents=?,notes=?,work_json=?,damage_json=?,belongings_json=?,other_work=?,other_belongings=?,updated_at=? WHERE id=?', (d['vehicle_type'],d['entered_at'],d['due_time'],d['customer'],d['phone'],d['model'],d['plate'],d['color'],d['amount_cents'],d['notes'],d['work_json'],d['damage_json'],d['belongings_json'],d['other_work'],d['other_belongings'],now(),sid))
            try:
                total=0
                for f in uploads:
                    raw=f.read();total+=len(raw)
                    if total>100*1024*1024:raise ValueError('O envio ultrapassa o limite de 100 MB.')
                    name=save_photo(raw,PHOTO_DIR);created.append(name);db.execute('INSERT INTO photos(service_id,filename,created_at) VALUES(?,?,?)',(sid,name,now()))
                db.commit()
            except Exception:
                db.rollback()
                for name in created:
                    try:(PHOTO_DIR/name).unlink()
                    except OSError:pass
                raise
        finally:
            db.close()
        for name in deleted:
            try:(PHOTO_DIR/name).unlink()
            except OSError:pass
        return jsonify(message='Serviço atualizado.')
    except ValueError as e:return jsonify(error=str(e)),400


@app.get('/api/photos/<path:name>')
def photo(name): return send_from_directory(PHOTO_DIR, name)


def mark_stale(db, stamp):
    if stamp: db.execute('UPDATE closings SET stale=1 WHERE date=?', (stamp[:10],))


@app.post('/api/services/<int:sid>/complete')
def complete(sid):
    try: amount = parse_money(request.get_json(force=True).get('amount'))
    except ValueError as e:return jsonify(error=str(e)),400
    with connect(DB_PATH) as db:
        row=db.execute('SELECT status FROM services WHERE id=?',(sid,)).fetchone()
        if not row:return jsonify(error='Serviço não encontrado.'),404
        if row['status']!='em_aberto':return jsonify(error='Este serviço já não está em aberto.'),409
        stamp=now(); db.execute("UPDATE services SET status='concluido',completed_at=?,amount_cents=COALESCE(?,amount_cents),updated_at=? WHERE id=? AND status='em_aberto'",(stamp,amount,stamp,sid));mark_stale(db,stamp)
    return jsonify(message='Serviço concluído.')


@app.post('/api/services/<int:sid>/cancel')
def cancel(sid):
    with connect(DB_PATH) as db:
        row=db.execute('SELECT status FROM services WHERE id=?',(sid,)).fetchone()
        if not row:return jsonify(error='Serviço não encontrado.'),404
        if row['status']!='em_aberto':return jsonify(error='Este serviço já não está em aberto.'),409
        stamp=now();db.execute("UPDATE services SET status='cancelado',canceled_at=?,updated_at=? WHERE id=? AND status='em_aberto'",(stamp,stamp,sid));mark_stale(db,stamp)
    return jsonify(message='Serviço cancelado.')


@app.post('/api/services/<int:sid>/reopen')
def reopen(sid):
    with connect(DB_PATH) as db:
        row=db.execute('SELECT status,completed_at,canceled_at FROM services WHERE id=?',(sid,)).fetchone()
        if not row:return jsonify(error='Serviço não encontrado.'),404
        if row['status']=='em_aberto':return jsonify(error='Este serviço já está em aberto.'),409
        mark_stale(db,row['completed_at'] or row['canceled_at']);db.execute("UPDATE services SET status='em_aberto',updated_at=? WHERE id=?",(now(),sid))
    return jsonify(message='Serviço reaberto.')


def daily_data(db, day):
    rows=db.execute("SELECT * FROM services WHERE status='concluido' AND substr(completed_at,1,10)=? ORDER BY completed_at",(day,)).fetchall()
    total=sum(r['amount_cents'] or 0 for r in rows)
    canceled=db.execute("SELECT COUNT(*) n FROM services WHERE status='cancelado' AND substr(canceled_at,1,10)=?",(day,)).fetchone()['n']
    opened=db.execute("SELECT COUNT(*) n FROM services WHERE status='em_aberto'").fetchone()['n']
    closed=db.execute('SELECT * FROM closings WHERE date=?',(day,)).fetchone()
    return {'date':day,'total_cents':total,'total':money(total),'completed_count':len(rows),'without_value':sum(1 for r in rows if r['amount_cents'] is None),'canceled_count':canceled,'open_count':opened,'state':'aberto' if not closed else ('alterado depois do fechamento' if closed['stale'] else 'fechado'),'items':[{'id':r['id'],'plate':r['plate'],'model':r['model'],'work':json_value(r['work_json']),'amount_cents':r['amount_cents'],'amount':money(r['amount_cents'])} for r in rows]}


@app.get('/api/day')
def day_summary():
    with connect(DB_PATH) as db:return jsonify(daily_data(db,request.args.get('date',date.today().isoformat())))


@app.post('/api/day/close')
def close_day():
    day=request.get_json(force=True).get('date',date.today().isoformat())
    with connect(DB_PATH) as db:
        summary=daily_data(db,day);stamp=now()
        db.execute('INSERT INTO closings(date,total_cents,completed_count,canceled_count,open_count,closed_at,stale,items_json) VALUES(?,?,?,?,?,?,0,?) ON CONFLICT(date) DO UPDATE SET total_cents=excluded.total_cents,completed_count=excluded.completed_count,canceled_count=excluded.canceled_count,open_count=excluded.open_count,closed_at=excluded.closed_at,stale=0,items_json=excluded.items_json',(day,summary['total_cents'],summary['completed_count'],summary['canceled_count'],summary['open_count'],stamp,json.dumps(summary['items'],ensure_ascii=False)))
    try:
        backup_path = str(create_backup())
        return jsonify(message='Dia encerrado.',summary=summary,backup=backup_path)
    except Exception as exc:
        app.logger.exception('Backup do fechamento falhou')
        return jsonify(message='Dia encerrado, mas o backup falhou. Os dados continuam salvos.',summary=summary,backup_error=str(exc)), 200


@app.get('/api/closings')
def closings():
    with connect(DB_PATH) as db:
        return jsonify([{'date':r['date'],'total':money(r['total_cents']),'total_cents':r['total_cents'],'completed_count':r['completed_count'],'canceled_count':r['canceled_count'],'open_count':r['open_count'],'closed_at':r['closed_at'],'stale':bool(r['stale']),'items':json_value(r['items_json'])} for r in db.execute('SELECT * FROM closings ORDER BY date DESC')])


@app.post('/api/shutdown')
def shutdown():
    with _state['lock']:
        _state['closing']=True
    while True:
        with _state['lock']:
            active = _state['active']
        if active <= 1:
            break
        time.sleep(.05)
    backup_error = None
    try:
        create_backup()
    except Exception as exc:
        backup_error = str(exc)
        app.logger.exception('Backup ao encerrar falhou')
    def stop():
        while True:
            with _state['lock']: active=_state['active']
            if active==0:break
            time.sleep(.05)
        server=_state['server']
        if server:server.shutdown()
    threading.Thread(target=stop,daemon=True).start()
    if backup_error:
        return jsonify(message='Dados salvos. O sistema será encerrado, mas o backup falhou.',backup_error=backup_error)
    return jsonify(message='Dados salvos. Sistema encerrado.')


def local_ip():
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    try:sock.connect(('192.0.2.1',80)); ip=sock.getsockname()[0]; return ip if not ip.startswith('127.') else None
    except OSError:return None
    finally:sock.close()


def serve():
    port=PORT
    try:server=make_server('0.0.0.0',port,app,threaded=True)
    except OSError as e:raise SystemExit(f'Não foi possível abrir a porta {port}: {e}. Altere PORT ou encerre o processo que a utiliza.')
    _state['server']=server
    print(f'Sistema GARAGEM 147 em http://localhost:{port}')
    ip=local_ip();print(f'Acesso pelo celular: http://{ip}:{port}' if ip else 'Sem rede local disponível; conecte notebook e celular à mesma rede Wi-Fi.')
    try:server.serve_forever()
    except KeyboardInterrupt:print('\nEncerrando o sistema...')
    finally:server.server_close()


if __name__=='__main__':serve()

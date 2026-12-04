"""Disposable local HTTP capacity probe. Never accepts a production database.

Run only against the fixed empty loopback PostgreSQL service or --sqlite-smoke.
The portable test catalogue does not exercise native workers or establish
deployed capacity. Request authorization, data access and database code are real.
"""
import argparse
import os
import asyncio
import base64
from collections import Counter, defaultdict
import json
import hashlib
from pathlib import Path
import resource
import random
import socket
import sys
import tempfile
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
# Never inherit a live database, provider key, libpq service or native path.
for name in tuple(os.environ):
    if name in {'DATABASE_URL', 'OPENAI_API_KEY'} or name.startswith(('PG', 'CRUCIBLE_')):
        os.environ.pop(name)
sys.path.insert(0, str(ROOT))
import httpx
import uvicorn
from sqlalchemy import event, inspect, text
from crucible import beta_access, notebook
from crucible.app import create_app
from crucible.config import Settings
from crucible.db import LoginSession, User
from crucible.security import mac, token_hash

PG = 'postgresql+psycopg://crucible_metadata:synthetic-only@127.0.0.1:5433/crucible_security_capacity_test'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sqlite-smoke', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists(), 'Use a new evidence path.'
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='crucible-capacity-') as temporary:
        url = 'sqlite:///' + str(Path(temporary) / 'probe.db') if args.sqlite_smoke else PG
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        origin = 'http://127.0.0.1:' + str(listener.getsockname()[1])
        settings = Settings(url, b'synthetic-capacity-fixture-only!!1', origins=(origin,),
                            access_mode='beta', rate_limits=True, mail_backend='disabled',
                            publication_screening_mode='disabled')
        # A named, isolated, empty DB is a hard precondition. No drops/truncation.
        from crucible.db import Database
        empty = Database(url)
        assert not inspect(empty.engine).get_table_names(), 'Database must be empty.'
        empty.engine.dispose()
        from alembic import command
        from alembic.config import Config
        from crucible import config as app_config
        cfg=Config();cfg.set_main_option('script_location',str(ROOT/'migrations'))
        original=app_config.load_settings
        try:
            app_config.load_settings=lambda:settings
            command.upgrade(cfg,'head')
        finally:app_config.load_settings=original
        from crucible import registry, lattice_frodo
        registry.ADAPTERS = {key: adapter for key, adapter in registry.ADAPTERS.items()
                             if key[0] in {'teaching-dh-kem', 'rsa-kem'}}
        registry.ADAPTERS[(lattice_frodo.SCHEME_ID, lattice_frodo.SCHEME_VERSION)] = lattice_frodo
        registry.CURRENT = {key: version for key, version in registry.CURRENT.items()
                            if key in {'teaching-dh-kem', 'rsa-kem'}}
        registry.CURRENT[lattice_frodo.SCHEME_ID] = lattice_frodo.SCHEME_VERSION
        app = create_app(settings)
        users, notes = [], []
        now = time.time()
        count = 6 if args.sqlite_smoke else 50
        per_user = 6 if args.sqlite_smoke else 40
        with app.state.db.transaction(write=True) as session:
            for i in range(count):
                uid, token = str(uuid4()), 'capacity-fixture-' + str(uuid4())
                users.append({'id': uid, 'handle': 'capacity_' + str(i), 'token': token,
                              'csrf': mac(settings.secret, 'csrf-v1', token.encode('ascii'))})
                session.add(User(id=uid, handle=users[-1]['handle'], password_hash=None, created_at=now))
            session.flush()
            for user in users:
                session.add(beta_access.BetaMembership(user_id=user['id'], status='active', updated_at=now))
                session.add(LoginSession(token_hash=token_hash(user['token']), user_id=user['id'], expires_at=now + 3600))
        for i, user in enumerate(users):
            revisions = []
            with app.state.db.transaction(write=True) as session:
                for j in range(per_user):
                    identifier, revision_id = str(uuid4()), str(uuid4())
                    content = {'title': f'Synthetic algebra note {i}-{j}',
                               'claim': 'A synthetic summary for pagination and search.',
                               'conditions': 'Local load fixture only.',
                               'body': '# Explanation\n\n' + ('A bounded synthetic argument.\n' * 300),
                               'tags': ['ai-written', 'algebra']}
                    sha = notebook._hash(content)
                    record = {'id': identifier, 'revision': 1, 'content_sha256': sha,
                              'owner': i, 'published': j % 2 == 0, 'revision_id': revision_id}
                    notes.append(record)
                    session.add(notebook.NotebookNote(id=identifier, author_id=user['id'],
                        created_at=now-i*per_user-j, latest_revision=1, idempotency_key=str(uuid4()), request_sha256='a'*64))
                    revisions.append(notebook.NotebookRevision(id=revision_id, note_id=identifier, revision=1,
                        created_at=now-i*per_user-j, content=content, content_sha256=sha,
                        idempotency_key=str(uuid4()), request_sha256='b'*64))
                session.flush(); session.add_all(revisions); session.flush()
                for record in notes[-per_user:]:
                    if record['published']:
                        session.add(notebook.NotebookPublication(id=str(uuid4()), revision_id=record['revision_id'],
                            author_id=user['id'], requested_at=now, idempotency_key=str(uuid4()), request_sha256='c'*64,
                            decision='approved', decision_source='human', reviewer_id=users[(i+1)%count]['id'],
                            reviewed_at=now, reason='Synthetic local fixture.', test_only_self_review=False))
        if not args.sqlite_smoke:
            # Match a maintained/restored database rather than an immediately
            # bulk-loaded schema with no planner statistics.
            with app.state.db.engine.connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
                connection.exec_driver_sql('ANALYZE')
        timings={};query_samples={};timing_lock=threading.Lock()
        @event.listens_for(app.state.db.engine,'before_cursor_execute')
        def start_query(connection,cursor,statement,parameters,context,many):
            context._capacity_started=time.perf_counter()
        @event.listens_for(app.state.db.engine,'after_cursor_execute')
        def finish_query(connection,cursor,statement,parameters,context,many):
            if not statement.lstrip().startswith('SELECT'):return
            elapsed=(time.perf_counter()-context._capacity_started)*1000
            fingerprint=hashlib.sha256(statement.encode()).hexdigest()
            with timing_lock:
                current=timings.setdefault(fingerprint,{'count':0,'total_ms':0,'max_ms':0})
                current['count']+=1;current['total_ms']+=elapsed
                if elapsed>current['max_ms']:
                    current['max_ms']=elapsed;query_samples[fingerprint]=(statement,parameters)
        stack_counts=Counter();sampling_stop=threading.Event();pool_holds=[]
        def sample_stacks():
            while not sampling_stop.wait(.1):
                for frame in sys._current_frames().values():
                    locations=[]
                    while frame and len(locations)<18:
                        path=frame.f_code.co_filename
                        if '/crucible/' in path or '/sqlalchemy/' in path:
                            locations.append(Path(path).name+':'+frame.f_code.co_name+':'+str(frame.f_lineno))
                        frame=frame.f_back
                    if locations:stack_counts[tuple(locations[:8])]+=1
        @event.listens_for(app.state.db.engine,'checkout')
        def hold_begin(connection,record,proxy):record.info['_capacity_hold']=time.perf_counter()
        @event.listens_for(app.state.db.engine,'checkin')
        def hold_end(connection,record):
            start=record.info.pop('_capacity_hold',None)
            if start is not None:pool_holds.append((time.perf_counter()-start)*1000)
        sampler=threading.Thread(target=sample_stacks,daemon=True);sampler.start()
        seeded = time.monotonic()
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', log_level='error', access_log=False,
                                              proxy_headers=False, lifespan='off'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 20
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline, 'Local server did not start.'
            time.sleep(.02)
        observations, problems, phase_times, versions = [], [], {}, defaultdict(int)
        async def scenario():
            async def participant(i, phase):
                user = users[i]
                target = notes[((i+1)%count)*per_user]
                private = notes[((i+1)%count)*per_user+1]
                async with httpx.AsyncClient(base_url=origin, timeout=30, trust_env=False,
                    transport=httpx.AsyncHTTPTransport(local_address='127.0.0.1' if args.sqlite_smoke else f'127.0.0.{i+2}'),
                    cookies={settings.cookie_name: user['token']},
                    headers={'Origin': origin, 'X-CSRF-Token': user['csrf']}) as client:
                    async def call(name, path, *, body=None, expected=200):
                        t = time.perf_counter()
                        try:
                            r = await (client.post(path, json=body) if body is not None else client.get(path))
                            observations.append({'phase': phase, 'operation': name, 'status': r.status_code,
                                'milliseconds': round((time.perf_counter()-t)*1000, 2), 'bytes': len(r.content)})
                            if r.status_code != expected:
                                problems.append({'phase': phase, 'operation': name, 'status': r.status_code,
                                                 'detail': r.text[:250]})
                            return r.json() if r.status_code == expected else None
                        except httpx.HTTPError as error:
                            problems.append({'phase': phase, 'operation': name, 'transport': type(error).__name__})
                            return None
                    await call('session', '/api/session')
                    page = await call('notes-first', '/api/notebook/notes?limit=25')
                    if page and page.get('next_after'):
                        await call('notes-next', '/api/notebook/notes?limit=25&after='+page['next_after'])
                    await call('notes-search', '/api/notebook/notes?q=algebra&limit=25')
                    await call('activity', '/api/notebook/notes?scope=mine&activity=notes&limit=25')
                    await call('note-read', '/api/notebook/notes/'+target['id'])
                    await call('private-denial', '/api/notebook/notes/'+private['id'], expected=404)
                    await call('profile', '/api/people/'+user['handle'])
                    await call('schemes-navigation', '/api/schemes?projection=navigation')
                    body={k:target[k] for k in ('revision','content_sha256')}
                    rated=await call('vote-up', '/api/notebook/notes/'+target['id']+'/rating',
                        body={**body,'value':1,'expected_version':versions[i]})
                    if rated:
                        versions[i]=rated['rating']['your_rating']['version']
                        cleared=await call('vote-down', '/api/notebook/notes/'+target['id']+'/rating',
                            body={**body,'value':0,'expected_version':rated['rating']['your_rating']['version']})
                        if cleared:versions[i]=cleared['rating']['your_rating']['version']
            for phase, concurrency in (('steady', min(20,count)), ('burst', count)):
                t=time.monotonic()
                await asyncio.gather(*(participant(i, phase) for i in range(concurrency)))
                phase_times[phase]=round(time.monotonic()-t, 3)
            if not args.sqlite_smoke:
                # A real portable Frodo generation check, retaining hosted policy.
                # Native generators are covered by the separate image gate.
                for i in range(2):
                    user=users[i]
                    async with httpx.AsyncClient(base_url=origin,timeout=30,trust_env=False,
                        cookies={settings.cookie_name:user['token']},
                        headers={'Origin':origin,'X-CSRF-Token':user['csrf']}) as client:
                        t=time.perf_counter()
                        r=await client.post('/api/challenges',json={'scheme_id':'frodokem','instance_size':1})
                        observations.append({'phase':'generation','operation':'frodo-small','status':r.status_code,
                            'milliseconds':round((time.perf_counter()-t)*1000,2),'bytes':len(r.content)})
                        if r.status_code!=200:problems.append({'phase':'generation','status':r.status_code,'detail':r.text[:250]})
                # Deterministic inert data, never executed. The same artifact can
                # be retained for several owners without granting cross-access.
                payload=base64.b64encode(random.Random(17).randbytes(3*1024*1024)).decode()
                bundle={'format':'crucible-source-v1','files':[
                    {'path':'fixture/part1.txt','content':payload}, {'path':'fixture/part2.txt','content':payload}]}
                methods=[]
                for i in range(3):
                    user=users[i]
                    async with httpx.AsyncClient(base_url=origin,timeout=30,trust_env=False,
                        cookies={settings.cookie_name:user['token']},
                        headers={'Origin':origin,'X-CSRF-Token':user['csrf']}) as client:
                        r=await client.post('/api/methods',json={'name':'Synthetic inert source','pseudocode':'No code is run.'})
                        assert r.status_code==200, 'Synthetic method setup failed: '+str(r.status_code)
                        method=r.json()['method']['id'];methods.append(method)
                        r=await client.post('/api/methods/'+method+'/source',json=bundle)
                        assert r.status_code==200, 'Synthetic source setup failed: '+str(r.status_code)
                async def download(i, suffix):
                    user=users[i%3]
                    async with httpx.AsyncClient(base_url=origin,timeout=30,trust_env=False,
                        cookies={settings.cookie_name:user['token']}) as client:
                        t=time.perf_counter()
                        r=await client.get('/api/methods/'+methods[i%3]+'/source'+suffix)
                        observations.append({'phase':'downloads','operation':'zip' if suffix else 'json','status':r.status_code,
                            'milliseconds':round((time.perf_counter()-t)*1000,2),'bytes':len(r.content)})
                        if r.status_code not in {200,429,503} or (r.status_code!=200 and 'retry-after' not in r.headers):
                            problems.append({'phase':'downloads','status':r.status_code,'detail':r.text[:250]})
                for suffix in ('','/download'):
                    await asyncio.gather(*(download(i,suffix) for i in range(9)))
        plans=[]
        try:
            asyncio.run(scenario())
            if not args.sqlite_smoke:
                # Inspect only fixed synthetic SELECT statements, never user code
                # or a production connection; keep parameter values out of receipt.
                for fingerprint,stats in sorted(timings.items(),key=lambda x:x[1]['max_ms'],reverse=True)[:3]:
                    statement,parameters=query_samples[fingerprint]
                    with app.state.db.engine.connect() as connection:
                        plan=connection.exec_driver_sql('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+statement,parameters).scalar_one()[0]
                    plans.append({'sql_sha256':fingerprint,'plan':plan})
        finally:
            sampling_stop.set();sampler.join(2)
            server.should_exit=True; thread.join(15); listener.close()
            assert not thread.is_alive(), 'Local server did not stop.'
            app.state.db.engine.dispose()
        def summary(rows):
            times=sorted(row['milliseconds'] for row in rows)
            return {'requests':len(rows),'status':dict(Counter(str(r['status']) for r in rows)),
                    'p50_ms':times[len(times)//2], 'p95_ms':times[min(len(times)-1,int(len(times)*.95))],
                    'max_ms':max(times),'bytes':sum(r['bytes'] for r in rows)}
        grouped=defaultdict(list)
        for row in observations:grouped[row['phase']+'/'+row['operation']].append(row)
        report={'format':'crucible-security-capacity-probe-v1','database':'sqlite-smoke' if args.sqlite_smoke else 'isolated-postgresql',
                'users':count,'notes':len(notes),'published_notes':len(notes)//2,'body_bytes_per_note':len(content['body'].encode()),
                'shared_peer':args.sqlite_smoke,'rate_limits_enabled':True,'screening_and_mail_disabled':True,'production_access':False,
                'schema':'normal Alembic head','statistics':'ANALYZE after synthetic bulk load',
                'catalogue_endpoint':'actual browser navigation projection', 'diagnostic_patch':None, 'catalogue':'explicit portable DH/RSA archives and Frodo test registry',
                'seed_seconds':round(seeded-started,3),'phase_seconds':phase_times,
                'peak_rss_native_units':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                'peak_rss_scope':'combined local HTTP client and server; Linux KiB, macOS bytes',
                'measurements':{k:summary(v) for k,v in sorted(grouped.items())},'problems':problems,
                'query_timings':sorted(({'sql_sha256':k,**v} for k,v in timings.items()),key=lambda x:x['max_ms'],reverse=True)[:12],
                'query_plans':plans, 'stack_samples':[{'frames':list(k),'samples':v} for k,v in stack_counts.most_common(16)], 'pool_holds_ms':{'count':len(pool_holds),'max':max(pool_holds),'p95':sorted(pool_holds)[int(len(pool_holds)*.95)]},
                'limitations':['Local client and server share machine/namespace.','No external provider or deployed capacity claim.', 'Native generation is not exercised; all application query/permission code is unchanged.',
                               'No think time; this is deliberately synchronized pressure, not an estimate of active-user capacity.',
                               'SQLite smoke omits native generation and 8 MiB source downloads.']}
        args.output.write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps({k:report[k] for k in ('database','users','notes','seed_seconds','phase_seconds')}))
        print(json.dumps({'problem_count':len(problems),'problems':problems[:4]}))
        if problems:
            raise SystemExit('Unexpected request failures; retained evidence must be reviewed.')


if __name__ == '__main__':main()

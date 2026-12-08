#!/usr/bin/env python3
"""Exercise the unmodified image entrypoint on disposable synthetic PG17/TLS.

No provider, participant, deployment, or recovery configuration is accepted.
The two containers share a fresh internal-only Docker network with no published
ports. The PostgreSQL image is the same immutable fixture used by source CI.
This complements native tests; it is not a production migration or admission.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

DOCKER = ['docker', '--host', 'unix:///var/run/docker.sock']
POSTGRES = 'postgres@sha256:3518071376d0b6156b02e1db2747a78511b5b9dc3763cc79c506ebe2dc2ee71c'
ENTRYPOINT = ['/opt/venv/bin/python', '-B', '/opt/crucible-entrypoint.py']
ENTRYPOINT_SHA256 = '70999272dcf9d49f27eb6529b413887ebfb6bfa5254135efe386140acc959ac5'
REVIEWER = '00000000-0000-0000-0000-000000000101'
LABEL = 'org.crucible.synthetic-startup'
PASSWORD = 'synthetic-startup-only'
OWNER_URL = ('postgresql+psycopg://fixture_owner:' + PASSWORD +
             '@fixture-db:5432/crucible_startup?sslmode=verify-full&sslrootcert=/fixture/tls/server.crt')
RUNTIME_URL = ('postgresql+psycopg://fixture_runtime:' + PASSWORD +
               '@fixture-db:5432/crucible_startup?sslmode=verify-full&sslrootcert=/tmp/crucible/database-ca.crt')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(args, *, content=None, timeout=120, check=True):
    return subprocess.run(args, input=content, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout, check=check)


def docker(*args, **kwargs):
    return run([*DOCKER, *args], **kwargs)


def validate_image(inspected, image, verified):
    require(re.fullmatch(r'crucible-beta-check:[0-9a-f]{40}', image), 'Use the exact checked local image')
    config = inspected['Config']
    require(inspected['Os'] == 'linux' and inspected['Architecture'] == 'amd64' and
            config['User'] == '10001:10001' and config['WorkingDir'] == '/opt/crucible' and
            config['Entrypoint'] == ENTRYPOINT and not config.get('Cmd'),
            'Production image entrypoint/configuration differs')
    require(verified['status'] == 'passed' and verified['local_image'] == image and
            verified['local_image_id'] == inspected['Id'] and
            verified['image_config_digest'] == inspected['Id'] and
            verified['source_revision'] == image.split(':')[1], 'Native verification/image identity differs')


def environment(ca, *, owner=False):
    # Every value is synthetic and fixed here. Never forward the operator's env.
    return {
        'CRUCIBLE_IMAGE_STARTUP_FIXTURE': 'synthetic-only',
        'CRUCIBLE_ENV': 'production', 'CRUCIBLE_ACCESS_MODE': 'beta', 'PORT': '8080',
        'DATABASE_URL': OWNER_URL if owner else RUNTIME_URL,
        'CRUCIBLE_DATABASE_CA_PEM': ca,
        'CRUCIBLE_SECRET': base64.b64encode(b'synthetic-image-startup-secret!!!').decode(),
        'CRUCIBLE_ORIGIN': 'https://crucible-startup.invalid',
        'CRUCIBLE_REVIEWER_IDS': REVIEWER, 'CRUCIBLE_ACCESS_ADMIN_IDS': REVIEWER,
        'CRUCIBLE_MAIL_BACKEND': 'smtp', 'CRUCIBLE_MAIL_FROM': 'fixture@example.invalid',
        'CRUCIBLE_SMTP_HOST': 'mail.example.invalid',
        'CRUCIBLE_GITHUB_ENABLED': 'false',
        # Exercise the production lifespan with both registration tasks active.
        # The synthetic database has no queued mail and the Docker network is
        # internal-only, so no provider or participant message is contacted.
        'CRUCIBLE_REGISTRATION_FLOW_ENABLED': 'true',
        'CRUCIBLE_PUBLICATION_SCREENING_WORKER_ENABLED': 'false',
        'CRUCIBLE_PUBLICATION_SCREENING_MODE': 'disabled',
        'CRUCIBLE_PUBLICATION_SCREENING_BUDGET_MICRO_USD': '0',
    }


def app_arguments(name, network, directory, image, env, *, seed=None):
    args = ['run', '--name', name, '--label', LABEL + '=' + network,
            '--platform', 'linux/amd64', '--network', network, '--read-only',
            '--cpus', '2', '--memory', '1g', '--memory-swap', '1g', '--pids-limit', '128',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
            '--tmpfs', '/tmp:rw,noexec,nosuid,size=128m',
            '--mount', 'type=bind,src=' + str(directory) + ',dst=/fixture,readonly']
    for key, value in env.items():
        args += ['--env', key + '=' + value]
    if seed is None:
        args += ['--detach', image]  # Deliberately no entrypoint/command override.
    else:
        require(seed in {'0038', 'head'}, 'Unexpected synthetic migration target')
        args += ['--entrypoint', '/opt/venv/bin/python', image, '-B', '/fixture/startup_check.py', 'seed', seed]
    return args


def _seed_implementations(session, adapters):
    """Synthetic fixture rows only; this is not a production admission command."""
    from crucible import implementation_builds
    from crucible.db import AdapterVersion
    for (scheme, version), adapter in adapters.items():
        implementation = adapter.manifests()[0]['implementation']
        pair = {key: implementation.get(key) for key in ('source_sha256', 'artifact_sha256')}
        platform = implementation_builds.additional_platform_admission({'implementation': implementation})
        baseline = pair if platform is None else {key: hashlib.sha256(
            ('Synthetic original startup fixture:' + scheme + ':' + version + ':' + key).encode()).hexdigest()
            for key in pair}
        require(platform is None or baseline != pair, 'Synthetic baseline must differ from additional build')
        session.add(AdapterVersion(scheme_id=scheme, version=version, created_at=1.0, **baseline))
        if platform is not None:
            session.flush()
            # Explicitly synthetic platform-review rows are needed
            # to exercise the unchanged real preflight. They are NOT
            # release/admission evidence and never leave this DB.
            value = {'format': implementation_builds.FORMAT, 'scheme_id': scheme,
                     'scheme_version': version, 'baseline': baseline, 'implementation': pair,
                     'platform': platform,
                     'build': {'recipe_sha256': '1' * 64, 'toolchain': 'Synthetic startup fixture'},
                     'evidence': [{'name': 'Synthetic startup fixture only', 'sha256': '2' * 64}]}
            raw = json.dumps(value, sort_keys=True).encode()
            implementation_builds.register_build(session, raw,
                expected_sha256=hashlib.sha256(raw).hexdigest(), reviewed_by='Synthetic fixture',
                review_basis='Only tests startup; does not admit any production build.', now=1.0)


def seed(target):
    """Runs only inside the fixture, with a non-production fixed database URL."""
    require(os.environ.get('CRUCIBLE_IMAGE_STARTUP_FIXTURE') == 'synthetic-only' and
            os.environ.get('DATABASE_URL') == OWNER_URL and
            Path(__file__).resolve() == Path('/fixture/startup_check.py') and
            target in {'0038', 'head'}, 'Refuse non-fixture database mutation')
    # These imports occur only in the exact image, not the runner's Python.
    sys.path.insert(0, '/opt/crucible')
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from crucible import registry
    from crucible.beta_access import BetaMembership
    from crucible.db import User
    command.upgrade(Config('/opt/crucible/alembic.ini'), target)
    engine = create_engine(OWNER_URL)
    try:
        with engine.begin() as connection:
            if target == '0038':
                connection.execute(text("CREATE ROLE fixture_runtime LOGIN PASSWORD 'synthetic-startup-only'"))
            connection.execute(text('GRANT USAGE ON SCHEMA public TO fixture_runtime'))
            connection.execute(text('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO fixture_runtime'))
            # Runtime intentionally has no CREATE, ownership or sequence grants.
        with Session(engine) as session, session.begin():
            if target == '0038':
                session.add(User(id=REVIEWER, handle='startup_fixture', password_hash=None, created_at=1.0))
                session.flush()
                session.add(BetaMembership(user_id=REVIEWER, status='active', updated_at=1.0))
            else:
                _seed_implementations(session, registry.ADAPTERS)
        with engine.connect() as connection:
            result = {'schema': connection.scalar(text('SELECT version_num FROM alembic_version')),
                      'users': connection.scalar(text('SELECT COUNT(*) FROM users'))}
        print(json.dumps(result))
    finally:
        engine.dispose()


PROBE = r'''
import hashlib,json,os,time,urllib.error,urllib.request
from pathlib import Path
origin='http://127.0.0.1:8080'
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def get(path):
    request=urllib.request.Request(origin+path,headers={'Host':'crucible-startup.invalid','do-connecting-ip':'198.51.100.77'})
    try:
        response=opener.open(request,timeout=2)
    except urllib.error.HTTPError as error:
        response=error
    with response:
        return response.status,response.read(1024*1024)
end=time.monotonic()+90
while True:
    try:
        status,body=get('/health')
        if status==200:break
    except (OSError,urllib.error.URLError):pass
    if time.monotonic()>=end:raise RuntimeError('Synthetic image readiness failed')
    time.sleep(.25)
health=json.loads(body)
assert health=={'status':'ok','source_revision':Path('/opt/crucible/SOURCE_REVISION').read_text().strip()}
assert get('/health/live')[0]==200
assert get('/')[0]==200
assert get('/api/notebook/notes')[0]==401
status,body=get('/api/session')
assert status==200
session=json.loads(body)
assert session['user'] is None and session['auth']['registration_flow'] is True
command=Path('/proc/1/cmdline').read_bytes().split(b'\0')
assert command[:5]==[b'/opt/venv/bin/python',b'-B',b'-m',b'uvicorn',b'crucible.app_platform:create_app']
assert os.geteuid()==10001
print(json.dumps({'health':health,'private_status':401,'registration_enabled':True,'uid':os.geteuid(),
                  'entrypoint_sha256':hashlib.sha256(Path('/opt/crucible-entrypoint.py').read_bytes()).hexdigest(),
                  'command':[x.decode() for x in command if x]}))
'''


def remove_container(name, network):
    result = docker('inspect', name, check=False, timeout=15)
    if result.returncode:
        require(('No such object: ' + name).encode() in result.stderr or
                ('No such container: ' + name).encode() in result.stderr,
                'Could not establish whether the owned container remains')
        return
    item, = json.loads(result.stdout)
    require(item['Config']['Labels'].get(LABEL) == network, 'Refuse unrelated container cleanup')
    docker('rm', '--force', '--volumes', name, timeout=30)


def cleanup(output, names, network, key):
    """Attempt every owned resource independently; never hide an earlier error."""
    failures = []
    try:
        for kind, name in reversed(list(names.items())):
            try:
                logs = docker('logs', name, check=False, timeout=15)
                if logs.returncode == 0:
                    (output / 'evidence' / (kind + '-startup-container.log')).write_bytes(
                        logs.stdout + logs.stderr)
            except Exception:
                failures.append(kind + ':logs')
            try:
                remove_container(name, network)
            except Exception:
                failures.append(kind + ':remove')
        try:
            result = docker('network', 'inspect', network, check=False, timeout=15)
            if result.returncode:
                require(network.encode() in result.stderr and b'not found' in result.stderr.lower(),
                        'Could not establish whether the owned network remains')
            else:
                found, = json.loads(result.stdout)
                require(found['Labels'].get(LABEL) == network and not found['Containers'],
                        'Refuse unrelated or occupied network cleanup')
                docker('network', 'rm', network, timeout=30)
        except Exception:
            failures.append('network:remove')
    finally:
        try:
            key.unlink(missing_ok=True)
        except Exception:
            failures.append('synthetic-key:remove')
    return failures


def check(output, image):
    require(output.is_absolute() and output.resolve() == output, 'Use the existing absolute release output')
    verified = json.loads((output / 'verified.json').read_text())
    inspected, = json.loads(docker('image', 'inspect', image).stdout)
    validate_image(inspected, image, verified)
    directory = output / 'synthetic-startup'
    directory.mkdir(mode=0o755)
    (directory / 'startup_check.py').write_bytes(Path(__file__).read_bytes())
    tls = directory / 'tls'
    tls.mkdir(mode=0o755)
    network = 'crucible-startup-' + uuid.uuid4().hex
    names = {kind: network + '-' + kind for kind in ('db', 'seed-old', 'old', 'seed-new', 'new')}
    primary_error = None
    try:
        run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
             '-subj', '/CN=fixture-db', '-addext', 'subjectAltName=DNS:fixture-db',
             '-keyout', str(tls / 'server.key'), '-out', str(tls / 'server.crt')])
        # Synthetic one-day key only; postgres copies it to its private tmpfs first.
        (tls / 'server.key').chmod(0o644)
        init = directory / '00-tls.sh'
        init.write_text('#!/bin/sh\nset -eu\ncp /fixture/tls/server.crt "$PGDATA/server.crt"\n'
                        'cp /fixture/tls/server.key "$PGDATA/server.key"\nchmod 600 "$PGDATA/server.key"\n'
                        'printf "\\nssl=on\\nssl_cert_file=\047server.crt\047\\nssl_key_file=\047server.key\047\\n" >> "$PGDATA/postgresql.conf"\n')
        init.chmod(0o755)
        docker('pull', '--platform', 'linux/amd64', POSTGRES, timeout=180)
        docker('network', 'create', '--internal', '--label', LABEL + '=' + network, network)
        docker('run', '--detach', '--name', names['db'], '--label', LABEL + '=' + network,
               '--platform', 'linux/amd64', '--network', network, '--network-alias', 'fixture-db',
               '--memory', '512m', '--memory-swap', '512m', '--pids-limit', '128',
               '--tmpfs', '/var/lib/postgresql/data:rw,noexec,nosuid,size=256m',
               '--mount', 'type=bind,src=' + str(directory) + ',dst=/fixture,readonly',
               '--mount', 'type=bind,src=' + str(init) + ',dst=/docker-entrypoint-initdb.d/00-tls.sh,readonly',
               '--env', 'POSTGRES_USER=fixture_owner', '--env', 'POSTGRES_PASSWORD=' + PASSWORD,
               '--env', 'POSTGRES_DB=crucible_startup', POSTGRES,
               '-c', 'shared_buffers=32MB', '-c', 'max_connections=30')
        for _ in range(120):
            ready = docker('exec', names['db'], 'pg_isready', '-h', '127.0.0.1', '-U', 'fixture_owner',
                           '-d', 'crucible_startup', check=False, timeout=5)
            if ready.returncode == 0:
                break
            time.sleep(.25)
        else:
            raise ValueError('Synthetic PostgreSQL did not start')
        ca = (tls / 'server.crt').read_text()
        owner = environment(ca, owner=True)
        runtime = environment(ca)
        seeded = docker(*app_arguments(names['seed-old'], network, directory, image, owner, seed='0038'))
        (output / 'evidence/startup-seed-old.log').write_bytes(seeded.stdout + seeded.stderr)
        docker(*app_arguments(names['old'], network, directory, image, runtime))
        exit_code = docker('wait', names['old'], timeout=150).stdout.decode().strip()
        old_log = docker('logs', names['old']).stdout
        (output / 'evidence/startup-old-schema.log').write_bytes(old_log)
        # Parse the actual entrypoint's preflight output, not a surrogate call.
        old = json.loads(old_log)
        require(exit_code == '1' and old['selected_checks_passed'] is False and
                any(row['check'] == 'database_schema' and row['status'] == 'fail' for row in old['checks']),
                'Actual entrypoint did not refuse the old schema')
        seeded = docker(*app_arguments(names['seed-new'], network, directory, image, owner, seed='head'))
        (output / 'evidence/startup-seed-new.log').write_bytes(seeded.stdout + seeded.stderr)
        docker(*app_arguments(names['new'], network, directory, image, runtime))
        result = docker('exec', '--interactive', names['new'], '/opt/venv/bin/python', '-B', '-',
                        content=PROBE.encode(), timeout=110)
        probe = json.loads(result.stdout)
        require(probe['entrypoint_sha256'] == ENTRYPOINT_SHA256 and
                probe['health']['source_revision'] == verified['source_revision'], 'Startup source/entrypoint differs')
        log = docker('logs', names['new'])
        (output / 'evidence/startup-current.log').write_bytes(log.stdout + log.stderr)
        decoder = json.JSONDecoder()
        preflight, _ = decoder.raw_decode(log.stdout.decode().lstrip())
        require(preflight['selected_checks_passed'] is True and
                all(row['status'] not in {'fail', 'not_checked'} for row in preflight['checks']),
                'Actual production preflight did not pass every selected check')
        receipt = {'format': 'crucible-synthetic-image-startup-v1', 'status': 'passed',
                   'source_revision': verified['source_revision'], 'image_config_digest': inspected['Id'],
                   'postgres_image': POSTGRES, 'entrypoint': ENTRYPOINT, 'probe': probe,
                   'old_schema_refused': '0038', 'current_schema': json.loads(seeded.stdout)['schema'],
                   'synthetic_only': True, 'production_configuration_checked': False,
                   'production_migration_performed': False, 'deployment_performed': False}
    except BaseException as error:
        primary_error = error
        raise
    finally:
        failures = cleanup(output, names, network, tls / 'server.key')
        try:
            (output / 'evidence/startup-cleanup.json').write_text(json.dumps({
                'status': 'failed' if failures else 'passed', 'failed_stages': failures}) + '\n')
        except Exception:
            failures.append('cleanup-receipt:write')
        if failures and primary_error is None:
            raise ValueError('Synthetic startup cleanup incomplete: ' + ', '.join(failures))
    (output / 'startup-verified.json').write_text(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
    return receipt


def main():
    if len(sys.argv) == 3 and sys.argv[1] == 'seed':
        seed(sys.argv[2])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--image', required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.output, args.image), sort_keys=True))


if __name__ == '__main__':
    main()

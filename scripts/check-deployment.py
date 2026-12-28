"""Validate published Compose bindings and application runtime users without printing secrets."""
import json
import subprocess

config = json.loads(subprocess.check_output(['docker', 'compose', 'config', '--format', 'json']))
services = config['services']
for name, service in services.items():
    ports = service.get('ports', [])
    if name == 'web':
        assert len(ports) == 1 and ports[0]['host_ip'] == '127.0.0.1'
    else:
        assert not ports, f'{name} must remain private'
assert config['networks']['private']['internal']
for name in ['api', 'web']:
    ident = subprocess.check_output(['docker', 'compose', 'ps', '-q', name], text=True).strip()
    details = json.loads(subprocess.check_output(['docker', 'inspect', ident]))[0]
    assert details['Config']['User'] not in ['', 'root', '0'], f'{name} runs as root'
    assert details['HostConfig']['ReadonlyRootfs']
    assert details['State']['Health']['Status'] == 'healthy'
role = subprocess.check_output(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d', 'postgres', '-Atc', "SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname='farewander'"], text=True).strip()
assert role == 'f', 'Application database role must be restricted'
print('Deployment checks passed: loopback-only web, private database/cache/API, internal network, non-root healthy read-only app containers')

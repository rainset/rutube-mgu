"""Локальный каталог для ID7 из исходников и проверенного архива RideTube 0.5.15."""
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from release import ROOT, sha256, artifact, strip_sdk, node22, NODE22, NODE22_ENTRY

root = Path(ROOT)
service = root / 'native/rain-rutube-d'
base = 'https://github.com/rainset/rutube-mgu/releases/download/catalog/'
source = Path(sys.argv[1])
if sha256(source) != '8f9cda09c75867e0960a786fadd5e37b2469b4553bce3443789baa1a75cb9466':
    sys.exit('Требуется исходный архив jap-ridetube-d@0.5.15.tgz')
subprocess.run([sys.executable, 'kit/tools/build.py', '--store', 'rain_rutube'], cwd=root, check=True)
app = json.loads((root/'apps/rain_rutube/app.json').read_text())
out = root / ('dist/release-' + app['version'])
out.mkdir(parents=True, exist_ok=True)
appfile = out / ('rain_rutube@' + app['version'] + '.tgz')
strip_sdk(root/'dist'/appfile.name, appfile, 0)
icon = 'rain_rutube.png'
# Для магазина используем исходный логотип, для меню ID7 — значок с полями.
shutil.copy(root/'apps/rain_rutube/store-icon.png', out/icon)
tool = json.loads((service/'component.json').read_text())
toolfile = out / ('rain-rutube-d@' + tool['version'] + '.tgz')
# Включаем тексты лицензий нативных зависимостей в пакет службы.
metadata = json.loads(subprocess.check_output([
    'cargo', 'metadata', '--locked', '--format-version', '1',
    '--filter-platform', 'x86_64-unknown-linux-musl'
], cwd=service/'rust'))
notices = out/'RUST_LICENSES'
with notices.open('wb') as dest:
    for crate in sorted(metadata['packages'], key=lambda c: (c['name'], c['version'])):
        if not crate['source']:
            continue
        dest.write(("\n" + crate['name'] + " " + crate['version'] + "\n").encode())
        for file in sorted(Path(crate['manifest_path']).parent.iterdir()):
            if file.is_file() and file.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE')):
                dest.write(file.read_bytes() + b'\n')
with tarfile.open(source) as old, tarfile.open(toolfile, 'w:gz', format=tarfile.USTAR_FORMAT) as new:
    manifest = json.loads(old.extractfile('component.json').read().decode().replace('jap-ridetube-d', tool['id']))
    manifest['version'] = tool['version']
    manifest['title'] = 'RuTube service'
    manifest['description'] = 'ID7. Экспериментальная сборка с поддержкой открытых записей и прямых эфиров RUTUBE.'
    manifest['files'].append(dict(path='rutube.py', mode='0644'))
    manifest['files'].append(dict(path='rutube-core', mode='0755'))
    manifest['files'].append(dict(path='RUST_LICENSES', mode='0644'))
    local = {'RUST_LICENSES', 'rutube-core', 'check.sh', 'rutube.py', 'ytfetch.py', 'ytd.js', 'remote.js', 'remote.html', 'remote-strings.json', 'proxy.js', 'thumb.js', 'health.js', 'oapgen.js'}
    def local_path(name):
        if name == "RUST_LICENSES":
            return notices
        return service/next(f['from'] for f in tool['files'] if f['path'] == name)
    with local_path('rutube-core').open('rb') as binary:
        header = binary.read(20)
    if header[:6] != b'\x7fELF\x02\x01' or header[18:20] != b'\x3e\x00':
        sys.exit('Требуется сборка rutube-core для Linux x86-64')
    for item in manifest['files']:
        name = item['path']
        if name in local:
            item['sha256'] = sha256(local_path(name))
    def add(name, data):
        member = tarfile.TarInfo(name)
        member.size = len(data)
        member.mode = 0o755 if name in ('files/rutube-core', 'files/check.sh') else 0o644
        new.addfile(member, io.BytesIO(data))
    add('component.json', json.dumps(manifest, ensure_ascii=False).encode())
    for item in old:
        if item.name.startswith('files/') and item.name not in {'files/'+name for name in local}:
            new.addfile(item, old.extractfile(item))
    for unit in tool['units']:
        add('units/'+unit['name'], (service/unit['from']).read_bytes())
    for name in sorted(local):
        add('files/'+name, local_path(name).read_bytes())
entries = []
for data, file, kind, requires in [
    (app, appfile, 'app', {'rain-rutube-d': tool['version'], 'mgu-render': '0.6.11', 'mgu-inputgate': '1.0.0'}),
    (manifest, toolfile, 'tool', tool['requires'])
]:
    entry = {key: data[key] for key in ('id', 'title', 'version', 'description')}
    entry.update(kind=kind, requires=requires, artifact=artifact(file, base), uninstallable=True, mguHmi=['ID7'])
    if kind == 'app':
        entry.update(icon=icon, iconSha256=sha256(out/icon))
    entries.append(entry)
runtime = node22(str(root/'dist'/('jap-node22@'+NODE22['version']+'.tgz')), out)
entries.append(dict(NODE22_ENTRY, version=NODE22['version'], artifact=artifact(out/runtime, base)))
(out/'catalog.json').write_text(json.dumps(dict(schema=2, components=entries), ensure_ascii=False, indent=2))
print(out)

"""Real OpenBao restart test. Run from the repository root; needs free local ports."""
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


def request(path, data=None, token=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['X-Vault-Token'] = token
    req = urllib.request.Request('http://127.0.0.1:18200/v1/' + path,
        data=None if data is None else json.dumps(data).encode(), headers=headers)
    try:
        response = urllib.request.urlopen(req, timeout=2)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        body = response.read()
        result = json.loads(body) if body else {}
        if response.status >= 400 and path != 'sys/health':
            raise RuntimeError(result)
        return result


def wait_for(check, process):
    for _ in range(150):
        if process.poll() is not None:
            raise RuntimeError('Server exited; inspect logs')
        try:
            if check():
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.2)
    raise RuntimeError('Timed out waiting for server')


def main():
    if not shutil.which('bao'):
        raise SystemExit('Install OpenBao with azurekeyvault seal support first')
    with tempfile.TemporaryDirectory(prefix='azurekv-integration-') as directory:
        root = Path(directory)
        env = dict(os.environ, PYTHONPATH=str(Path('src').resolve()),
            IDENTITY_ENDPOINT='http://127.0.0.1:18081/metadata/identity/oauth2/token',
            IDENTITY_HEADER='local-emulator-identity', NO_PROXY='127.0.0.1,localhost',
            no_proxy='127.0.0.1,localhost')
        processes = []
        try:
            with (root / 'emulator.log').open('w') as log:
                emulator = subprocess.Popen([sys.executable, '-m', 'azurekv_emulator.server',
                    '--port', '18443', '--identity-port', '18081', '--public-url',
                    'https://127.0.0.1:18443', '--state-dir', str(root / 'emulator')], env=env,
                    stdout=log, stderr=log)
                processes.append(emulator)
                wait_for(lambda: (root / 'emulator/tls.crt').exists(), emulator)
                env['SSL_CERT_FILE'] = str(root / 'emulator/tls.crt')
                ctx = ssl.create_default_context(cafile=env['SSL_CERT_FILE'])
                wait_for(lambda: urllib.request.urlopen('https://127.0.0.1:18443/health', context=ctx).status == 200, emulator)
                config = Path('examples/openbao.hcl').read_text().replace(':8200', ':18200').replace(
                    '0.0.1:8443', '0.0.1:18443').replace('.state/bao', str(root / 'bao'))
                config = config.replace('  tls_disable = true', '  cluster_address = "127.0.0.1:18201"\n  tls_disable = true')
                (root / 'bao.hcl').write_text(config)
                with (root / 'bao.log').open('w') as bao_log:
                    def start():
                        proc = subprocess.Popen(['bao', 'server', '-config', str(root / 'bao.hcl')],
                            env=env, stdout=bao_log, stderr=bao_log)
                        processes.append(proc)
                        return proc
                    bao = start()
                    wait_for(lambda: request('sys/health')['initialized'] is False, bao)
                    initialized = request('sys/init', {'recovery_shares': 1, 'recovery_threshold': 1})
                    token = initialized['root_token']
                    wait_for(lambda: request('sys/health')['sealed'] is False, bao)
                    request('sys/mounts/proof', {'type': 'kv'}, token)
                    request('proof/test', {'value': 'survived restart'}, token)
                    bao.terminate()
                    bao.wait(timeout=10)
                    emulator.terminate()
                    emulator.wait(timeout=10)
                    emulator = subprocess.Popen([sys.executable, '-m', 'azurekv_emulator.server',
                        '--port', '18443', '--identity-port', '18081', '--public-url',
                        'https://127.0.0.1:18443', '--state-dir', str(root / 'emulator')],
                        env=env, stdout=log, stderr=log)
                    processes.append(emulator)
                    wait_for(lambda: urllib.request.urlopen('https://127.0.0.1:18443/health', context=ctx).status == 200, emulator)
                    bao = start()
                    wait_for(lambda: request('sys/health')['sealed'] is False, bao)
                    assert request('proof/test', token=token)['data']['value'] == 'survived restart'
                    print('PASS: initialized, restarted both servers, auto-unsealed, recovered secret')
        except Exception:
            for name in ('emulator.log', 'bao.log'):
                path = root / name
                if path.exists():
                    print(path.read_text(), file=sys.stderr)
            raise
        finally:
            for process in reversed(processes):
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


if __name__ == '__main__':
    main()

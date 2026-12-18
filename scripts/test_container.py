"""Build separately, then run this Docker smoke test; no Azure account required."""
import base64
import json
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True).strip()


def main():
    image = sys.argv[1] if len(sys.argv) > 1 else 'azurekv-emulator:test'
    name = 'azurekv-test-' + uuid.uuid4().hex[:12]
    volume = name + '-state'
    docker('volume', 'create', volume)
    try:
        docker('run', '-d', '--name', name, '-p', '127.0.0.1::8443',
               '-p', '127.0.0.1::8081', '-v', volume + ':/data', image)
        with tempfile.TemporaryDirectory() as directory:
            certificate = Path(directory) / 'tls.crt'
            for _ in range(60):
                if docker('inspect', '-f', '{{.State.Health.Status}}', name) == 'healthy':
                    break
                time.sleep(1)
            else:
                raise RuntimeError('Container did not become healthy')
            docker('cp', name + ':/data/tls.crt', str(certificate))
            context = ssl.create_default_context(cafile=str(certificate))
            ports = json.loads(docker('inspect', '-f', '{{json .NetworkSettings.Ports}}', name))
            api = 'https://127.0.0.1:' + ports['8443/tcp'][0]['HostPort']
            identity = 'http://127.0.0.1:' + ports['8081/tcp'][0]['HostPort']
            # The API must stay on HTTPS; bypass proxy environment for local test sockets.
            client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                urllib.request.HTTPSHandler(context=context))

            def request(url, body=None, headers=None):
                data = None if body is None else json.dumps(body).encode()
                req = urllib.request.Request(url, data=data, headers=headers or {})
                with client.open(req, timeout=3) as response:
                    return json.load(response)

            token = request(identity + '/metadata/identity/oauth2/token',
                            headers={'X-IDENTITY-HEADER': 'local-emulator-identity'})['access_token']
            headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
            original = request(api + '/keys/openbao', headers=headers)['key']['kid']
            wrapped = request(api + '/keys/openbao/wrapkey',
                              {'alg': 'RSA-OAEP-256', 'value': 'c2VjcmV0'}, headers)
            docker('restart', name)
            # Docker may allocate new ephemeral host ports on restart.
            ports = json.loads(docker('inspect', '-f', '{{json .NetworkSettings.Ports}}', name))
            api = 'https://127.0.0.1:' + ports['8443/tcp'][0]['HostPort']
            for _ in range(60):
                try:
                    if request(api + '/health')['status'] == 'ok':
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(1)
            else:
                raise RuntimeError('Container failed to restart')
            if request(api + '/keys/openbao', headers=headers)['key']['kid'] != original:
                raise RuntimeError('Key changed after restart')
            version = wrapped['kid'].rsplit('/', 1)[-1]
            result = request(api + '/keys/openbao/' + version + '/unwrapkey',
                             {'alg': 'RSA-OAEP-256', 'value': wrapped['value']}, headers)
            if base64.urlsafe_b64decode(result['value'] + '==') != b'secret':
                raise RuntimeError('Unwrap failed after restart')
            print('PASS: container identity, TLS trust, wrap/unwrap and state across restart')
    except Exception:
        subprocess.run(['docker', 'logs', name], check=False)
        raise
    finally:
        subprocess.run(['docker', 'rm', '-f', name], check=False, stdout=subprocess.DEVNULL)
        subprocess.run(['docker', 'volume', 'rm', volume], check=False, stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    main()

"""TLS Key Vault subset and local App Service managed identity endpoint."""
import argparse
import base64
import binascii
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def private_file(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)


class Store:
    def __init__(self, directory, name='openbao'):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.name = name
        self.lock = threading.Lock()
        if not list(self.directory.glob('*.pem')):
            self.rotate()

    def rotate(self):
        with self.lock:
            version = secrets.token_hex(16)
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            private_file(self.directory / (version + '.pem'), key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption()))
            temporary = self.directory / 'latest.tmp'
            temporary.write_text(version)
            temporary.replace(self.directory / 'latest')
            return version

    def get(self, name, version=''):
        if name != self.name:
            raise FileNotFoundError('Key not found')
        version = version or (self.directory / 'latest').read_text()
        if not re.fullmatch('[a-f0-9]{32}', version):
            raise FileNotFoundError('Version not found')
        return version, serialization.load_pem_private_key(
            (self.directory / (version + '.pem')).read_bytes(), password=None)


def certificate(directory, host):
    cert, key = directory / 'tls.crt', directory / 'tls.key'
    if not cert.exists():
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
        try:
            san = x509.IPAddress(ipaddress.ip_address(host))
        except ValueError:
            san = x509.DNSName(host)
        now = datetime.now(timezone.utc)
        signed = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                  .public_key(private.public_key()).serial_number(x509.random_serial_number())
                  .not_valid_before(now - timedelta(minutes=5))
                  .not_valid_after(now + timedelta(days=365))
                  .add_extension(x509.SubjectAlternativeName([san]), critical=False)
                  .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                  .sign(private, hashes.SHA256()))
        private_file(key, private.private_bytes(serialization.Encoding.PEM,
                     serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        cert.write_bytes(signed.public_bytes(serialization.Encoding.PEM))
    return cert, key


def handler(store, base_url, token, identity_header):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, data):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.handle_request()

        def do_POST(self):
            self.handle_request()

        def handle_request(self):
            path = urlsplit(self.path).path
            if path == '/health':
                return self.reply(200, {'status': 'ok'})
            if path == '/metadata/identity/oauth2/token' and self.command == 'GET':
                if not hmac.compare_digest(self.headers.get('X-IDENTITY-HEADER', ''), identity_header):
                    return self.reply(401, {'error': 'Invalid identity header'})
                return self.reply(200, {'access_token': token, 'token_type': 'Bearer',
                    'expires_in': '3600', 'expires_on': str(int(time.time()) + 3600),
                    'resource': base_url})
            if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + token):
                self.send_response(401)
                self.send_header('WWW-Authenticate', 'Bearer authorization="https://login.microsoftonline.com/local", resource="https://' + urlsplit(base_url).netloc.split('.', 1)[-1] + '"')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            match = re.fullmatch(r'/keys/([^/]+)(?:/([^/]*))?(?:/(wrapkey|unwrapkey|encrypt|decrypt))?/?', path)
            if not match:
                return self.reply(404, {'error': {'code': 'NotFound', 'message': 'Unknown endpoint'}})
            name, version, operation = match.groups()
            # Azure permits operations on the latest version using /keys/name/wrapkey.
            if version in ('wrapkey', 'unwrapkey', 'encrypt', 'decrypt') and not operation:
                operation, version = version, ''
            try:
                version, key = store.get(name, version)
                kid = f'{base_url}/keys/{name}/{version}'
                if self.command == 'GET' and not operation:
                    numbers = key.public_key().public_numbers()
                    return self.reply(200, {'key': {'kid': kid, 'kty': 'RSA',
                        'key_ops': ['wrapKey', 'unwrapKey', 'encrypt', 'decrypt'],
                        'n': b64(numbers.n.to_bytes((numbers.n.bit_length()+7)//8, 'big')),
                        'e': b64(numbers.e.to_bytes((numbers.e.bit_length()+7)//8, 'big'))},
                        'attributes': {'enabled': True}})
                if self.command != 'POST' or not operation:
                    return self.reply(405, {'error': {'code': 'MethodNotAllowed'}})
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 16384:
                    raise ValueError('Invalid body size')
                data = json.loads(self.rfile.read(length))
                algorithm = data['alg']
                digest = {'RSA-OAEP': hashes.SHA1, 'RSA-OAEP-256': hashes.SHA256}.get(algorithm)
                if digest is None:
                    raise ValueError('Unsupported algorithm')
                pad = padding.OAEP(mgf=padding.MGF1(digest()), algorithm=digest(), label=None)
                value = data['value']
                raw = base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
                result = (key.public_key().encrypt(raw, pad) if operation in ('wrapkey', 'encrypt')
                          else key.decrypt(raw, pad))
                self.reply(200, {'kid': kid, 'value': b64(result)})
            except FileNotFoundError:
                self.reply(404, {'error': {'code': 'KeyNotFound', 'message': 'Key or version not found'}})
            except (ValueError, KeyError, TypeError, binascii.Error):
                self.reply(400, {'error': {'code': 'BadParameter', 'message': 'Invalid crypto request'}})

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8443)
    parser.add_argument('--identity-port', type=int, default=8081)
    parser.add_argument('--public-url', default='https://127.0.0.1:8443')
    parser.add_argument('--state-dir', type=Path, default=Path('.state/emulator'))
    parser.add_argument('--key-name', default='openbao')
    parser.add_argument('--rotate', action='store_true', help='Create a new key version and exit')
    args = parser.parse_args()
    store = Store(args.state_dir / 'keys', args.key_name)
    if args.rotate:
        print(store.rotate())
        return
    token = os.environ.get('AZUREKV_TOKEN', 'local-emulator-token')
    identity_header = os.environ.get('IDENTITY_HEADER', 'local-emulator-identity')
    cert, key = certificate(args.state_dir, urlsplit(args.public_url).hostname)
    cls = handler(store, args.public_url.rstrip('/'), token, identity_header)
    identity = ThreadingHTTPServer((args.host, args.identity_port), cls)
    threading.Thread(target=identity.serve_forever, daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), cls)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(f'Key Vault: {args.public_url}; CA: {cert}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        identity.shutdown()
        identity.server_close()


if __name__ == '__main__':
    main()

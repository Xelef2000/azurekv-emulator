import io
import json
from pathlib import Path
import tempfile
import unittest
from azurekv_emulator.server import Store, handler


class API(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))
        self.cls = handler(self.store, 'https://127.0.0.1:8443', 'token', 'identity')

    def request(self, path, body=None, auth=True, headers=None):
        obj = object.__new__(self.cls)
        obj.path = path
        obj.command = 'GET' if body is None else 'POST'
        raw = json.dumps(body).encode() if body is not None else b''
        obj.headers = {'Content-Length': str(len(raw))}
        if auth:
            obj.headers['Authorization'] = 'Bearer token'
        obj.headers.update(headers or {})
        obj.rfile, obj.wfile = io.BytesIO(raw), io.BytesIO()
        result = []
        obj.reply = lambda status, data: result.extend([status, data])
        obj.send_response = lambda status: result.append(status)
        obj.send_header = lambda name, value: result.append(value) if name == 'WWW-Authenticate' else None
        obj.end_headers = lambda: None
        obj.handle_request()
        return result

    def test_roundtrip_rotation_and_persistence(self):
        status, metadata = self.request('/keys/openbao?api-version=7.4')
        self.assertEqual(status, 200)
        kid = metadata['key']['kid']
        for alg in ('RSA-OAEP', 'RSA-OAEP-256'):
            status, wrapped = self.request('/keys/openbao/wrapkey', {'alg': alg, 'value': 'c2VjcmV0'})
            self.assertEqual(status, 200)
            self.store.rotate()
            self.store = Store(Path(self.temp.name))
            path = '/keys/openbao/' + wrapped['kid'].split('/')[-1] + '/unwrapkey'
            status, plain = self.request(path, {'alg': alg, 'value': wrapped['value']})
            self.assertEqual((status, plain['value']), (200, 'c2VjcmV0'))
        self.assertNotEqual(self.request('/keys/openbao')[1]['key']['kid'], kid)

    def test_invalid_requests(self):
        challenge = self.request('/keys/openbao', auth=False)
        self.assertEqual(challenge[0], 401)
        self.assertIn('resource="https://0.0.1:8443"', challenge[1])
        self.assertEqual(self.request('/keys/missing')[0], 404)
        self.assertEqual(self.request('/keys/openbao/unwrapkey', {'alg': 'RSA-OAEP-256', 'value': 'bad'})[0], 400)
        self.assertEqual(self.request('/keys/openbao/wrapkey', {'alg': 'bad', 'value': ''})[0], 400)

    def test_identity(self):
        self.assertEqual(self.request('/metadata/identity/oauth2/token', auth=False)[0], 401)
        result = self.request('/metadata/identity/oauth2/token', auth=False,
                              headers={'X-IDENTITY-HEADER': 'identity'})
        self.assertEqual(result[1]['access_token'], 'token')


if __name__ == '__main__':
    unittest.main()

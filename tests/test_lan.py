"""LAN link and QR consistency without real network or microphone."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app


class LanLinks(unittest.TestCase):
    def test_configured_https_origin_used_for_qr_and_link(self):
        with patch.dict(os.environ, {'DEEPVOICE_LAN_URL': 'https://192.168.1.23:8443/'}):
            client = TestClient(app)
            self.assertEqual(client.get('/api/lan').json()['url'], 'https://192.168.1.23:8443')
            with patch('app.main.make_qr_png', return_value=b'png') as encode:
                self.assertEqual(client.get('/api/qr?room=ABC123').status_code, 200)
                encode.assert_called_once_with('https://192.168.1.23:8443/?room=ABC123')

    def test_lan_request_keeps_origin_without_launcher(self):
        with patch.dict(os.environ, {'DEEPVOICE_LAN_URL': ''}):
            client = TestClient(app, base_url='https://192.168.1.24:8443')
            self.assertEqual(client.get('/api/lan').json()['url'], 'https://192.168.1.24:8443')

    def test_localhost_link_uses_lan_ip(self):
        with patch.dict(os.environ, {'DEEPVOICE_LAN_URL': ''}), patch('app.main._lan_ip', return_value='192.168.1.25'):
            client = TestClient(app, base_url='http://localhost:8000')
            self.assertEqual(client.get('/api/lan').json()['url'], 'http://192.168.1.25:8000')


if __name__ == '__main__':
    unittest.main()

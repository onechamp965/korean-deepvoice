#!/usr/bin/env python3
"""Create local demo certificates and run HTTPS. Never installs trust automatically."""
import argparse
import ipaddress
import os
from pathlib import Path
import socket
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TLS = ROOT / '.local-tls'


def command(*args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def find_ip():
    if sys.platform == 'darwin':
        for interface in ('en0', 'en1'):
            result = subprocess.run(['ipconfig', 'getifaddr', interface], capture_output=True, text=True)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(('192.168.0.1', 9))  # route lookup only; no data sent
        return sock.getsockname()[0]


def prepare(ip):
    TLS.mkdir(mode=0o700, exist_ok=True)
    os.chmod(TLS, 0o700)
    ca_key, ca = TLS / 'demo-ca.key', TLS / 'demo-ca.pem'
    if not ca.exists():
        if ca_key.exists():
            raise SystemExit('CA key exists without certificate. Restore its certificate or use a new TLS directory.')
        ca_config = TLS / 'ca.cnf'
        ca_config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ca\nprompt=no\n'
                             '[dn]\nCN=DeepVoice Local Demo CA\n[ca]\nbasicConstraints=critical,CA:TRUE,pathlen:0\n'
                             'keyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n')
        command('openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '30',
                '-keyout', str(ca_key), '-out', str(ca), '-config', str(ca_config))
    command('openssl', 'x509', '-checkend', '86400', '-noout', '-in', str(ca))
    config = TLS / 'server.cnf'
    config.write_text('[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=DeepVoice Local Demo\n'
                      '[server]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n'
                      'extendedKeyUsage=serverAuth\nsubjectAltName=@names\n[names]\n'
                      f'IP.1={ip}\nIP.2=127.0.0.1\nDNS.1=localhost\n')
    key, csr, cert = TLS / 'server.key', TLS / 'server.csr', TLS / 'server.pem'
    command('openssl', 'req', '-new', '-newkey', 'rsa:2048', '-nodes', '-keyout', str(key),
            '-out', str(csr), '-config', str(config))
    command('openssl', 'x509', '-req', '-in', str(csr), '-CA', str(ca), '-CAkey', str(ca_key),
            '-set_serial', str(secrets.randbits(128) or 1), '-out', str(cert), '-days', '7', '-extfile', str(config), '-extensions', 'server')
    command('openssl', 'x509', '-in', str(ca), '-outform', 'DER', '-out', str(TLS / 'DeepVoice-Demo-CA.cer'))
    for private in (ca_key, key):
        os.chmod(private, 0o600)
    return cert, key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ip', help='Mac Wi-Fi IPv4; detected automatically when omitted')
    parser.add_argument('--port', type=int, default=8443)
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    ip = str(ipaddress.IPv4Address(args.ip or find_ip()))
    if not ipaddress.ip_address(ip).is_private or ip.startswith('127.'):
        parser.error('Use the Mac private LAN IPv4 address, not loopback/public IP.')
    if not 1024 <= args.port <= 65535:
        parser.error('port must be 1024..65535')
    os.umask(0o077)
    try:
        cert, key = prepare(ip)
    except subprocess.CalledProcessError as exc:
        raise SystemExit('Certificate preparation failed: ' + exc.stderr.decode(errors='replace'))
    url = f'https://{ip}:{args.port}'
    print(f'Open on both devices: {url}', flush=True)
    print(f'Public certificate to install manually: {TLS / "DeepVoice-Demo-CA.cer"}', flush=True)
    print('Trust is NOT installed automatically. Follow LAN_DEMO.md; never share .key files.', flush=True)
    if args.prepare_only:
        return
    os.environ['DEEPVOICE_LAN_URL'] = url
    sys.path.insert(0, str(ROOT))
    import uvicorn
    uvicorn.run('app.main:app', host=ip, port=args.port, ssl_certfile=str(cert), ssl_keyfile=str(key))


if __name__ == '__main__':
    main()

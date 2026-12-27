#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Serve one signed update to the paired tablet on a private LAN."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address
import json
from pathlib import Path
import ssl

import main
from layout import need


def serve(profile, offer, signature, package):
    host, port = (profile / 'address').read_text().strip().split(':')
    address = IPv4Address(host)
    need(address.is_private and not address.is_unspecified and not address.is_multicast, 'Expected private IPv4')
    info = json.loads(offer.read_bytes())
    need(main.digest(package) == info['sha256'] and package.stat().st_size == info['bytes'], 'Wrong package')
    paths = {'/offer': offer, '/signature': signature, '/package': package}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in paths:
                self.send_error(404)
                return
            path = paths[self.path]
            with path.open('rb') as src:
                self.send_response(200)
                self.send_header('Content-Length', str(path.stat().st_size))
                self.end_headers()
                while chunk := src.read(main.CHUNK):
                    self.wfile.write(chunk)

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(profile / 'server.crt', profile / 'server.key')
    ctx.load_verify_locations(str(profile / 'client.crt'))
    ctx.verify_mode = ssl.CERT_REQUIRED
    server = HTTPServer((host, int(port)), Handler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('profile', 'offer', 'signature', 'package'):
        parser.add_argument(name, type=Path)
    with serve(**vars(parser.parse_args())) as server:
        server.serve_forever()

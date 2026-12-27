#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""専用の起動環境で所有者の署名済み更新を受信する。"""
from contextlib import contextmanager
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import shutil
import ssl

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import main
import ota_package
import setup_server
import tablet
from layout import need

PROFILE = Path('/etc/erhai-ota')
ALT = 'EFI/erhai-next'
_, BOOT, PREV = main.ESP_FILES[0]


@contextmanager
def get(name):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(str(PROFILE / 'server.crt'))
    ctx.load_cert_chain(PROFILE / 'client.crt', PROFILE / 'client.key')
    # 通信の制限時間はtools/build-support/tablet.pyのダウンロードに合わせる。
    conn = HTTPSConnection((PROFILE / 'address').read_text().strip(), context=ctx, timeout=120)
    try:
        conn.request('GET', '/' + name)
        response = conn.getresponse()
        need(response.status == 200 and response.length, 'Missing ' + name)
        yield response
    finally:
        conn.close()


def offer():
    with get('offer') as response:
        need(response.length <= main.CHUNK, 'Oversized offer')
        data = response.read()
    key = Ed25519PublicKey.from_public_bytes((PROFILE / 'owner.pub').read_bytes())
    with get('signature') as response:
        need(response.length == 64, 'Invalid Ed25519 signature size')
        key.verify(response.read(), data)
    info = json.loads(data)
    need(info['kind'] in ('kernel', 'installer') and info['bytes'] > 0, 'Unsupported update')
    return info


def download(info, path, events):
    with get('package') as stream:
        need(stream.length == info['bytes'], 'Package size changed')
        with path.open('wb') as out:
            while chunk := stream.read(main.CHUNK):
                out.write(chunk)
                events.transferred('download', out.tell(), info['bytes'])
    need(path.stat().st_size == info['bytes'] and main.digest(path) == info['sha256'], 'Package differs')


def entry(folder):
    return tablet.menu_entry().replace(tablet.DIR + '/initramfs.img', folder + '/initramfs.img').replace(
        tablet.DIR + '/cmdline', folder + '/cmdline')


def prepare(root, info, package):
    need(not (root / tablet.STATE).exists() and not any(root.rglob('*.NEW')), 'Unfinished installation')
    need(main.digest(root / BOOT) == info['base'] and main.digest(root / 'EFI/DARWIN/VERSION') == info['version'],
         'Installed version changed')
    free = shutil.disk_usage(root).free
    if info['kind'] == 'kernel':
        need(info['base'] != info['sha256'] and free >= info['bytes'], 'Already installed or no space')
        return None
    menu = (root / main.MENU).read_text()
    parsed = main.menu_config.parse_unixnu_toml(menu)
    need(sum(e['id'] == 'installer' for e in parsed['entries']) == 1, 'Expected one installer')
    current, target = (ALT, tablet.DIR) if entry(ALT) in menu else (tablet.DIR, ALT)
    need(menu.count(entry(current)) == 1 and main.digest(root / current / 'initramfs.img') == info['ramdisk'],
         'Recovery environment changed')
    kernel, dtb, line, ram = ota_package.environment(package.read_bytes())
    sha = hashlib.sha256(ram).hexdigest()
    need(sha != info['ramdisk'] and (root / tablet.DIR / 'Image').read_bytes() == kernel and
         (root / tablet.DIR / 'erhai.dtb').read_bytes() == dtb and
         (root / current / 'cmdline').read_bytes().strip().replace(info['ramdisk'].encode(), b'') == line,
         'Incompatible recovery environment')
    # 標準の更新では環境の再取得と、起動ファイル一式の仮置きが別の段階で発生する。
    staged = sum((root / rel).stat().st_size for _, rel, _ in main.ESP_FILES if (root / rel).is_file())
    need(free >= len(ram) + len(menu.encode()) + len(line) + len(sha) + 1 +
         max(staged, info['bytes'] + max(len(kernel), len(ram))), 'Not enough room for the standard update')
    cmd = line.replace(b'erhai.initrd_sha256=', b'erhai.initrd_sha256=' + sha.encode())
    return {target + '/initramfs.img': ram, target + '/cmdline': cmd + b'\n',
            main.MENU: menu.replace(entry(current), entry(target)).encode()}


class Tablet(tablet.TabletInstaller):
    def new_macos(self):
        return None  # OSの版変更は新版のインストーラーから行う。

    def update(self):
        self.events.step('check')
        self.check_power()
        info = self.events.offer
        need(self.model['name'] == info['model'] and self.installed_layout() == info['layout'] == 'android-macos'
             and 'update' in self.modes(), 'Wrong tablet or layout')
        self.events.step('download')
        package = self.work / 'package'
        download(info, package, self.events)
        self.events.step('boot')
        self.check_power()
        need(not self.path(setup_server.HOST).exists(), 'USB installer active')
        with self.esp() as root:
            files = prepare(root, info, package)
        if files:
            with self.esp(write=True) as root:
                for name, data in files.items():
                    self.put_bytes(root, name, data)
            expected = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        else:
            self.stage_files([(package, BOOT)], self.esp_device())
            self.name_files([(BOOT, PREV)], self.esp_device())
            expected = {BOOT: info['sha256'], PREV: info['base']}
        with self.esp() as root:
            need(all(main.digest(root / name) == sha for name, sha in expected.items()), 'Readback failed')


class Server(setup_server.Server):
    def __init__(self, send, release):
        super().__init__(send, installer=Tablet, release=release)

    def flush_log(self):
        pass  # 標準の復旧環境にログを書かない。

    def welcome(self):
        self.esp_ready = False
        need('update' in self.probe.modes(self.esp) and 'state' not in self.esp, 'No clean installation')
        self.mode = 'update'
        self.offer = None
        return self.wifi(networks=self.scan())

    def download_bytes(self):
        return self.offer['bytes'] if self.offer else 0

    def confirm(self):
        if self.current()['screen'] == 'wifi':
            self.offer = offer()
            title = self.offer['kind'].title() + ' ' + self.offer['sha256'][:12]
            return dict(super().welcome(), modes=['update'], version=title, change=None,
                        installer_only=self.offer['kind'] == 'installer', macos=self.esp['version']['macos'])
        return dict(super().confirm(), installer_only=self.offer['kind'] == 'installer')

    def dispatch(self, action):
        screen = (self.current() or {}).get('screen')
        kind = action.get('action')
        if kind == 'mode':
            need(screen == 'welcome' and action['value'] == 'update' and self.offer, 'Select a verified update')
        elif kind in ('wifi_scan', 'wifi_connect'):
            need(screen == 'wifi', 'Not on Wi-Fi screen')
        super().dispatch(action)


if __name__ == '__main__':
    setup_server.main(Server)

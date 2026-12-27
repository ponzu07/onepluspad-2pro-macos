#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""専用の起動環境で所有者の署名済み更新を受信する。"""
from contextlib import contextmanager
from http.client import HTTPSConnection
import json
from pathlib import Path
import shutil
import ssl
import tomllib

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import main
import setup_server
import tablet
from layout import need

ACTIONS = ('lang', 'mode', 'wifi_scan', 'wifi_connect', 'confirm', 'change_network', 'back', 'retry', 'reboot', 'poweroff')
PROFILE = Path('/etc/erhai-ota')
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
                if events.transferred('download', out.tell(), info['bytes']) is False:
                    raise InterruptedError('Network change requested')
    need(path.stat().st_size == info['bytes'] and main.digest(path) == info['sha256'], 'Package differs')


def shares_environment(menu):
    """標準の復旧環境のフォルダーからファイルを借りている、ほかの起動項目の有無。切替えで消えて起動できなくなる。"""
    inside = '/' + tablet.DIR.lower() + '/'
    return any(isinstance(value, str) and ('/' + value.replace('\\', '/').lstrip('/').lower()).startswith(inside)
               for entry in tomllib.loads(menu)['entry'] if entry.get('id') != 'installer' for value in entry.values())


def check_installed(root, info):
    # この更新が途中で切れたときの仮ファイルは、次の実行で書き直す。ほかの仮ファイルは標準の更新が途中にある印。
    own = (root / (BOOT + '.NEW'), root / (main.MENU + '.NEW'))
    need(not (root / tablet.STATE).exists() and
         all(path in own or path.is_relative_to(root / tablet.DIR) for path in root.rglob('*.NEW')), 'Unfinished installation')
    need(main.digest(root / BOOT) == info['base'] and main.digest(root / 'EFI/DARWIN/VERSION') == info['version'],
         'Installed version changed')


def new_environment(root, info, staged):
    """STAGEDに展開した復旧環境の、ESPでの置き場所。現在の環境とinitramfsだけが違う場合に限る。"""
    menu = (root / main.MENU).read_text()
    need(sum(entry.get('id') == 'installer' for entry in tomllib.loads(menu)['entry']) == 1, 'Expected one installer')
    need(not shares_environment(menu), 'Another boot entry starts files of the recovery environment')
    current = root / main.menu_config.installer_directory(menu)
    need(main.digest(current / 'initramfs.img') == info['ramdisk'], 'Recovery environment changed')
    line = (staged / 'cmdline').read_text()
    target = tablet.env_directory(info['release'], line)
    sha = main.digest(staged / 'initramfs.img')
    need(tablet.parse_version(info['release']) and sha != info['ramdisk'] and root / target != current and
         all(main.digest(staged / name) == main.digest(current / name) for name in ('Image', 'erhai.dtb')) and
         line.replace(sha, info['ramdisk']).split() == (current / 'cmdline').read_text().split(),
         'Incompatible recovery environment')
    tablet.TabletInstaller.need_room(root, [(staged / name).stat().st_size for name in tablet.ENV])
    return target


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
        staged = self.work / 'installer-env'
        with self.esp() as root:
            check_installed(root, info)
            if info['kind'] == 'kernel':
                need(info['base'] != info['sha256'] and shutil.disk_usage(root).free >= info['bytes'], 'Already installed or no space')
            else:
                self.channel.run(f'erhai-self-image {tablet.quote(staged)} --from {tablet.quote(package)} --any')
                target = new_environment(root, info, staged)
        if info['kind'] == 'kernel':
            self.stage_files([(package, BOOT)], self.esp_device())
            self.name_files([(BOOT, PREV)], self.esp_device())
            expected = {BOOT: info['sha256'], PREV: info['base']}
        else:
            with self.esp(write=True) as root:
                self.start_env(root, target, staged)
            expected = {f'{target}/{name}': main.digest(staged / name) for name in tablet.ENV}
        with self.esp() as root:
            need(all(main.digest(root / name) == sha for name, sha in expected.items()), 'Readback failed')
            need(info['kind'] == 'kernel' or
                 main.menu_config.installer_directory((root / main.MENU).read_text()) == target, 'Menu readback failed')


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
            shown = dict(super().welcome(), modes=['update'], version=title, change=None,
                         installer_only=self.offer['kind'] == 'installer', macos=self.esp['version']['macos'])
            shown['installed']['boot'] = None   # 通常起動するOSの選択は、標準のインストーラーで行う。
            return shown
        return dict(super().confirm(), installer_only=self.offer['kind'] == 'installer')

    def dispatch(self, action):
        screen = (self.current() or {}).get('screen')
        kind = action.get('action')
        # 標準の画面にある更新の確認は、署名を確かめずに公開版へ切り替える。
        need(kind in ACTIONS, 'Not part of a signed update')
        if kind == 'mode':
            need(screen == 'welcome' and action['value'] == 'update' and self.offer, 'Select a verified update')
        elif kind in ('wifi_scan', 'wifi_connect'):
            need(screen == 'wifi', 'Not on Wi-Fi screen')
        super().dispatch(action)


if __name__ == '__main__':
    setup_server.main(Server)

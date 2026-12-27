#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Wi-Fi update packages, without a tablet."""
import contextlib
import io
import hashlib
import json
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/installer'))
import main
import ota
import tablet
import test_tablet as fake
import ota_package as package

hook = runpy.run_path(str(main.HOOK_TOOL))


def image(ram, kernel=b'Image', cmd=b'rdinit=/init erhai.installer=1'):
    line = cmd + b' erhai.initrd_sha256=' + hashlib.sha256(ram).hexdigest().encode()
    return hook['write_v2_boot'](kernel, ram, b'dtb', line, 0, (0, 0, 0, 0))


def bundle(root, kernel, tail=b'end', model='opd2413'):
    root.mkdir()
    fields = dict(version='1', macos='test', root_code_sha256='a' * 64, disk_bytes=4096)
    files = {}
    contents = dict(payload=struct.pack('<4I', len(kernel), 1, 1, 1) + bytes(1024) + kernel + tail,
                    version=json.dumps(fields).encode(), installer=image(b'current'))
    for role, name in main.update_files('android-macos').items():
        p = root / name
        p.write_bytes(contents.get(role, role.encode()))
        files[role] = dict(name=name, bytes=p.stat().st_size, sha256=main.digest(p))
    (root / 'install.json').write_text(json.dumps(dict(format=main.UPDATE_FORMAT, layout='android-macos',
        model=model, files=files, store_bytes=4096, **fields)))
    return root


class Comparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = bundle(self.root / 'old', b'old')

    def test_kernel_only(self):
        new = bundle(self.root / 'new', b'new')
        info = package.compare(self.base, new)
        self.assertEqual(info['sha256'], main.digest(new / 'BOOT.BIN'))
        self.assertEqual(info['base'], main.digest(self.base / 'BOOT.BIN'))
        (new / 'BOOT.BIN').write_bytes(b'other')
        with self.assertRaises(ValueError):
            package.compare(self.base, new)

    def test_reject_other_changes(self):
        for candidate in (self.base, bundle(self.root / 'other', b'new', model='opd2415'),
                          bundle(self.root / 'tail', b'new', tail=b'xyz')):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                package.compare(self.base, candidate)

    def test_installer(self):
        target = self.root / 'installer.img'
        target.write_bytes(image(b'updated'))
        self.assertEqual(package.compare(self.base, target, main.digest(target))['kind'], 'installer')
        with self.assertRaises(ValueError):
            package.compare(self.base, target, 'f' * 64)
        for data in (image(b'current'), image(b'updated', kernel=b'other'), image(b'updated', cmd=b'rdinit=/other')):
            target.write_bytes(data)
            with self.assertRaises(ValueError):
                package.compare(self.base, target, main.digest(target))



class Transactions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.old = bundle(self.root / 'base', b'old')
        self.new = bundle(self.root / 'new', b'new')
        t = fake.Tablet(self.root, fake.host.installed_table('android-macos'), b'', (b'', b''))
        self.shell = fake.FakeShell(t)
        self.app = ota.Tablet('update', layout='android-macos', shell=self.shell, work=self.root / 'work',
                              fastboot=mock.Mock())
        self.app.table = t.table
        self.app.model = {'name': 'opd2413'}
        self.app.connect = mock.Mock()
        self.app.installed_layout = mock.Mock(return_value='android-macos')
        self.esp = self.shell.esp_store(self.app.esp_device())
        menu = main.menu_config.generate_unixnu_toml(('android', 'macos')) + tablet.menu_entry()
        parts = hook['read_v2_boot'](image(b'current'))
        for name, data in ((ota.BOOT, (self.old / 'BOOT.BIN').read_bytes()),
                           ('EFI/DARWIN/VERSION', (self.old / 'VERSION').read_bytes()),
                           (main.MENU, menu.encode()), (main.identity.FILE, b'identity'),
                           (tablet.DIR + '/cmdline', parts['cmdline'] + b'\n'),
                           (tablet.DIR + '/Image', b'Image'), (tablet.DIR + '/erhai.dtb', b'dtb'),
                           (tablet.DIR + '/initramfs.img', b'current')):
            path = self.esp / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.info = package.compare(self.old, self.new)
        self.target = self.new / 'BOOT.BIN'

    def apply(self):
        self.app.events.offer = self.info
        body = io.BytesIO(self.target.read_bytes())
        body.length = len(body.getvalue())
        with mock.patch.object(ota, 'get', return_value=body), contextlib.redirect_stdout(io.StringIO()):
            self.app.run()

    def test_keep_old_kernel_and_refuse_repetition(self):
        self.apply()
        self.assertEqual((self.esp / ota.PREV).read_bytes(), (self.old / 'BOOT.BIN').read_bytes())
        self.assertEqual((self.esp / ota.BOOT).read_bytes(), self.target.read_bytes())
        with self.assertRaises(ValueError):
            self.apply()
        self.assertTrue(self.shell.commands[-1].startswith('blockdev --setro'))

    def test_stage_alternate_then_standard(self):
        self.target = self.root / 'installer.img'
        self.target.write_bytes(image(b'updated'))
        self.info = package.compare(self.old, self.target, main.digest(self.target))
        self.apply()
        self.assertIn(ota.entry(ota.ALT), (self.esp / main.MENU).read_text())
        self.assertEqual((self.esp / tablet.DIR / 'initramfs.img').read_bytes(), b'current')
        with self.assertRaises(ValueError):
            self.apply()
        self.target.write_bytes(image(b'next'))
        self.info.update(ramdisk=hashlib.sha256(b'updated').hexdigest(), sha256=main.digest(self.target))
        self.apply()
        self.assertIn(ota.entry(tablet.DIR), (self.esp / main.MENU).read_text())
        self.assertEqual((self.esp / tablet.DIR / 'initramfs.img').read_bytes(), b'next')

    def test_no_writable_mount_on_refusal(self):
        for field, bad in [('model', 'opd2415'), ('base', ''), ('version', ''), ('sha256', ''), ('bytes', 9)]:
            with self.subTest(field=field), mock.patch.dict(self.info, {field: bad}), self.assertRaises(ValueError):
                self.apply()
        with mock.patch('shutil.disk_usage', return_value=mock.Mock(free=0)), self.assertRaises(ValueError):
            self.apply()
        for path in (self.esp / tablet.STATE, self.esp / 'staged.NEW', self.shell.path(ota.setup_server.HOST)):
            path.touch()
            with self.assertRaises(ValueError):
                self.apply()
            path.unlink()
        self.assertFalse(any('--setrw' in line for line in self.shell.commands))

    def test_installer_confirmation(self):
        self.info['kind'] = 'installer'
        self.test_require_selection_then_confirmation()

    def test_require_selection_then_confirmation(self):
        messages = []
        server = ota.Server(lambda line: messages.append(json.loads(line)), release={'macos': 'test'})
        server.mark = mock.Mock()
        server.probe = self.app
        server.esp = self.app.read_esp()
        server.scan = mock.Mock(return_value=[])
        server.online = mock.Mock(return_value=True)
        server.send(server.welcome())
        for mode in ('install', 'restore-android', 'update'):
            with self.assertRaises(ValueError):
                server.dispatch({'action': 'mode', 'value': mode})
        with mock.patch.object(ota, 'offer', return_value=self.info):
            server.send(server.confirm())
        self.assertEqual(messages[-1]['modes'], ['update'])
        self.assertIn(self.info['sha256'][:12], messages[-1]['version'])
        self.assertEqual(messages[-1]['installer_only'], self.info['kind'] == 'installer')
        server.dispatch({'action': 'confirm'})
        self.assertIsNone(server.worker)
        server.dispatch({'action': 'mode', 'value': 'update'})
        self.assertEqual(messages[-1]['screen'], 'confirm')
        self.assertEqual(messages[-1]['erase'], [])
        self.assertEqual(messages[-1]['installer_only'], self.info['kind'] == 'installer')
        self.assertFalse(any('--setrw' in line for line in self.shell.commands))



class Authorization(unittest.TestCase):
    def test_signed_selection(self):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        owner = Ed25519PrivateKey.generate()
        signed = b'{"kind":"kernel","bytes":10}'
        data = {'offer': signed, 'signature': owner.sign(signed)}

        def get(name):
            body = io.BytesIO(data[name])
            body.length = len(data[name])
            return body

        with tempfile.TemporaryDirectory() as profile, mock.patch.object(ota, 'PROFILE', Path(profile)), \
                mock.patch.object(ota, 'get', side_effect=get):
            (ota.PROFILE / 'owner.pub').write_bytes(owner.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
            self.assertEqual(ota.offer(), json.loads(signed))
            data['offer'] = signed.replace(b'10', b'11')
            with self.assertRaises(InvalidSignature):
                ota.offer()
            data['signature'] = Ed25519PrivateKey.generate().sign(data['offer'])
            with self.assertRaises(InvalidSignature):
                ota.offer()


if __name__ == '__main__':
    unittest.main()

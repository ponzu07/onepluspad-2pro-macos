#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare two private update bundles, or a bundle and an installer image with an independent SHA-256."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import struct
import tempfile

import main
import tablet
from layout import VARIANTS, need


def bundle(path):
    args = argparse.Namespace(serial=None, fastboot=None, work=path, bundle=path, erase_android=False,
                              execute=False, action='update', installer_image=None)
    app = main.Installer(args)
    need(app.manifest['format'] == main.UPDATE_FORMAT and app.manifest['model'] in VARIANTS,
         'Expected an update-only bundle for a supported model')
    return app


def environment(data):
    parts = runpy.run_path(str(main.HOOK_TOOL))['read_v2_boot'](data)
    need(parts and parts['kernel'] and parts['dtb'] and parts['ramdisk'] and not parts['second'], 'Invalid installer')
    sha = hashlib.sha256(parts['ramdisk']).hexdigest()
    words = parts['cmdline'].decode().split()
    need('erhai.installer=1' in words and [w for w in words if w.startswith('erhai.initrd_sha256=')] ==
         ['erhai.initrd_sha256=' + sha], 'Invalid installer command line')
    return parts['kernel'], parts['dtb'], parts['cmdline'].replace(sha.encode(), b''), parts['ramdisk']


def release(ramdisk):
    """initramfsが記録している版。端末は標準の環境と同じフォルダー名を、この版から作る。"""
    with tempfile.TemporaryDirectory() as folder:
        runpy.run_path(str(main.REPO / 'tools/installer-build'))['read_newc'](ramdisk, 'etc/', Path(folder))
        version = json.loads((Path(folder) / 'erhai-installer.json').read_text())['version']
    need(tablet.parse_version(version), 'Invalid installer version')
    return version


def compare(base, target, sha256=None):
    old = bundle(base)
    manifest = old.manifest
    files = manifest['files']
    info = dict(model=manifest['model'], layout=manifest['layout'], base=files['payload']['sha256'],
                version=files['version']['sha256'])
    if sha256 is not None:
        data = target.read_bytes()
        need(hashlib.sha256(data).hexdigest() == sha256, 'Installer digest differs')
        current = environment(old.file('installer').read_bytes())
        new = environment(data)
        need(current[:3] == new[:3] and current[3] != new[3], 'Expected only a different installer ramdisk')
        return dict(info, kind='installer', bytes=len(data), sha256=sha256,
                    ramdisk=hashlib.sha256(current[3]).hexdigest(), release=release(new[3]))
    candidate = bundle(target)
    payload = candidate.manifest['files']['payload']
    need(dict(manifest, files=dict(files, payload=payload)) == candidate.manifest, 'Other bundle changes')
    before, after = old.file('payload').read_bytes(), candidate.file('payload').read_bytes()
    # tools/installer-pack payload_disks()の4サイズと起動引数の直後がカーネル。
    sizes = struct.unpack_from('<4I', before)
    end = 1040 + sizes[0]
    need(all(sizes) and 1040 + sum(sizes) <= len(before) and before != after and
         before[:1040] == after[:1040] and before[end:] == after[end:], 'Expected only a different kernel')
    return dict(info, kind='kernel', bytes=len(after), sha256=payload['sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--sha256', help='For installer.img only')
    args = parser.parse_args()
    print(json.dumps(compare(args.base, args.target, args.sha256), sort_keys=True))

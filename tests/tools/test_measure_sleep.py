# SPDX-License-Identifier: BSD-2-Clause-Patent
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / 'tools/erhai-measure-sleep'


def sample(count=4, aborts=1, last=1500, reason='power-key', total=8000,
           cx=12, cx_time='7.905', ddr=9, ddr_time='3.110'):
    return (f'on; state 0, poll 0 ms, wake mask 0x7, max 0 s; suspends {count} (aborted {aborts}), '
            f'last {last} ms by {reason}, total {total} ms; wakes: power-key 2 lid 1 usb 0 volume-down 0 '
            f'timer 0 irq 0 keyboard 0 cancelled 0; driver cancels 0 (0 refused); llcc live; '
            f'rpmh aosd 9 entries 2.000 s, cxsd {cx} entries {cx_time} s, ddr  {ddr} entries {ddr_time} s; smem n/a')


class MeasureSleep(unittest.TestCase):
    def measure(self, before=sample(), after=sample(count=5, total=9500), enter='\n'):
        with tempfile.TemporaryDirectory() as tmp:
            sysctl = Path(tmp) / 'sysctl'
            sysctl.write_text("""#!/bin/sh
[ "$*" = "-n machdep.sm8750_sleep" ] || exit 2
if [ -f started ]; then
    [ "$AFTER" != error ] || exit 1
    printf '%s\\n' "$AFTER"
else
    touch started
    [ "$BEFORE" != error ] || exit 1
    printf '%s\\n' "$BEFORE"
fi
""")
            sysctl.chmod(0o755)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ['PATH'], BEFORE=before, AFTER=after)
            return subprocess.run([TOOL], cwd=tmp, env=env, text=True, input=enter, capture_output=True, timeout=5)

    def test_deltas(self):
        result = self.measure(after=sample(count=5, total=9500, reason='volume-down',
                                           cx=14, cx_time='9.003', ddr=10, ddr_time='3.124'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('システムスリープ 1500ms', result.stdout)
        self.assertIn('volume-down', result.stdout)
        self.assertIn('CX停止 2回 1098ms', result.stdout)
        self.assertIn('DDR 1回 14ms', result.stdout)

    def test_no_collapse(self):
        result = self.measure()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('CX停止 0回 0ms', result.stdout)
        self.assertIn('DDR 0回 0ms', result.stdout)

    def test_first_and_previous_failures(self):
        for reason in ('none', 'cancelled', 'aborted'):
            with self.subTest(reason=reason):
                count = int(reason != 'none')
                aborts = int(reason == 'aborted')
                result = self.measure(sample(count, aborts, 0, reason, 0),
                                      sample(count + 1, aborts, 0, 'irq', 0, cx=13, ddr=11))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('システムスリープ 0ms', result.stdout)
                self.assertIn('CX停止 1回 0ms', result.stdout)
                self.assertIn('DDR 2回 0ms', result.stdout)

    def test_invalid_interval(self):
        for change in (dict(count=4), dict(count=6), dict(count=1), dict(aborts=2), dict(aborts=0),
                       dict(reason='aborted', aborts=2, total=8000, last=0),
                       dict(reason='cancelled', total=8000, last=0), dict(reason='none'),
                       dict(total=1000), dict(last=1499), dict(cx=11), dict(ddr=8),
                       dict(cx_time='7.904'), dict(ddr_time='3.109')):
            with self.subTest(change=change):
                after = sample(**{'count': 5, 'total': 9500, **change})
                result = self.measure(after=after)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('CX停止', result.stdout)

    def test_invalid_samples(self):
        for invalid in ('error', '', sample().replace('on;', 'off;'), sample(cx_time='7.1'),
                        sample().split('; rpmh')[0] + '; rpmh not mapped; smem n/a',
                        sample().replace('suspends', 'attempts'), sample() + '\n' + sample()):
            with self.subTest(invalid=invalid):
                result = self.measure(before=invalid)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('Enter', result.stdout)
                self.assertNotEqual(self.measure(after=invalid).returncode, 0)
        self.assertNotEqual(self.measure(enter='').returncode, 0)


if __name__ == '__main__':
    unittest.main()

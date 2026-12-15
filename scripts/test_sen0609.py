"""Host regression checks for SEN0609 range arithmetic and YAML UART transactions.

These evaluate the expressions/actions in the package; they do not emulate radar ACKs
or replace ESPHome firmware compilation and device testing.
"""
import math
from pathlib import Path
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor('!lambda', lambda loader, node: loader.construct_scalar(node))
Loader.add_constructor('!include', lambda loader, node: loader.construct_scalar(node))
CONFIG = yaml.load((ROOT / 'common/sen0609-base.yaml').read_text(), Loader=Loader)
SCRIPTS = {s['id']: s for s in CONFIG['script']}


def expression(source, values):
    """Evaluate the limited scalar C++ expressions used by these automations."""
    source = source.removeprefix('return ').removesuffix(';')
    source = re.sub(r'id\((\w+)\)', r'\1', source)
    source = re.sub(r'(\d+(?:\.\d+)?)f\b', r'\1', source)
    for old, new in [('std::isfinite', 'isfinite'), ('std::clamp', 'clamp'),
                     ('std::max', 'max'), ('std::min', 'min'),
                     ('std::round', 'round'), ('||', ' or '), ('&&', ' and '),
                     ('!followup.empty()', 'bool(followup)')]:
        source = source.replace(old, new)
    source = re.sub(r'!(?!=)', 'not ', source)
    return eval(source, {'__builtins__': {}, 'int': int, 'bool': bool,
                        'isfinite': math.isfinite, 'min': min, 'max': max,
                        'round': round, 'clamp': lambda x, lo, hi: min(max(x, lo), hi)}, values)


def normalize(a, b, trigger):
    code = SCRIPTS['sen0609_apply_range']['then'][0]['lambda']
    values = {'a': a, 'b': b, 'trigger_m': trigger}
    # Execute the actual fallback and arithmetic expressions, not a second formula.
    for line in code.splitlines():
        line = line.strip()
        fallback = re.fullmatch(r'if \(!std::isfinite\((\w+)\)\) (\w+) = (.*);', line)
        assignment = re.fullmatch(r'const float (\w+) = (.*);', line)
        if fallback:
            variable, target, value = fallback.groups()
            if not math.isfinite(values[variable]):
                values[target] = expression(value, values)
        elif assignment:
            target, value = assignment.groups()
            values[target] = expression(value, values)
    return tuple(values[k] for k in ('lo', 'hi', 'trigger'))


class Transaction:
    def __init__(self, distance_mode=False, enabled=True):
        self.values = {'sen0609_distance_mode': distance_mode}
        self.enabled = enabled
        self.trace = []

    def run(self, cmd, followup='', kind='config', required_mode=-1):
        self.values.update(cmd=cmd, followup=followup, kind=kind, required_mode=required_mode)
        self.walk(SCRIPTS['sen0609_send_config']['then'])

    def walk(self, actions):
        for action in actions:
            if 'if' in action:
                branch = action['if']
                condition = expression(branch['condition']['lambda'], self.values)
                self.walk(branch.get('then' if condition else 'else', []))
            elif 'delay' in action:
                self.trace.append(('wait', action['delay']))
            elif 'wait_until' in action:
                # The trace starts after select restoration. This is not an
                # emulation of ESPHome setup priorities or its scheduler.
                self.trace.append(('wait_until', action['wait_until']))
            elif 'uart.write' in action:
                data = action['uart.write']
                if 'cmd.begin()' in data:
                    data = self.values['cmd']
                elif 'followup.begin()' in data:
                    data = self.values['followup']
                elif 'power.begin()' in data:
                    data = 'sensorStart' if self.enabled else 'sensorStop'
                self.trace.append(('uart', data))
            elif 'lambda' in action:
                code = action['lambda']
                if 'id(sen0609_distance_mode) = false;' in code:
                    self.values['sen0609_distance_mode'] = False
                elif 'id(sen0609_distance_mode) = cmd == "setRunApp 1";' in code:
                    self.values['sen0609_distance_mode'] = self.values['cmd'] == 'setRunApp 1'
            else:
                raise AssertionError(f'Unhandled action: {action}')

    @property
    def commands(self):
        return [value for kind, value in self.trace if kind == 'uart']


class RangeTests(unittest.TestCase):
    def test_normalization(self):
        for inputs, expected in [((.6, 12, 12), (.6, 12, 12)),
                                 ((.6, 4, 12), (.6, 4, 4)),
                                 ((12, 3, 2), (3, 12, 3)),
                                 ((25, 25, 25), (19.9, 20, 20)),
                                 ((.6, 0, 0), (.6, 2.4, 2.4)),
                                 ((math.nan, math.inf, math.nan), (.6, 12, 6)),
                                 ((.6, 6, -math.inf), (.6, 6, 6))]:
            with self.subTest(inputs=inputs):
                self.assertEqual(normalize(*inputs), expected)

    def test_trigger_first_twelve_metres(self):
        tx = Transaction()
        tx.run('setTrigRange 12.0', required_mode=0)
        tx.run('setRange 0.6 12.0', 'setTrigRange 12.0', 'range')
        self.assertEqual(tx.commands[-5:], ['sensorStop', 'setRange 0.6 12.0',
                                          'setTrigRange 12.0', 'saveConfig', 'sensorStart'])

    def test_distance_mode_omits_trigger(self):
        tx = Transaction(distance_mode=True)
        tx.run('setRange 0.6 12.0', 'setTrigRange 12.0', 'range')
        self.assertEqual(tx.commands, ['sensorStop', 'setRange 0.6 12.0', 'saveConfig', 'sensorStart'])

    def test_rapid_settings_are_complete_transactions(self):
        self.assertEqual(SCRIPTS['sen0609_send_config']['mode'], 'queued')
        tx = Transaction()
        for cmd in ['setTrigRange 12.0', 'setLatency 0 15', 'setSensitivity 7 5',
                    'setUartOutput 1 0', 'setLedMode 1 0']:
            tx.run(cmd)
        for offset in range(0, len(tx.commands), 4):
            self.assertEqual(tx.commands[offset:offset+4:2], ['sensorStop', 'saveConfig'])
            self.assertEqual(tx.commands[offset+3], 'sensorStart')

    def test_mode_then_mode_specific_command(self):
        actions = SCRIPTS['sen0609_send_config']['then']
        self.assertEqual(actions[0]['wait_until']['lambda'],
                         'return id(mmwave_mode).has_state();')
        self.assertIn('id(mmwave_mode).current_option()', actions[1]['lambda'])
        self.assertIn('id(sen0609_mode_initialized) = true;', actions[1]['lambda'])
        self.assertIn('required_mode', actions[2]['if']['condition']['lambda'])
        # Mode initialization must not depend on a package boot automation.
        self.assertNotIn('esphome', CONFIG)
        tx = Transaction()
        tx.run('setRunApp 1', 'setUartOutput 2 1 1 1', 'mode')
        tx.run('setThrFactor 5', required_mode=1)
        tx.run('setTrigRange 6.0', required_mode=0)
        self.assertIn('setThrFactor 5', tx.commands)
        self.assertNotIn('setTrigRange 6.0', tx.commands)
        tx.run('setRunApp 0', 'setUartOutput 2 0', 'mode')
        tx.run('setTrigRange 6.0', required_mode=0)
        self.assertIn('setTrigRange 6.0', tx.commands)

    def test_disabled_sensor_and_superseded_start(self):
        tx = Transaction(enabled=False)
        tx.run('setRange 0.6 12.0', 'setTrigRange 12.0', 'range')
        tx.run('sensorStart', kind='power')
        tx.run('resetSystem', kind='restart')
        self.assertNotIn('sensorStart', tx.commands)
        self.assertEqual(tx.commands.count('saveConfig'), 1)

    def test_factory_queries_hold_queue_until_last_wait(self):
        tx = Transaction()
        tx.run('resetCfg', kind='factory')
        self.assertEqual(tx.commands[-4:], ['getRange', 'getSensitivity', 'getLatency', 'getTrigRange'])
        self.assertEqual(tx.trace[-1], ('wait', '3s'))
        tx.run('setSensitivity 7 5')
        self.assertEqual(tx.commands[-4:], ['sensorStop', 'setSensitivity 7 5', 'saveConfig', 'sensorStart'])

    def test_uart_writes_owned_by_queue(self):
        def audit(node, path=()):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == 'uart.write':
                        self.assertEqual(path[:2], ('script', 0))
                    audit(value, path + (key,))
            elif isinstance(node, list):
                for i, value in enumerate(node):
                    audit(value, path + (i,))
        audit(CONFIG)

    def test_reconnect_does_not_force_enable(self):
        files = list(ROOT.glob('everything-presence-lite-ha-sen0609*.yaml'))
        self.assertEqual(len(files), 4)
        for file in files:
            config = yaml.load(file.read_text(), Loader=Loader)
            self.assertEqual(config['wifi']['on_connect'][0]['if']['condition'],
                             {'switch.is_on': 'mmwave_sensor'})


if __name__ == '__main__':
    unittest.main()

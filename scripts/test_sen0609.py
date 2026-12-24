"""Lite SEN0609 host tests. Run with Python, PyYAML and a C++17 compiler.

Execute the actual YAML distance lambdas against a small model of the native
driver's synchronous range validation. UART timing and replies need hardware.
"""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor('!lambda', lambda loader, node: loader.construct_scalar(node))
Loader.add_constructor('!include', lambda loader, node: loader.construct_scalar(node))
SOURCE = (ROOT / 'common/sen0609-base.yaml').read_text(encoding='utf8')
CONFIG = yaml.load(SOURCE, Loader=Loader)
NUMBERS = {n['id']: n for n in CONFIG['number'] if 'id' in n}


class NativeTests(unittest.TestCase):
    def test_existing_controls(self):
        self.assertEqual({n['name'] for n in NUMBERS.values()}, {
            'mmWave Minimum Distance', 'mmWave Max Distance', 'mmWave Trigger Distance',
            'mmWave Sustain Sensitivity', 'mmWave Trigger Sensitivity',
            'mmWave on latency', 'mmWave off latency',
        })
        self.assertEqual({b['name'] for b in CONFIG['button']}, {
            'Set Distance', 'Set Sensitivity', 'Factory Reset mmWave',
        })
        self.assertEqual(CONFIG['light'][0]['name'], 'mmWave LED')
        self.assertEqual(CONFIG['light'][0]['restore_mode'], 'RESTORE_DEFAULT_OFF')
        self.assertEqual(CONFIG['sensor'][0]['name'], 'mmWave Effective Trigger Distance')
        self.assertNotIn('select', CONFIG)
        self.assertTrue(CONFIG['switch'][0]['run_led']['internal'])

    def test_uart_owner_and_wiring(self):
        defaults = yaml.safe_load((ROOT / 'common/pin-defaults.yaml').read_text(encoding='utf8'))['substitutions']
        self.assertEqual(CONFIG['uart'], dict(id='uart_bus', tx_pin='${sen0609_uart_tx_pin}',
                                             rx_pin='${sen0609_uart_rx_pin}', baud_rate=9600))
        self.assertEqual(defaults['sen0609_uart_tx_pin'], 'GPIO18')
        self.assertEqual(defaults['sen0609_uart_rx_pin'], 'GPIO17')
        self.assertEqual(defaults['sen0609_occupancy_pin'], 'GPIO16')
        self.assertEqual(CONFIG['dfrobot_sen0609'], dict(id='radar', model='SEN0609', mode='presence', uart_id='uart_bus'))
        occupancy, = CONFIG['binary_sensor']
        self.assertEqual(occupancy['name'], 'Occupancy')
        self.assertEqual(occupancy['pin'], dict(number='${sen0609_occupancy_pin}', mode='INPUT_PULLDOWN'))
        self.assertNotIn('uart.write', SOURCE)
        builds = list(ROOT.glob('everything-presence-lite-ha-sen0609*.yaml'))
        self.assertEqual(len(builds), 4)
        for path in builds:
            source = path.read_text(encoding='utf8')
            self.assertIn('!include common/sen0609-base.yaml', source)
            self.assertNotIn('mmwave_sensor', source)
            self.assertNotIn('uart.write', source)

    def test_readback(self):
        script, = CONFIG['script']
        self.assertEqual(script['mode'], 'restart')
        self.assertEqual(script['then'][-1]['lambda'], 'id(radar).query_params();')
        for name in ['mmwave_on_latency', 'mmwave_off_latency']:
            self.assertEqual(NUMBERS[name]['set_action'][-1], {'script.execute': script['id']})
        for name in ['mmwave_distance_max', 'mmwave_trigger_distance']:
            self.assertEqual(NUMBERS[name]['max_value'], 20)

    def test_off_latency_slider(self):
        slider = NUMBERS['mmwave_off_latency']
        self.assertEqual((slider['min_value'], slider['max_value'], slider['step']), (10, 600, 5))
        self.assertNotIn('initial_value', slider)
        self.assertEqual(slider['set_action'][0]['number.set'], {'id': 'radar_off', 'value': 'return x;'})

    def test_range_edits(self):
        native = next(n for n in CONFIG['number'] if n['platform'] == 'dfrobot_sen0609')
        functions = {
            'set_distance()': next(b for b in CONFIG['button'] if b['id'] == 'set_distance')['on_press'][0]['lambda'],
            'edit_trigger(float x)': NUMBERS['mmwave_trigger_distance']['set_action'][0]['lambda'],
            'receive_trigger(float x)': native['trigger_range']['on_value'][0]['lambda'],
            'receive_off_latency(float x)': native['off_latency']['on_value'][0]['lambda'],
        }
        source = HARNESS + ''.join('void ' + name + ' {\n' + body + '\n}\n' for name, body in functions.items()) + CASES
        with tempfile.TemporaryDirectory() as folder:
            cpp = Path(folder) / 'test.cpp'
            exe = Path(folder) / 'test.exe'
            cpp.write_text(source, encoding='utf8')
            compiler = shlex.split(os.environ.get('CXX', 'c++'))
            subprocess.run([*compiler, '-std=c++17', str(cpp), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


HARNESS = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#define id(x) x
#define ESP_LOGW(...) ((void)0)
namespace dfrobot_sen0609 {
enum Setting { NUMBER_MIN_RANGE, NUMBER_MAX_RANGE, NUMBER_TRIGGER_RANGE };
}
struct Number {
  float state;
  bool has_state() const { return std::isfinite(state); }
  void publish_state(float x) { state = x; }
};
Number mmwave_distance_min{0.6f}, mmwave_distance_max{6}, mmwave_trigger_distance{6};
Number radar_min{0.6f}, radar_max{6}, mmwave_effective_trigger_distance{6};
Number mmwave_off_latency{NAN};
float draft_min = -1, draft_max = -1, draft_trigger = -1;
bool submitting = false;
struct { int calls = 0; void execute() { ++calls; } } verify_settings;
void receive_trigger(float x);
struct {
  float trigger = 6;
  void control_number(dfrobot_sen0609::Setting setting, float value) {
    using namespace dfrobot_sen0609;
    if (setting == NUMBER_MIN_RANGE) radar_min.state = value;
    if (setting == NUMBER_MAX_RANGE) radar_max.state = value;
    if (setting == NUMBER_TRIGGER_RANGE) {
      trigger = value;
      receive_trigger(value);
    }
    assert(radar_min.state <= trigger && trigger <= radar_max.state);
  }
} radar;
struct Trigger {
  float pending;
  Trigger &make_call() { return *this; }
  Trigger &set_value(float x) { pending = x; return *this; }
  void perform() { radar.control_number(dfrobot_sen0609::NUMBER_TRIGGER_RANGE, pending); }
} radar_trigger;
"""

CASES = r"""
int main() {
  receive_off_latency(5);
  assert(mmwave_off_latency.state == 5 && verify_settings.calls == 0);
  edit_trigger(4);
  assert(radar.trigger == 4 && mmwave_effective_trigger_distance.state == 6);
  receive_trigger(4);
  assert(mmwave_effective_trigger_distance.state == 4);

  // Trigger first, old range still active. Unrelated readback must keep the edit.
  edit_trigger(12);
  receive_trigger(4);
  assert(mmwave_trigger_distance.state == 12 && radar.trigger == 4);
  assert(verify_settings.calls == 1);
  mmwave_distance_max.state = 12;
  set_distance();
  assert(radar.trigger == 12 && radar_max.state == 12 && draft_trigger < 0);
  assert(verify_settings.calls == 2);
  assert(mmwave_off_latency.state == 5);
  receive_off_latency(15);
  assert(mmwave_off_latency.state == 15);

  mmwave_distance_max.state = 3;
  set_distance();
  receive_trigger(3);
  assert(radar.trigger == 3 && mmwave_trigger_distance.state == 12);
  assert(mmwave_effective_trigger_distance.state == 3);
  mmwave_distance_max.state = 12;
  set_distance();
  assert(radar.trigger == 12);

  // An older module may have a trigger outside the saved range.
  radar_max.state = 3;
  mmwave_distance_min.state = 12;
  mmwave_distance_max.state = 3;
  mmwave_trigger_distance.state = 2.4f;
  set_distance();
  assert(radar_min.state == 3 && radar_max.state == 12 && radar.trigger == 3);
  mmwave_distance_min.state = mmwave_distance_max.state = 25;
  mmwave_trigger_distance.state = 25;
  set_distance();
  assert(radar_min.state == 19.9f && radar_max.state == 20 && radar.trigger == 20);
  mmwave_distance_min.state = 0.6f;
  mmwave_distance_max.state = 0;
  set_distance();
  assert(radar_max.state == 2.4f && radar.trigger == 2.4f);
  radar_min.state = mmwave_distance_min.state = 0.3f;
  set_distance();
  assert(radar_min.state == 0.3f);
  const int calls = verify_settings.calls;
  mmwave_distance_min.state = NAN;
  set_distance();
  assert(verify_settings.calls == calls);
}
"""

if __name__ == '__main__':
    unittest.main()

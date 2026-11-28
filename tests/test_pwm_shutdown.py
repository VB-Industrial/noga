"""Exercise the actual G431 bridge-disable method against the shipped HAL macros."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / '.upstream/RUKA3/Boards/g431'


def test_bridge_disable_clears_moe_with_active_channels(tmp_path):
    if not ROOT.exists():
        pytest.skip('RUKA3 source checkout required')
    header = (ROOT / 'Drivers/STM32G4xx_HAL_Driver/Inc/stm32g4xx_hal_tim.h').read_text()
    macros = []
    for name in ('__HAL_TIM_MOE_ENABLE', '__HAL_TIM_MOE_DISABLE',
                 '__HAL_TIM_MOE_DISABLE_UNCONDITIONALLY'):
        lines = header[header.index('#define ' + name + '('):].splitlines()
        definition = []
        for line in lines:
            definition.append(line)
            if not line.endswith('\\'):
                break
        macros.append('\n'.join(definition))
    driver = (ROOT / 'Drivers/libvoltbro/voltbro/motors/bldc/vbdrive/vbdrive.hpp').read_text()
    begin = driver.index('HAL_StatusTypeDef set_bridge_outputs_enabled(bool enabled)')
    opening = driver.index('{', begin)
    depth = 1
    end = opening + 1
    while depth:
        depth += (driver[end] == '{') - (driver[end] == '}')
        end += 1
    method = driver[begin:end]
    source = '''
#include <cassert>
#include <cstdint>
constexpr uint32_t TIM_BDTR_MOE = 1U << 15;
constexpr uint32_t TIM_CCER_CCxE_MASK = 0x1111U;
constexpr uint32_t TIM_CCER_CCxNE_MASK = 0x444U;
using HAL_StatusTypeDef = int;
constexpr int HAL_OK = 0;
uint32_t HAL_GetTick() { return 1; }
struct Timer { uint32_t CCER = 0x555; uint32_t BDTR = TIM_BDTR_MOE; };
struct Handle { Timer* Instance; };
''' + '\n'.join(macros) + '''
struct Drive {
    bool _is_on = true;
    uint32_t bootstrap_charge_deadline_ms = 42;
    uint32_t bootstrap_charge_time_ms = 10;
    Handle* htim;
    struct Gate { int clear_faults() { return HAL_OK; } } gate_driver;
    void force_bootstrap_charge() {}
    void quit_stall() {}
''' + method + '''
};
int main() {
    Timer timer; Handle handle{&timer}; Drive drive; drive.htim = &handle;
    assert(drive.set_bridge_outputs_enabled(false) == HAL_OK);
    assert(!drive._is_on);
    assert(drive.bootstrap_charge_deadline_ms == 0);
    assert((timer.BDTR & TIM_BDTR_MOE) == 0);
    assert(timer.CCER == 0x555); // Channels remain configured for later explicit enable.
    assert(drive.set_bridge_outputs_enabled(true) == HAL_OK);
    assert(timer.BDTR & TIM_BDTR_MOE);
    assert(drive.set_bridge_outputs_enabled(false) == HAL_OK);
    assert((timer.BDTR & TIM_BDTR_MOE) == 0);
}
'''
    cpp = tmp_path / 'shutdown.cpp'
    cpp.write_text(source)
    binary = tmp_path / 'shutdown'
    subprocess.run(['c++', '-std=c++20', str(cpp), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)

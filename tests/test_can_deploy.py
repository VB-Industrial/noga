import importlib.util
import json
from copy import deepcopy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "can_profile", ROOT / "deploy/upstream/can_profile.py"
)
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)


def reference():
    return json.loads((ROOT / "tests/fixtures/reference_can0.json").read_text())


def test_reference_bit_timing_passes_with_linux_supported_queue():
    observed = reference()
    observed["txqlen"] = 32767
    assert profile.verify_active(observed, "1m4") == "ERROR-ACTIVE"
    commands = profile.commands("can0", "1m4")
    assert ["ip", "link", "set", "dev", "can0", "txqueuelen", "32767"] in commands


@pytest.mark.parametrize("change", ["queue", "clock", "data_bitrate"])
def test_deployment_verification_rejects_incompatible_actual_state(change):
    observed = deepcopy(reference())
    observed["txqlen"] = 32767
    if change == "queue":
        observed["txqlen"] = 65535
    elif change == "clock":
        observed["linkinfo"]["info_data"]["clock"] = 20000000
    else:
        observed["linkinfo"]["info_data"]["data_bittiming"]["bitrate"] = 8000000
    with pytest.raises(ValueError):
        profile.verify_active(observed, "1m4")

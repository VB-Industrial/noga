# Existing RUKA3 CAN profile utility

The baseline for `can_profile.py` was obtained byte-for-byte from `/opt/ruka3/can_profile.py` on the
user-designated reference Raspberry Pi `pi@192.168.1.121` (`vrhand`), 2026-11-27.
It matches `VB-Industrial/RUKA3` commit
`f8ccb2a64cd7814637482a5e81dd62ba2c5aefbf`, path `tools/can_profile.py`.

SHA256: `f96d0a8454bd7365cf82c7e7925310c8e5778ea076639783a3699d06e39068d7`.
License: [MIT, copyright VB-Industrial](LICENSE.RUKA3).

This is a deployment utility reused unchanged, not a new CAN agent or protocol.
The HAT is `seeed-can-fd-hat-v2`, two MCP251xfd controllers at 40 MHz. The user
confirmed the reference network's 1M/4M profile for the G431 knee controller.
Do not run this utility against another HAT without inspecting its capabilities.

## Adaptation for the target Ubuntu 26.10 kernel

The deployed file differs from the reference by the attached `can_profile.patch`:
`TX_QUEUE_LEN=32767` replaces the old 65535 in apply and verification. All CAN
bit timing values are unchanged. The original SHA above identifies the baseline;
the adapted SHA is recorded as `deployment_reference.adapted_sha256` in
`docs/upstream.lock.json` and checked by the installer.

The target kernel rejected 65535 with `integer out of range`; 32767 was tested
successfully. Linux now caps IFLA_TXQLEN at S16_MAX:
https://github.com/torvalds/linux/commit/1aa9e143bf51405665a793d4cc925e1c4f0c5922

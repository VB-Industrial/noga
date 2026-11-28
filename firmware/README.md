# VBDrive + VBBoot для стенда «Нога»

Основа: VBCores/VBDrive `a7cff73ed7a824d114a966d15961b1a0be0bfed0`,
VBBoot `cff25d8edd2e8473076ccd912873c0a4eefe6b97`, libvoltbro
`da85540798da6484f2e16ef8d0d988f83d2335f5`.
Полные SHA и хэши образов/патчей: [manifest.json](manifest.json).
Патчи применены только к отдельному `.upstream/VBDrive`; соседний рабочий
репозиторий VBDrive не изменялся.

## Профиль

- STM32G431, 128 KiB flash, 32 KiB SRAM. Проверенный UID в manifest.
- VBBoot: `0x08000000..0x08002fff`; приложение: `0x08003000..0x0801ffff`.
- Приложение: штатный MinSizeRel; VBBoot: штатный Release. ARM GCC 13.2.1.
  Обычный Release приложения превысил 116 KiB на 2908 байт;
  MinSizeRel загрузчика не прошёл upstream ограничение 12000 байт.
  Поэтому собираются раздельно и объединяются штатным merge script.
- Размер приложения по linker: 101556 B flash / 30032 B RAM;
  VBBoot: 9564 B flash / 1608 B RAM. Запас и fast-loop timing надо проверять
  перед разрешением реального управления; двигательные опыты не выполнялись.
- CAN-FD ISO 1M/4M, sample points 75% / 80%. При CAN clock 80 MHz:
  nominal prescaler 1, SEG1=59, SEG2=20, SJW=2;
  data prescaler 2, SEG1=7, SEG2=2, SJW=2.
- На старте приложение сохраняет эти сетевые скорости в общем config block,
  если они отличались. Node ID и остальные поля не меняются.
- Автоматическое включение PWM при старте приложения отключено.
  Команды enable/движения и автоматическая калибровка при прошивке не вызываются.
- VBBoot extended CAN ID, configured ID из общей EEPROM-конфигурации;
  fallback ID upstream `0x444`, fallback CAN 1M/4M. Готовый transport/loader
  upstream переиспользуется без нового протокола.

В загруженной конфигурации исходного мотора было: node 109,
nominal enum 4 (1M), data enum 3 (8M), was_configured=0.
После старта: node 109, nominal 4, data 2 (4M), was_configured=0.
Побайтное сравнение 158 байт загруженного config изменилось **только в offset 10**
(3→2). Калибровка и силовые лимиты не настраивались. Исходное приложение
уже было не сконфигурировано; свежая прошивка не превращает это состояние
в готовность к движению.

## Получение и сборка

Инициализировать pinned VBDrive с его submodules, затем:

```bash
git -C .upstream/VBDrive apply ../../firmware/vbdrive-noga.patch
git -C .upstream/VBDrive/Drivers/libvoltbro apply ../../../../firmware/libvoltbro-can1m4.patch
git -C .upstream/VBDrive/VBBoot apply ../../../firmware/vbboot-can1m4.patch
```

Пути патчей выше разрешаются относительно cwd указанного git -C.
CMSIS-DSP archive отсутствует в checkout upstream. Использована имеющаяся
`RUKA3/Boards/g431/Drivers/CMSIS/Lib/GCC/libarm_cortexM4lf_math.a`, SHA256:
`73e7c4f8ce6ac7c3909c90a2ef0dd6d8cf99119969057c1cb898ea3bf9b40d96`.
Она скопирована в `Drivers/CMSIS/DSP/Lib/GCC/` отдельного checkout.
Заголовок arm_math.h совпадает с соседним VBDrive по hash. Архив не изменялся.

Для обоих build directories используется toolchain
`cmake/gcc-arm-none-eabi.cmake`, Ninja, `CYPHAL_NNVG_EXECUTABLE` из проектного venv,
`BOOTLOADER_FDCAN_ID_FORMAT=extended`, `BOOTLOADER_USE_EEPROM_CONFIG=ON`.

```bash
cmake --build .upstream/VBDrive/build/Release --target VBBoot_firmware
cmake --build .upstream/VBDrive/build/MinSizeRel --target VBDrive
cmake -DBOOT_HEX="$PWD/.upstream/VBDrive/build/Release/VBBoot/VBBoot.hex" \
  -DAPP_HEX="$PWD/.upstream/VBDrive/build/MinSizeRel/VBDrive.hex" \
  -DOUT_HEX="$PWD/runs/swd-vbdrive-20261127/VBDrive_full.hex" \
  -DBOOT_START=0x08000000 -DBOOT_END=0x08003000 \
  -DAPP_START=0x08003000 -DAPP_END=0x08020000 \
  -P .upstream/VBDrive/cmake/merge_vbdrive_hex.cmake
```

Для будущего CAN-обновления использовать **VBDrive.hex**, только приложение.
**VBDrive_full.hex** предназначен для первичной SWD-установки.

## Проверка SWD

Использован Windows OpenOCD 0.12 через WSL interop и ST-Link V2
`0670FF534867784967224812`. Linux USB в WSL недоступен; Windows видит ST-Link.
Перед стиранием проверены UID, flash size и сохранены две совпавшие полные копии
flash и SRAM. Перед остановкой снят TIM1 MOE. Option bytes сохранены.

Запись потребовала `reset init`: первая попытка RAM loader после простого halt
завершилась таймаутом. После reset init запись и verify успешны. Полное чтение
128 KiB после записи совпало с образцом с заполнением незанятых областей FF:
`f6907656b3a83e2b45aeed5a23dd1426a353839106de84a38993f6bf143ba5b9`.
После reset/run SWD подтвердил NBTP=`02003a13`, DBTP=`00810611`,
CCCR=`00001300`, TIM1 BDTR=`02002000` (MOE=0).

Проверки upstream: parameter_interfaces, refactor_contracts, thermal_protection
проходят; VBBoot config tests — 4 passed. Проект leg после корректировки
семантики firmware_rev — 49 passed.

`firmware_rev` здесь — semantic version tag `5.0.0`, а не SHA Git. Поэтому для
точной идентификации сборки нужны также manifest, patch hashes и SHA образа.
Начальное предположение адаптера leg о 16-hex firmware_rev исправлено.

Артефакты и backup находятся в `runs/swd-vbdrive-20261127/` (не входят в Git).


## После SWD-прошивки: связь подтверждена

2026-11-27 владелец подтвердил 60 Ω на подключённой линии. SWD-чтение
показало в прежней конфигурации data baud 8M. Установлены VBDrive + VBBoot
с профилем 1M/4M и sample points 75%/80%; подробности и backup —
этот документ.
После включения Pi can0 ERROR-ACTIVE, TEC=0, REC=0, bus-errors=0.
За 6 секунд приняты 6 heartbeat узла 109; GetInfo и чтение регистров
успешны, firmware_rev=5.0.0, gear=10, cmd_errors=0, is_fault=false.
can1 DOWN. Прежние ошибки при обмене больше не воспроизводятся.
Heartbeat health=2 / mode=2: мотор остаётся не сконфигурированным,
лимиты NaN, is_on и моторная телеметрия недоступны. Это не готовность
к движению. PWM после запуска проверен по SWD: MOE=0.
Артефакты: runs/swd-vbdrive-20261127/post-flash-{passive,diagnose}.json
и post-flash-can-status.txt. Предыдущие разделы описывают историю диагностики.

## Подготовленная поддержка калибровки по CAN

Новая сборка, установленная 2026-11-28, описана в [calibration-can.md](calibration-can.md).
Она добавляет CAN-запуск общей с UART процедуры и чтение признака сохранённой
калибровки из EEPROM без движения. Исторический `manifest.json` выше продолжает
описывать фактически прошитый образ; новый образ имеет отдельный manifest.

Переход на RUKA3 для ноги: [профиль и проверка](ruka3-noga.md),
[manifest](ruka3-noga.manifest.json), [patch](ruka3-noga.patch).

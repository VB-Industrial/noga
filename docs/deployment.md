# Развёртывание и диагностика

## Состояние проверки

Развёртывание на `noga1` (`192.168.1.104`) и настройки подтверждённого HAT
описаны в [pi104_deployment.md](pi104_deployment.md). Ниже сохранена общая
инструкция; фактическая ОС Pi — Ubuntu 26.10, проект использует отдельный Python 3.12.

Пакет и синтетический Cyphal transport проверены на Linux x86_64/Python 3.12.
Целевая Pi 4 и её HAT в этой работе не подключались. База для первого стенда:
**Ubuntu Server 24.04 LTS ARM64/headless, Python 3.12**, как в соседнем RUKA.
Это выбранная база установки, а не заявление об аппаратной приёмке.
Поддержка модели IMU пока не выбрана. ROS/GUI/коммуникационный демон не нужны.

## Обычный компьютер, без CAN

```bash
sudo apt install python3-venv git
bash deploy/install.sh
source .venv/bin/activate
python examples/mock_experiment.py --scenario sine --output runs/first
python examples/analyze.py runs/first/data.csv
```

Скрипт ставит только локальный venv, проверяет Python 3.12, использует
`deploy/constraints-py312.txt`. Для установленного отдельно Python 3.12 используйте
`NOGA_PYTHON=/absolute/path/to/python3.12 bash deploy/install.sh --dev`.
Системный Python не меняется. Вручную для другого Python >=3.11:
`python3 -m venv .venv`, `.venv/bin/pip install -e '.[dev]'` без этого constraints.
Для воспроизводимости зафиксированы транзитивные версии на x86_64; наличие
ARM64 wheels/установка полного стека на конкретной Pi ещё требуют проверки.

## CAN-зависимости и DSDL

На выбранной Ubuntu базе нужны инструменты SocketCAN и сборки Python extensions:

```bash
sudo apt install can-utils iproute2 build-essential python3-dev libpcap-dev
bash deploy/install.sh --dev
source .venv/bin/activate
export PYTHONPATH="$PWD/.upstream/types"
pytest -q
```

`--can` ставит CAN-инструменты без dev extras; `--dev` — вместе с тестами.
`tools/prepare_upstream.py` получает точные SHA VBBoot и DSDL из lock-файла,
проверяет контрольные суммы и генерирует Python-типы Nunavut/PyCyphal.
Полные чужие исходники не копируются в наш Git. Dirty/другой SHA в `.upstream`
отклоняется; скрипт не сбрасывает изменения.

Если среда запущена из ROS shell, его PYTHONPATH может добавлять системные
пакеты в venv. Установочный скрипт исключает его только для своих процессов;
для запуска используйте отдельный shell либо PYTHONPATH только с нашими DSDL.

## CAN HAT / SocketCAN

Для конкретной установки владелец подтвердил тот же HAT, что на `192.168.1.121`:
`seeed-can-fd-hat-v2`, два MCP251xfd 40 MHz, профиль **1M/4M** для G431.
Исходный скрипт RUKA3 с одной адаптацией TX-очереди и его MIT license сохранены в
`deploy/upstream/`; SHA проверяется установщиком. На новом ядре очередь 32767 вместо 65535;
биттайминг без изменений. Настройка этого HAT:

```bash
sudo bash deploy/install-canhat.sh
# После завершения пакетных операций — reboot для загрузки overlay.
# Затем проверка без изменения параметров:
python3 /opt/noga/can_profile.py --profile 1m4 --interfaces can0 --check
```

Служба `canstarter.service` поднимает can0 (к нему подключён привод),
опускает can1 и запускает только настройку CAN. Старый
`/opt/voltbro/canhat/canhat_setup.py` на эталоне содержит 1M/8M, но перекрыт
systemd drop-in RUKA3; ориентироваться нужно на effective ExecStart, не на этот
старый файл. Сетевые настройки IP/Wi-Fi эталона не переносились.

Не выбирать overlay, SPI частоту, IRQ и oscillator наугад. Сначала установить
модель HAT и проверить её руководство. Для модуля на MCP251xfd 40 MHz можно
переиспользовать существующий `RUKA3/tools/can_profile.py`:

```bash
python3 ../RUKA3/tools/can_profile.py --interfaces can0 --profile 1m4 --inspect
python3 ../RUKA3/tools/can_profile.py --interfaces can0 --profile 1m4
```

Вторая команда только печатает план. `--apply` останавливает интерфейс,
меняет его настройки и требует root — применять только после подтверждения
скоростей всех устройств. 1M/4M — проверенный профиль другого проекта,
не назначенная скорость «Ноги». Текущий standalone VBDrive default 1M/8M;
фактические настройки берутся из устройства/EEPROM и загрузчика.
Classic-only HAT не считать совместимым с текущим FD/BRS стеком.

Пассивные проверки:

```bash
ip -details -statistics link show can0
cat /sys/class/net/can0/mtu
candump -L can0
```

MTU CAN-FD обычно 72; наличие интерфейса не доказывает корректную терминацию,
биттайминг или связь. Не посылать тестовые CAN-команды в неизвестную сеть.
`yakut monitor` использует стандартные Heartbeat/GetInfo для обнаружения;
локальный node ID задаётся явно и должен быть свободен:

```bash
export UAVCAN__NODE__ID="$HOST_NODE_ID"
export UAVCAN__CAN__IFACE=socketcan:can0
export UAVCAN__CAN__MTU=64
yakut monitor
python tools/diagnose.py --channel can0 --local-node-id "$HOST_NODE_ID" --node-id "$DRIVE_NODE_ID"
```

Переменные выше — **реальные проверенные значения**, не автоматически назначаемые
IDs. Диагностика не разрешает движение и не пишет регистры. Отдельный
коммуникационный агент не требуется: PyCyphal открывает SocketCAN непосредственно.
Существующий canstarter/systemd можно использовать для настройки CAN; установщик
«Ноги» ничего не добавляет в автозапуск. Движения никогда не запускаются systemd.

## Read-only Leg на Pi

Создайте отдельный локальный YAML, основываясь на example.yaml:
`motor.backend: vbdrive_readonly` с полями `channel`, `local_node_id`, `node_id`,
`expected_firmware_rev` (semantic version tag). Значения — только из диагностики и
проверенного бинарника. Эта версия адаптера допускает исследованный `5.0.0`;
другие ревизии требуют отдельной проверки контракта. IMU пока `backend: "null"`; `require_imus: false`.
Все safety thresholds нужно выбрать для стенда, а не копировать из mock.

```bash
python examples/record_readonly.py --config configs/local-stand.yaml --output runs/readonly
```

При открытии адаптер проверяет firmware_rev и наличие vbdrive_model, затем
отключает PWM записью `is_on=0` с readback. Это **не пассивная** команда;
собственно `tools/diagnose.py` остаётся пассивным. Начальные строки лога могут
содержать unknown/stale до первых пакетов. Fault защёлкивается; explicit reset
допустим только после устранения причин. В этом адаптере enable и любые цели
всегда UnsupportedOperation, независимо от конфигурации.

## Штатный VBBoot

Только отдельная сервисная операция на механически разгруженном стенде с
независимой изоляцией силовой части: firmware может сама разрешать PWM при boot.
Остановить Wizard, Yakut, другие агенты и исследовательские скрипты. Общий lock
защищает только кооперативные процессы «Ноги» одного пользователя; не все клиенты
SocketCAN. Не пытаться автоматически остановить чужие службы.

Сначала preview, где ни CAN, ни uploader не запускаются:

```bash
python tools/vbboot.py --hex "$APP_HEX" --channel can0 \
  --local-node-id "$HOST_NODE_ID" --node-id "$DRIVE_NODE_ID" \
  --boot-can-id "$BOOT_RAW_CAN_ID" --id-format "$BOOT_ID_FORMAT" \
  --app-end "$APP_END_ADDRESS" --firmware-before "$OLD_REV" --firmware-after "$NEW_REV" --brs
```

Значения raw ID, format, BRS и app-end должны соответствовать **установленному**
VBBoot. Не считать Cyphal node ID равным raw bootloader ID. Используется только
application-only HEX; bootloader/full образ отклоняется ещё в preview.
Для реальной операции добавить `--execute --mechanically-unloaded` после
фактической разгрузки. Сервис вызывает pinned upstream uploader, проверяет
flash_complete/CRC upstream, identity и revision после возврата, затем OFF.
Первичная установка самого VBBoot через SWD — вне этой утилиты.

При таймауте/ошибке не повторять обновление вслепую: сохранить вывод и проверить
standalone CAN/boot состояние штатным инструментом. Обёртка не гарантирует
отключение при оборванной шине. В этой разработке ни один контроллер не прошивался.

## IMU и производительность

Пока драйвер и электрический интерфейс не подтверждены, аппаратные регистры,
I2C адреса и SPI режимы не настраивать. После выбора проверить независимую
адресацию двух IMU, валидность/калибровку, единицы, timestamp и монтаж.

На Pi запустить mock запись по 60 секунд на 50/100/200 Hz, затем read-only
аппаратную запись. Сохранить OS/kernel/Python, hash config/upstream, нагрузку CPU,
частоту/длительность/jitter, missed_deadlines, возраст каждого канала, drops.
Сравнить p50/p95/p99/max и задержку CSV. Результаты x86 не являются результатами
Pi. Обычный Python/Linux не даёт hard realtime. Watchdog библиотеки проверяется
при update/команде; зависший процесс им не защищён.

## Yakut в обычном shell пользователя pi

На ноге `~/.local/bin/yakut` ссылается на `~/noga/deploy/yakut`.
Обёртка подключает venv и сгенерированные DSDL из `.upstream/types`, задаёт
SocketCAN `can0`, MTU 64 и отдельный локальный node ID 120. Переменные
`UAVCAN__*`, явно заданные пользователем, имеют приоритет.

```bash
yakut reg 109 fw_rev
yakut reg 109 arm
yakut sub -N 1 1001:voltbro.foc.state_simple.1.0
yakut monitor
```

Команда доступна после входа в login shell. В уже открытом терминале при
необходимости выполните `export PATH="$HOME/.local/bin:$PATH"`.
Локальный node ID 120 нельзя одновременно использовать во втором процессе.

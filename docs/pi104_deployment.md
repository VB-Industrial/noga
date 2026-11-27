# Развёртывание прототипа на noga1

Дата: 2026-11-27. Цель: `pi@192.168.1.104`, каталог `/home/pi/noga`.
Пароль в файлы проекта, конфигурацию и журналы не сохранялся.

## Что установлено и проверено

- Raspberry Pi 4 Model B Rev 1.5, ARM64, 2 GB RAM, SD 16 GB.
- Существующая Ubuntu 26.10 сохранена; системный Python 3.14 не заменялся.
- Для проекта отдельно установлен CPython **3.12.16** через uv **0.13.10**.
  uv ARM64 binary проверен по SHA256
  `14590f644805a6234ffe071154340669e38137f38e60aa9629690119704107d2`.
  Использован механизм [managed Python uv](https://docs.astral.sh/uv/guides/install-python/).
- `.venv` в каталоге проекта: noga-leg 0.1.0, PyCyphal 1.27.1, Yakut 0.14.2,
  Nunavut 2.3.1 и dev extras. Версии из `deploy/constraints-py312.txt` установились
  на ARM64; psutil и cobs успешно собраны на самой Pi.
- Upstream VBBoot и DSDL получены по pinned SHA, контрольные суммы проверены,
  Python-типы сгенерированы в `.upstream/types`.
- `pip check`: зависимостей с нарушенными требованиями нет.
- **45 tests passed**, Ruff check / format check прошли. Mock sine + CSV/replay
  и offline анализ запускаются на Pi.
- Установлены can-utils, build-essential, libpcap-dev и pkg-config.
  Автообновление, уже работавшее при подключении, было остановлено SIGTERM
  после его текущего минимального пакетного шага; dpkg audit чистый.
  Постоянные настройки автоматических обновлений не отключались.
- Выполнена перезагрузка для загрузки HAT overlay. Фактическое ядро после неё:
  `7.3.0-1004-raspi`. Chrony синхронизировал время после старта без RTC.

## Настройки HAT с эталона владельца

На `192.168.1.121` (`vrhand`, Ubuntu 24.04, ядро 6.8.0-1010-raspi)
выполнена только read-only проверка. Сетевые настройки и службы эталона
не изменялись. Владелец подтвердил тот же HAT и биттайминг G431 **1M/4M**.

Overlay: `seeed-can-fd-hat-v2`. Два MCP2518FD через драйвер mcp251xfd,
oscillator 40 MHz, SPI max-frequency 20 MHz. Linux mapping совпал:

| Интерфейс | SPI | IRQ GPIO |
|---|---|---|
| can0 | spi0.1 | 24 |
| can1 | spi0.0 | 25 |

| Параметр | Nominal | Data |
|---|---|---|
| Bitrate | 1,000,000 bit/s | 4,000,000 bit/s |
| Sample point | 0.750 | 0.800 |
| tq | 25 ns | 25 ns |
| prop-seg | 14 | 3 |
| phase-seg1 | 15 | 4 |
| phase-seg2 | 10 | 2 |
| SJW | 1 | 2 |
| BRP | 1 | 1 |

ISO CAN-FD, BERR-REPORTING on, restart-ms=1000, normal mode.
Новое ядро дополнительно включает поддерживаемый драйвером TDC-AUTO.

На эталоне effective ExecStart `canstarter.service` идёт из drop-in RUKA3
и применяет 1M/4M. Старый `/opt/voltbro/canhat/canhat_setup.py` содержит 1M/8M,
но на эталоне не исполняется. Скопирован **действующий** профиль RUKA3,
не старый файл. Исходный SHA/хэш и адаптация записаны в `upstream.lock.json`.

## Единственная адаптация профиля

Эталон задаёт txqueuelen=65535. Новое ядро отклоняет его с `integer out of range`.
Лимит в Linux теперь S16_MAX=32767: [upstream изменение ядра](https://github.com/torvalds/linux/commit/1aa9e143bf51405665a793d4cc925e1c4f0c5922).
Профиль адаптирован только для очереди **32767**, биттайминг сохранён полностью.
Патч находится в `deploy/upstream/can_profile.patch`, исходная MIT license рядом.
Четыре регрессионные проверки используют снимок настоящих параметров эталона.

`deploy/install-canhat.sh` проверяет hash адаптированного скрипта, сохраняет
backup `config.txt` в `/var/backups/noga`, устанавливает root-owned
`/opt/noga/can_profile.py`, overlay и `canstarter.service`.
В автозапуске только настройка интерфейсов; исследовательские алгоритмы,
разрешение движения и обновление firmware автоматически не запускаются.

## Первоначальная диагностика CAN

Оба контроллера HAT определились, профиль 1M/4M применился и проверен по
фактическим значениям ядра. Однако **приём привода пока не подтверждён**:

- can1: UP, ERROR-ACTIVE, tx/rx error counters 0, валидного трафика не обнаружено.
- can0: после включения — ERROR-PASSIVE, rx error counter 133, непрерывные
  bit-stuffing/bus-error события. Ядро также сообщает SPI CRC read errors.
  Нулевое число валидных принятых пакетов. Причина пока не установлена;
  нельзя объявлять это ни исправной связью, ни доказанным дефектом SPI/HAT.
- На обоих каналах 5-секундный анонимный PyCyphal listener не обнаружил
  Heartbeat/State. Он не посылал запросов или управляющих команд.
- **can0 временно DOWN**, чтобы прекратить поток ошибок. Биттайминг сохранён;
  can1 остаётся UP. Автозапуск канала после следующей перезагрузки остаётся
  настроенным; перед ней нужно разобраться с физическим подключением.

Дополнительно выполнен короткий внутренний loopback именно MCP2518FD:
100 публикаций штатного `voltbro.foc.State.1.0`, без управляющих команд.
Перед каждой отправкой проверялся флаг LOOPBACK, поэтому тестовые пакеты
не передавались во внешнюю CAN-сеть. TX counter +100, RX counter +200
(с учётом loopback/echo), прирост RX/TX errors 0, состояние ERROR-ACTIVE.
После теста loopback выключен, can0 оставлен DOWN. Это подтверждает работу
цифрового тракта в коротком тесте, но не исправность внешнего трансивера,
проводки/терминации или второго узла. SPI speed и CAN bit timing не менялись.

Позже владелец подтвердил: драйвер мотора подключён именно к can0.
Текущий выбор интерфейса описан ниже.
Далее проверить питание/подключение/терминацию и источник трафика. Не менять
подтверждённый 1M/4M на 1M/8M без новых доказательств. Нельзя проверять
аппаратный backend Leg до восстановления валидной связи и идентификации firmware.

## Короткое измерение производительности

Три прогона по 10 секунд, явно mock-устройства, привод выключен, CSV включён.
Проверка проводилась при фоновых ошибках can0; это не hard realtime acceptance
и не измерение задержек настоящих устройств.

| Задано | Фактическая средняя частота | p99 длительности тела | max jitter | Пропуски / CSV drops |
|---|---|---|---|---|
| 50 Hz | 50.0005 Hz | 0.952 ms | 0.121 ms | 0 / 0 |
| 100 Hz | 99.9983 Hz | 0.748 ms | 0.115 ms | 0 / 0 |
| 200 Hz | 199.9993 Hz | 0.993 ms | 4.014 ms | 0 / 0 |

Полные p50/p95/p99/max и CPU записаны в `runs/deployment-20261127/benchmark/report.json`.
Длинный эксперимент и CAN round-trip/реальные IMU требуют отдельного измерения.

## Запуск

```bash
ssh pi@192.168.1.104
cd ~/noga
source deploy/env.sh
python examples/mock_experiment.py --scenario sine --output runs/my-experiment
python examples/analyze.py runs/my-experiment/data.csv
```

Проверки:

```bash
pytest -q
systemctl status canstarter.service
ip -details -statistics link show can0
ip -details -statistics link show can1
python3 /opt/noga/can_profile.py --profile 1m4 --interfaces can0 --check
python tools/listen.py --channels can0 --duration 5
```

Артефакты установки находятся на Pi в `~/noga/runs/deployment-20261127/`,
копия — локально в игнорируемом `runs/deployment-pi104-20261127/target/`.
Источник развёртывания — локальный snapshot проекта с manifest; GitHub пока
не обновлялся. Firmware VBDrive не прошивалась, команды движения не посылались.

## Текущий выбор интерфейсов по указанию владельца

2026-11-27: **can0 UP**, **can1 DOWN**. Драйвер мотора подключён к can0.
Служба canstarter.service закрепляет этот выбор: ExecStartPre опускает can1,
ExecStart применяет подтверждённый профиль 1M/4M только к can0.
Служба enabled и active, её перезапуск и фактические интерфейсы проверены.

На can0 остаётся ERROR-PASSIVE, rx error counter 133. В повторном пассивном
прослушивании 3 секунды Heartbeat/State не обнаружены. Канал оставлен UP
по прямому указанию владельца; команды движения не посылались.

Продолжение: [диагностика ошибок can0](can0_diagnosis.md). Проверены
clock 40 MHz, SPI 5 MHz и пассивные варианты data phase; причина ошибок
пока не установлена. Ожидается замер сопротивления подключённой шины.


## После SWD-прошивки: связь подтверждена

2026-11-27 владелец подтвердил 60 Ω на подключённой линии. SWD-чтение
показало в прежней конфигурации data baud 8M. Установлены VBDrive + VBBoot
с профилем 1M/4M и sample points 75%/80%; подробности и backup —
[firmware/README.md](../firmware/README.md).
После включения Pi can0 ERROR-ACTIVE, TEC=0, REC=0, bus-errors=0.
За 6 секунд приняты 6 heartbeat узла 109; GetInfo и чтение регистров
успешны, firmware_rev=5.0.0, gear=10, cmd_errors=0, is_fault=false.
can1 DOWN. Прежние ошибки при обмене больше не воспроизводятся.
Heartbeat health=2 / mode=2: мотор остаётся не сконфигурированным,
лимиты NaN, is_on и моторная телеметрия недоступны. Это не готовность
к движению. PWM после запуска проверен по SWD: MOE=0.
Артефакты: runs/swd-vbdrive-20261127/post-flash-{passive,diagnose}.json
и post-flash-can-status.txt. Предыдущие разделы описывают историю диагностики.

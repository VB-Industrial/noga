# Обзор upstream и решение об интеграции

Проверено 2026-11-26. Основной привод — [VBCores/VBDrive](https://github.com/VBCores/VBDrive)
по прямому указанию владельца. Все полные SHA, URL и контрольные суммы ключевых
файлов находятся в [upstream.lock.json](upstream.lock.json). Использованы чистые
отдельные checkout; соседние рабочие репозитории не изменялись.

## Источники и совместимость

| Источник | Проверенная ревизия | Что использовать / ограничения |
|---|---|---|
| VBCores/VBDrive `main` | `a7cff73ed7a824d114a966d15961b1a0be0bfed0` | Основной контракт standalone, G431; не контракт RUKA3 |
| VBCores/VBBoot | `cff25d8edd2e8473076ccd912873c0a4eefe6b97` | Штатный uploader SocketCAN, совпадает с submodule текущего VBDrive |
| voltbro/cyphal-types | `6d1b907cb5a6dbb6427d6db55f763e47ca0d8975` | Ровно gitlink текущего VBDrive; актуальные State/MIT/Servo |
| OpenCyphal/public_regulated_data_types | `a229bb78e76c48a3082be163bc240b2c13ff2d89` | Ровно gitlink VBDrive, uavcan типы и сервисы |
| VBCores/libcxxcanard | gitlink `25718662d5d19c770d905804ffe8dba6f8487ecf` | Embedded/C++ стек; Python-клиент не нужно писать поверх его framing |
| VBCores/libvoltbro | gitlink `da85540798da6484f2e16ef8d0d988f83d2335f5` | Контуры на MCU, не Python-зависимость |
| VBCores/VBDriveWizard | `bbfd6b27ff53cade932eb460c09214c80422bcae` | Актуальный C++/Qt клиент настройки: Cyphal, Serial, VBBoot. Не headless Python SDK |
| VBCores/VBDrive_examples | `b8473dd786c51406a1d05d1005c27ab98d58cbee` | Примеры Arduino; готового Python-адаптера там нет |
| VB-Industrial/ruka_python | `c4514301a582231d07e00d45ac22eb8949f12d7c` | ROS2/MoveIt обёртки, не standalone VBDrive SDK |
| voltbro/bosch_imu_driver | `57ce5017ce2715cf843b7d400affb5e225c98692` | BNO055 по UART, ROS1/rospy; не выбран зависимостью MVP |
| neurobionics/opensourceleg | `c8a0871fba47c4c3ba7933c85018507f82e963b0`, 3.5.0 | Архитектурный референс, не runtime dependency |

Исследовались локальные `/home/robot/projects/VBDrive` (`60925b8…`, dirty),
`RUKA3` (`f8ccb2a…`, dirty), `bno055_cyphal_reader` (`0884732…`, dirty),
`libcxxcanard` (`c21e438…`, clean), а также `RUKA` и `theloop` без собственного
Git HEAD. Полные статусы в lock-файле — это наблюдения, не воспроизводимые pins.
Локальный VBDrive заметно отстаёт от upstream: старые расположения файлов,
другие Servo modes и EEPROM schema. Локальный исходник не доказывает версию
реального устройства. Подмодули тоже могут быть изменены.

## Как устроен существующий стек

1. Standalone VBDrive: MCU с libvoltbro/libcxxcanard, Cyphal/CAN-FD, стандартизованные
   GetInfo / register.Access / register.List / Heartbeat, прикладные DSDL voltbro.
   Wizard на Linux использует LinuxCAN C++ provider непосредственно.
   Проверенные места: `App/communications/cyphal/interface.hpp`, `setup.hpp`,
   `App/config/config.hpp`, Wizard `transport/cyphal_worker.cpp`.
2. RUKA3: `Boards/g431`, `Boards/g474` + общий `App`; общий контракт робота,
   профили и регистры; host — C++ ros2_control с libcxxcanard. Скрипты
   `tools/test_j4_current.py`, `tools/foc_trace.py` уже работают с PyCyphal.
   `ros2/ruka3_control/include/ruka3_control/cyphal_contract.hpp` задаёт
   feedback 1001, commands 1121–1126/1131–1136 для узлов 101–106.
   Это **не** протокол standalone VBDrive. Даже одинаковая G431 не делает
   прошивки взаимозаменяемыми. Firmware РУКИ не переносим на колено.
3. В `RUKA3/deploy/raspberry/` есть drop-in существующего `canstarter.service`:
   он настраивает интерфейсы, а не служит коммуникационным RPC-агентом.
   `tools/can_profile.py` проверяет MCP251xfd 40 MHz и готовит профили 1M/4M,
   1M/8M. Применение допустимо только после проверки HAT и **всей** шины.
4. Отдельный подходящий Python/CAN агент не найден. Поиск по локальным проектам
   и доступным GitHub-репозиториям по Bucephal/Buce/agent не дал релевантного
   результата. Это пробел в исследовании, не утверждение об отсутствии проекта.
   Новый агент не создаём. Прямое применение существующего PyCyphal — минимальный
   подтверждённый путь; если будет найден готовый совместимый агент, сменится
   только адаптер.

PyCyphal 1.27.1 и Yakut 0.14.2 указаны в локальном `RUKA/DEPENDENCIES.md`
как установленные на Pi 4 ARM64/Ubuntu 24.04; документ — свидетельство другого
проекта, не наша проверка целевой Pi. Для «Ноги» выбрана та же исходная база
Python 3.12/Ubuntu 24.04 ARM64 как **кандидат**. ROS не требуется.
[Официальный CAN API PyCyphal](https://pycyphal.readthedocs.io/en/stable/api/pycyphal.transport.can.html)
поддерживает SocketCAN/CAN-FD; переиспользуются transport, presentation и DSDL,
самостоятельного кодирования CAN кадров нет.

## Подтверждённый контракт VBDrive

- State 1.0 на subject **3811**: timestamp, `pos.radian`, `vel.radian_per_second`,
  `torq.newton_meter`. Фильтрация по source node ID обязательна.
- Servo 1.0 на **3407+node_id**: uint8 control_type, float32 set_point_value,
  optional command_idx. В pinned DSDL: VELOCITY_DIRECT=0, VELOCITY_RAMP=1,
  TORQUE_DIRECT=2, POSITION_DIRECT=3, POSITION_FILTER=4, POSITION_POLY=5,
  VOLTAGE_DIRECT=6. Старый локальный mapping 0–3 несовместим по смыслу.
- MIT 1.0 на **2107+node_id**: момент, положение, скорость, pos_gain, vel_gain.
- Положение/скорость/момент уже в исправленной системе выходного сустава;
  повторно делить на gear или менять знак нельзя. `ang_dir`, `ang_off`,
  `ang_enc` влияют на определение нуля. Температурные регистры уже в **K**.
- Ток и температуры не входят в State. Чтение отдельно через `bus_current`,
  `temp_mcu`, `temp_stator`; у каждого ответа свой host timestamp.
  `bus_current` обозначен upstream как рабочий ток, не отдельный DC-link
  датчик и не измеритель контактной силы. Torque — оценка привода.
- Измеренный mode в State отсутствует: сохраняем `None`, отдельно пишем команду.
  `is_on` — разрешение PWM, не доказательство питания/отсутствия hardware fault.
  `is_fault` upstream пока всегда false; не использовать его как достаточную
  защиту. Heartbeat health/status дополняет диагностику, но не заменяет её.
- `kp/ki/kd` относятся к току; позиционные коэффициенты — отдельные
  `servo_pos_*`, скоростные — `servo_vel_*`; MIT gains передаются в сообщении.
  Generic set_pd пока явно unsupported, неизвестные режимы не эмулируются.
- У этой ревизии firmware_rev — ближайший semantic version tag (фактически
  `5.0.0`), а GetInfo VCS field кодирует major/minor/patch. Это не git SHA
  и не хэш бинарника. Первоначальное описание здесь было исправлено после
  проверки CMake и сборки. Полный artifact hash и EEPROM schema нужны при вводе.

План будущих движений указан отдельно. Адаптер этой версии получает телеметрию,
идентифицирует ожидаемую прошивку и умеет **только отключать** силовую часть.
`tools/diagnose.py` пассивен и не пишет регистры; `Leg` с аппаратным адаптером
после успешной идентификации явно пишет `is_on=0` и проверяет ответ.

## Выявленные расхождения с требованиями безопасности

**Upstream может сам включать PWM при старте:** `App/app.cpp` вызывает
`request_startup_enable()`, реализованный в `state_manager.cpp` через
`restore_motor_enable`/`service_temperature`/`motor->start()`. После охлаждения
тоже есть автоматическое разрешение при нейтральной цели. `is_on=0` отменяет
восстановление; при недоступной связи хост не может это гарантировать.
Принцип «только явное включение после запуска/аварии» пока обеспечивается
в нашей библиотеке, **не доказан для установки в целом**. Не менять firmware
без отдельного решения; сначала аппаратный interlock и стендовая проверка.

В проверенном прикладном коде standalone VBDrive не найден command watchdog.
Сбой CAN вызывает перезапуск коммуникаций, что не доказывает снятие PWM.
RUKA3 `App/command_supervisor.hpp` имеет timeout 1000 ms, но
`docs/shared-motion.md` прямо описывает **hold с PWM**, а не отключение.
Автономное set_pos может продолжаться без новых команд. Перенос такой политики
на носимый демонстратор требует отдельного решения.

## VBBoot

Переиспользуется `tools/flash_bootloader_socketcan.py` выбранного VBBoot:
START/DATA/DONE, ACK и проверка size/CRC32 уже реализованы upstream.
Сервисная обёртка не реализует загрузчик. App start `0x08003000`; границу конца
нужно передавать явно по MCU. G431 и G474 имеют разные границы.

Application node ID, raw boot CAN ID и формат ID задаются раздельно. Значение
upstream default `0x444` не назначается нашему устройству автоматически.
Текущий upstream использует общий EEPROM block; RUKA3 pinned VBBoot
`eb91c35ce5c753dc2d2358e62b00c962c089b2e6` и её режим EEPROM отличаются.
Передавать параметры РУКИ в «Ногу» без проверки нельзя.

Наш сервис: preview/проверка HEX и hash по умолчанию; execute требует явно
указать механическую разгрузку; общий lock интерфейса, проверка identity/rev,
подтверждённое отключение, bootloader request, штатный uploader, проверка
возврата того же unique_id и ожидаемой firmware_rev, повторное отключение.
Lock кооперативный, только между процессами этого пользователя/проекта:
Wizard, Yakut и чужие агенты нужно остановить отдельно. CRC не заменяет
доказательство правильности выбранного образа/совместимости EEPROM.
**На оборудовании обновление не выполнялось.**

## IMU

- `voltbro/bosch_imu_driver/nodes/bosch_imu_node.py`: готовый BNO055 UART + ROS1,
  собственная работа с регистрами. Не переносим низкоуровневый код.
- Локальная прошивка STM32 G474 публикует cartesian.State: см.
  `bno055_cyphal_reader/App/communication.cpp`. Имена twist.angular/linear
  не соответствуют очевидной семантике передаваемых accel/gyro; в рабочем
  `App/main.cpp` публикация закомментирована. Без проверки контракта адаптер
  с достоверными СИ был бы предположением.
- Для BNO055 есть [официальный API Adafruit](https://docs.circuitpython.org/projects/bno055/en/latest/api.html):
  gyro в rad/s, acceleration/linear_acceleration в m/s², calibration status.
  Драйвер выбирается только после определения модели и транспорта.
- Два одинаковых I2C датчика нельзя считать подключаемыми на одном адресе.
  Проверить address select у конкретных плат, отдельные шины или mux.
  Расположение/монтаж и калибровка независимы; время получения не означает
  аппаратной синхронизации. BHI260AP не равен BHI360.

## Open Source Leg как референс

Изучены `actuators/base.py`, `sensors/base.py`, `sensors/imu.py`,
`utilities/softrealtimeloop.py`, `logging/logger.py`, `control/fsm.py` и
`pyproject.toml` версии 3.5.0. Полезны независимые actuator/sensor interfaces,
контекст жизненного цикла, ограничения режимов и периодический исследовательский
цикл. Поддерживаются BNO055 и BHI260AP, что не подтверждает BHI360.

Из [архитектурного описания](https://opensourceleg.org/software/) берём
разделение provisioning, SDK и экспериментов. В текущем исходнике logger
singleton, а часть IMU требует аппаратных импортов: не переносим эти детали.
Наш logger и Leg принадлежат экземплярам, аппаратные зависимости опциональны.
FSM фаз ходьбы пока не нужен. SDK с NumPy/Pandas и широким набором драйверов
не включён в runtime «Ноги»; код OSL не копировался (upstream LGPL-2.1).

## Что действительно пишем сами

Только модель состояния демонстратора, агрегатор, thin adapter существующего
клиента, явные mock/null-устройства, преобразование монтажных координат,
ограничения/latched fault, метрики цикла, очередь CSV/replay и сервисную
координацию существующего updater. GPIO/load-cell/оценка контакта,
неподтверждённые IMU и активное hardware-управление ждут аппаратных данных.

# Нога · `leg`

Исследовательская Python-платформа демонстратора активного коленного модуля.
Raspberry Pi 4, один VBDrive, две независимые IMU, опциональный контакт стопы.
Конструкция не переносит вес человека. Исходное задание — [docs/requirements.md](docs/requirements.md).

Текущий домашний стенд: Raspberry Pi `192.168.1.29`, G431 RUKA3 на can0
(узел 109, CAN FD 1M/4M), USB BNO055. `Leg()` подключает оба реальных
устройства. Прошивка и её ограничения описаны в [firmware/ruka3-noga.md](firmware/ruka3-noga.md).
Контекст отключает привод и читает телеметрию; включение только явным `enable()`.
Для управления нужна сохранённая механическая калибровка `man_cal`.

Первый работающий стендовый прототип (2026-11-28): моторная телеметрия около
100 Hz, USB IMU около 87 Hz, десять циклов `set_position(±0.1)` проверены
на железе. Минимальные примеры — `examples/back_and_forth.py` и
`examples/servo_back_and_forth.py`. Пользователь подтвердил работу servo
с Kp=20, Kd=0 и демки `examples/keep_shin_vertical.py`, компенсирующей наклон
бедра по IMU. Host предел скорости стендового профиля — 12 rad/s.
Позиционка автономна в приводе; ток, servo и move используют
host watchdog. Это прототип свободного стенда.

```bash
bash deploy/install.sh
source .venv/bin/activate
python examples/mock_experiment.py --scenario sine --output runs/first
python examples/analyze.py runs/first/data.csv
```

```python
from leg import Leg

with Leg("configs/example.yaml") as leg:  # явные mock-устройства
    state = leg.update()                # привод выключен
    leg.enable()                        # только явное разрешение
    leg.set_position(0.1)               # rad, в пределах mock-опыта
    state = leg.update()
    print(state.motor.position.value)
    leg.stop()                          # остановка и отключение
```

Библиотека импортируется без CAN/Raspberry Pi. `Leg()` выбирает встроенный стендовый профиль: реальная USB BNO055 и мотор RUKA3.
USB IMU определяется по единственному CP2102 в `/dev/serial/by-id`; если датчик
отсутствует или кандидатов несколько, открытие завершается ошибкой.
Другие установки задаются через Config или явные устройства; fallback в mock нет. Доступны `leg.motor`,
`leg.imu.prosthetic_thigh`, `leg.imu.healthy_thigh`, `leg.contact`.
Несколько экземпляров не разделяют устройства. Прямой доступ к motor сохраняет
нативный API и **обходит** проверки Leg — исследовательские команды следует
отправлять через Leg. Адаптер RUKA3 поддерживает `enable`, `disable`, `stop`, `set_current` (A)
и `set_position` (rad выходного вала), с проверкой принятия команд прошивкой.
`set_servo` отправляет угол, скорость, Kp/Kd одним Cyphal-сообщением;
`move` выполняет блокирующую плавную траекторию и отключает привод в конце.
`set_velocity` и физический `set_torque` для этого профиля не реализованы.
При входе и выходе проверяется аппаратный бит PWM. `set_current`, `set_servo`
и `move` имеют host watchdog 250 ms. `set_position` — однократная запись
регистра `set_pos`: прошивка самостоятельно движется и удерживает угол,
host watchdog и host ограничение скорости в этом режиме не применяются.
Потеря самого процесса/хоста этим потоком не покрывается; встроенный watchdog
прошивки переводит привод в удержание, как описано в firmware.
`Config.usb_imu()` оставляет прежний вариант IMU + mock-мотор.

Каждое Reading содержит value, valid, host monotonic timestamp и опциональный
source_timestamp в часах устройства. `None` означает неизвестно. Все величины
в СИ, температура в K, кватернионы wxyz. Между устройствами нет предположения
идеальной синхронности. `.age(state.timestamp)` даёт возраст измерения.

`leg.loop(rate_hz=100)` измеряет фактическую частоту, длительность предыдущего
полного тела итерации, jitter и пропуски; устаревшие слоты не догоняются пачкой.
Для конечного опыта используйте контекст Leg и `contextlib.closing(leg.loop(...))`,
как в [примерах](examples/README.md). Для SIGTERM есть opt-in
`termination_signals()`. SIGKILL/зависание хоста требуют аппаратной защиты.

CSVLogger получает неизменяемые snapshots через ограниченную очередь, пишет
в отдельном потоке; переполнение и disk errors явные. Сохраняются config,
поля/времена/валидность, команды, ошибки и метрики; `state_json` позволяет
восстановить snapshot через replay. Поля векторов — JSON-массивы внутри CSV.
Создание файлов происходит до цикла; закрытие имеет timeout.

- [Обзор upstream и совместимости](docs/upstream_review.md)
- [Технический план и аппаратные вопросы](docs/implementation_plan.md)
- [Развёртывание, диагностика и VBBoot](docs/deployment.md)
- [Примеры 1–10 и их готовность](examples/README.md)
- [Результаты программной проверки](docs/verification.md)

Актуальный VBDrive может разрешать PWM при старте/восстановлении температуры;
command watchdog, снимающий PWM при потере связи, пока не подтверждён.
Потому реальный адаптер получает телеметрию и умеет отключать привод, а enable
заблокирован до проверки независимого interlock на стационарном стенде.
Стендовая прошивка отключает автоматическое включение PWM при старте;
аппаратные защиты и поведение при восстановлении температуры требуют проверки.
Полноценного алгоритма ходьбы здесь нет.

Разработка: `bash deploy/install.sh --dev`, затем
`PYTHONPATH=.upstream/types pytest -q`, `ruff check src tests tools examples`.
CI выполняет программные проверки и синтетический Cyphal, не открывая физический CAN.

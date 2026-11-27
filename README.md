# Нога · `leg`

Исследовательская Python-платформа демонстратора активного коленного модуля.
Raspberry Pi 4, один VBDrive, две независимые IMU, опциональный контакт стопы.
Конструкция не переносит вес человека. Исходное задание — [docs/requirements.md](docs/requirements.md).

**Первый программный этап:** запускаемое ядро без оборудования, mock-эксперименты,
CSV/replay, подтверждённый Cyphal telemetry adapter и сервисная обёртка VBBoot.
Прототип [развёрнут на Pi 104](docs/pi104_deployment.md); HAT настроен на 1M/4M.
Привод подключён к can0: канал поднят, can1 отключён.
Связь с VBDrive проверена: узел 109, версия 5.0.0, CAN без ошибок.
[VBDrive + VBBoot прошиты по SWD](firmware/README.md); мотор пока не сконфигурирован.
Аппаратное управление, конкретные IMU и работа на человеке ещё не приняты.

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

Библиотека импортируется без CAN/Raspberry Pi. `Leg()` требует явно указать
оборудование или конфигурацию; скрытого fallback в mock нет. Доступны `leg.motor`,
`leg.imu.prosthetic_thigh`, `leg.imu.healthy_thigh`, `leg.contact`.
Несколько экземпляров не разделяют устройства. Прямой доступ к motor сохраняет
нативный API и **обходит** проверки Leg — исследовательские команды следует
отправлять через Leg. Аппаратный адаптер пока не разрешает активные команды.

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

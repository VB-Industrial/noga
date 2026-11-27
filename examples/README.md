# Небольшие исследовательские примеры

Запускать из корня после `pip install -e .`. Каждый output — новый каталог.
Все активные примеры ниже **только mock**; это не эксперименты на человеке.

| № | Задача | Реализация / статус |
|---|---|---|
| 1 | Диагностика CAN и узла | `tools/diagnose.py`; для поиска узлов существующий `yakut monitor` |
| 2 | Телеметрия без разрешения движения | mock `--scenario telemetry`; hardware `record_readonly.py` |
| 3 | Две IMU | mock `--scenario imus`; hardware ждёт выбора датчиков |
| 4 | Ноль | `zero_preview.py`; формула upstream без аппаратных записей |
| 5 | Переходы между положениями | mock `--scenario positions`; активный hardware ждёт interlock |
| 6 | Ограниченная периодическая траектория | mock `--scenario sine` |
| 7 | Запись мотора и обеих IMU | mock `--scenario record`; hardware IMU ещё не выбраны |
| 8 | Запись ходьбы с отключённым мотором | mock `--scenario disabled-walk`; **не реальная ходьба**; hardware после проверки защит |
| 9 | Replay траектории на стенде | mock `--scenario replay --input .../data.csv`; hardware отложен |
| 10 | Офлайн-анализ | `analyze.py runs/example/data.csv` |

```bash
python examples/mock_experiment.py --scenario sine --output runs/example --duration 3
python examples/analyze.py runs/example/data.csv
python examples/mock_experiment.py --scenario replay --input runs/example/data.csv --output runs/replay
python examples/zero_preview.py --reported-angle 0.12 --current-offset 0.02
```

Snapshot показывает команду, принятую **до** `update()`. Новая команда тела
цикла попадает в следующий snapshot со своим timestamp. Replay использует
измеренное положение, проверяет пределы и возрастающие timestamps заранее;
не восстанавливает движение силового привода. Алгоритма фаз ходьбы здесь нет.

Для измерения на Pi с CSV и явно отключёнными mock-устройствами:

```bash
python tools/benchmark.py --output runs/benchmark --duration 10 --rates 50 100 200
```

Для пассивного обнаружения уже публикуемых Heartbeat/State без назначения
host node ID: `python tools/listen.py --channels can1 --duration 5`.
Требуются поднятый интерфейс, CAN extras и сгенерированные DSDL.

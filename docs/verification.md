# Программная проверка первого этапа

Дата завершения: 2026-11-27. Среда: Linux x86_64, Python 3.12.3.
Это результаты первоначальных программных проверок. Позже выполнено
[развёртывание на Pi 104](pi104_deployment.md): 45 тестов проходят на ARM64,
HAT определяется; приём настоящего привода пока не подтверждён.

## Результаты

- Полный набор: **41 passed**, включая настоящий PyCyphal 1.27.1 с генерированными
  pinned DSDL на in-process LoopbackTransport. Физический SocketCAN не открывался.
- Отдельный чистый venv с `.[dev]`, без PyCyphal/uavcan: импорт `leg`, mock запуск
  и **39 passed** для ядра, логирования, lifecycle и сервиса с test doubles.
- Ruff check и format check проходят; `bash -n deploy/install.sh` проходит.
- `python -m build`: wheel и source distribution собираются.
- `tools/prepare_upstream.py` получает точные SHA, проверяет хэши, генерирует DSDL.
- Семь mock сценариев (telemetry, imus, positions, sine, record, disabled-walk,
  replay) проходят; offline анализ и zero preview запускаются.
- VBBoot проверен только через preview и тестовый transaction: реальный штатный
  парсер application HEX, запрет full/boot образа, SHA uploader, exclusive lock,
  порядок identity → OFF → boot → fake uploader → identity → OFF → revision.
  Несовпадение исходной версии останавливает процедуру до boot.

Проверены агрегация/независимость экземпляров, unknown contact, отсутствующие
датчики, монтажные повороты, сохранение timestamps и СИ на границе DSDL,
NaN/Inf и пределы, устаревшие данные, command timeout при update, потеря связи,
latched recovery, исключения/KeyboardInterrupt, partial-open cleanup и отказ
stop при попытке disable, bounded CSV queue/close и roundtrip, source-node
filtering, несовпадение firmware и завершение I/O thread.

У зависимого pydsdl 1.25.0 видны четыре DeprecationWarning о string_like.
Тесты не скрывают предупреждения; ошибок совместимости в этом прогоне нет.

## Короткий smoke на рабочем компьютере

21 snapshot, около 0.2000 s, средняя фактическая частота 99.99 Hz,
missed_deadlines=0, faulted_samples=0. Это лишь проверка запуска, не оценка
производительности Pi или длительного эксперимента. Небольшой прогон не даёт
оснований обещать 100 Hz с настоящими датчиками и CAN. Логи оставлены в
игнорируемом `runs/final-smoke/`; повторение с новым output-каталогом:

```bash
python examples/mock_experiment.py --scenario sine --output runs/new-smoke --duration 0.2
python examples/analyze.py runs/new-smoke/data.csv
```

## Что не проверено и не выполнялось

На Pi ARM64 прошли 49 тестов. Проверен реальный CAN-FD 1M/4M:
heartbeat и регистры VBDrive узла 109, нулевые счётчики ошибок CAN.
VBDrive + VBBoot записаны по SWD, полные 128 KiB flash проверены чтением;
PWM после запуска выключен. Подробнее: [прошивка](../firmware/README.md)
и [развёртывание](pi104_deployment.md).

Не проверены силовое включение, движение, аппаратный E-stop/watchdog,
реальные IMU, механическая калибровка и обновление приложения через CAN.
Конфигурация мотора не завершена. На GitHub изменения не отправлялись.

Активные hardware-команды намеренно недоступны в текущем адаптере.
Следующие аппаратные проверки и параметры перечислены в
[implementation_plan.md](implementation_plan.md).

# ImageSearchBot 2.0

Программа мониторинга области экрана по шаблонам изображений.

## Что умеет

- Профили мониторинга (каждый со своей областью, шаблонами и действиями).
- Захват экрана через `mss`.
- Поиск шаблонов OpenCV (`TM_CCOEFF_NORMED` / `TM_SQDIFF_NORMED` / `TM_CCORR_NORMED`).
- Визуальный выбор области на экране (оверлей).
- Тест совпадения с подсветкой найденных шаблонов и score.
- Звук при совпадении (с кулдауном).
- Telegram-уведомления: Bot API (token + chat_id, можно со скриншотом) или legacy exe.
- Экспорт профиля в zip.
- Трей, автосохранение конфига, лог.

## Запуск

```powershell
cd E:\Программы\ImageSearchBot
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python run.py
```

Или `launch.bat`.

## Сборка exe

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

## Конфиг

- `config.json` — профили и настройки.
- `profiles/<имя профиля>/images/` — шаблоны профиля.
- `logs/` — папка для логов.

# Dota Pick’em All

Dota Pick’em All — университетский проект по разработке веб-ассистента для драфта в Dota 2. Пользователь указывает союзных и вражеских героев, баны и роль следующего пика. Ассистент предлагает до трёх доступных героев и объясняет, как каждый из них сочетается с союзниками, чем полезен против соперников, какие риски есть у пика и какие предметы стоит рассмотреть.

## Запуск на Windows 11

Из корня рабочей копии с Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Откройте [экран драфта](http://127.0.0.1:8000/) или [Swagger UI](http://127.0.0.1:8000/docs). Выберите позицию, союзников, противников, баны и режим анализа. Стартовый пример содержит Phantom Lancer. После разбора раскройте «Как принималось решение». `GET /health` показывает загруженный снимок и число героев. Поле `model_configured` означает наличие настроек. Фактический результат обращения показывает `POST /analysis`.

### Модель

Без переменных модели приложение использует готовые JSON-снимки и локальные правила. Для Ollama достаточно установленной модели с function calling. Проверка и подготовка локального сервера:

```powershell
ollama list
# При отсутствии модели
ollama pull qwen3:8b
Invoke-RestMethod http://127.0.0.1:11434/v1/models
```

Если локальный сервер остановлен, запустите `ollama serve` в другом терминале. Создайте `.env` по `.env.example` и задайте следующие значения. Перезапустите FastAPI после изменения конфигурации.

```ini
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_MODEL=qwen3:8b
LLM_API_KEY=
LLM_TIMEOUT=45
LLM_TOTAL_BUDGET=45
LLM_MAX_CONCURRENCY=2
LLM_MAX_AGENT_CALLS=4
```

Для внешнего провайдера задайте его HTTPS-адрес API, точный ID модели и ключ в окружении серверного процесса. Провайдер получает драфт и факты локального снимка. Ему нужны список моделей, Chat Completions, function calling и структурированный JSON. Если поддерживается только JSON object, укажите `LLM_JSON_SCHEMA=false`. Переменные процесса имеют приоритет над `.env` и `env`. Ключ STRATZ нужен только для обновления данных. [Совместимость API Ollama](https://docs.ollama.com/api/openai-compatibility)

По умолчанию рассматриваются 10 кандидатов, до 3 финалистов и один пересмотр. Настройки `LLM_MAX_CANDIDATES`, `LLM_MAX_FINALISTS` и `LLM_REVISION_ROUNDS` позволяют уменьшать эти пределы. Один запуск роли требует двух POST. Повторный запуск специалиста при пересмотре расходует оставшиеся два. `LLM_REQUESTS_PER_MINUTE` ограничивает суммарные HTTP-запросы к провайдеру от всех пользователей процесса (по умолчанию 120). Для медленной локальной модели можно увеличить общий бюджет и тайм-аут одного вызова. Измерения приведены в [журнале](PROGRESS.md).

Для воспроизведения локального прогона восьми ролей на qwen3:8b в отдельном PowerShell можно использовать увеличенный тестовый бюджет. В этом примере новый процесс слушает порт 8012, обычный сервер продолжает работать со своими настройками.

```powershell
$env:LLM_BASE_URL='http://127.0.0.1:11434/v1'
$env:LLM_MODEL='qwen3:8b'
$env:LLM_MAX_CANDIDATES='4'
$env:LLM_TIMEOUT='120'
$env:LLM_TOTAL_BUDGET='360'
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8012
```

Запрос к этому процессу из другого терминала:

```powershell
$draft='{"patch":"7.42a","allies":["lion"],"enemies":["phantom_lancer"],"bans":[],"target_role":"carry","analysis_mode":"multi_agent"}'
$r=Invoke-RestMethod http://127.0.0.1:8012/analysis -Method Post -ContentType application/json -Body $draft -TimeoutSec 390
$r | Select-Object final_top3,actual_mode,fallback_reason,duration_ms,tokens
$r.agents | Select-Object agent,status,reason
```

### Проверки

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.evaluate_drafts
$env:RUN_OLLAMA_SMOKE = '1'
.\.venv\Scripts\python.exe -m pytest -q -s tests/test_ollama.py
Remove-Item Env:RUN_OLLAMA_SMOKE
```

Обычные тесты работают без сети. Отдельный smoke-тест использует реальный локальный API, одного допустимого кандидата и увеличенный бюджет для холодной загрузки. Модель можно выбрать через `OLLAMA_SMOKE_MODEL`. В тесте проверяются вызов функции, передача результата модели и принадлежность ссылки итоговому герою.

### Временный доступ и Render

Инструкция по установке cloudflared, запуску туннеля с кодом по email и проверке контейнера приведена в [руководстве по тестовому размещению](docs/deployment.md). Конфигурация Render использует локальные снимки, публичный доступ по HTTPS и проверку `/health`. Сборка и запуск приложения сами по себе не создают туннель.

### Данные

Снимок охватывает 5003 рейтинговых матча за 5–7 декабря 2026 года UTC. OpenDota Explorer поставляет составы команд и победителей игр в режимах All Pick и All Draft с ID, кратными 250. В словарях пар значения содержат число игр и число побед рассматриваемого героя. Ролевые счётчики STRATZ для 127 героев за тот же период сохранены отдельно. Подробнее о покрытии и формулах — в [данных](docs/data.md) и [описании рекомендаций](docs/recommendations.md).

API читает готовый JSON локально. Чтобы повторить выгрузку и сборку из корня проекта:

```bash
python -c 'from scripts.build_snapshot import SQL; print(SQL, end="")' > /tmp/dota-query.sql
curl -fsSG https://api.opendota.com/api/explorer --data-urlencode sql@/tmp/dota-query.sql -o /tmp/dota-matches.json
curl -fsS https://api.opendota.com/api/heroes -o /tmp/dota-heroes.json
python scripts/build_snapshot.py /tmp/dota-matches.json /tmp/dota-heroes.json > /tmp/dota-snapshot.json
```

Версия снимка включает хеш содержимого. Повторная выгрузка может учесть позднее добавленные матчи.

## Где что читать

- [Архитектура](docs/architecture.md) — схема компонентов, диаграмма запроса, обязанности агентов и планируемый стек.
- [Рекомендации](docs/recommendations.md) — фильтрация и ранжирование героев, подбор предметов, правила объяснений и примеры JSON.
- [Данные](docs/data.md) — возможные источники, обновление статистики, справочник механик и версии снимков.
- [Этапы разработки](docs/roadmap.md) — порядок работ, критерии готовности MVP, план эксперимента и идеи после MVP.

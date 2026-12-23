# Тестовое размещение

## Локальная проверка

Запустите FastAPI на `127.0.0.1:8000` по инструкции в README. Достаточно одного процесса Uvicorn. Проверьте `Invoke-RestMethod http://127.0.0.1:8000/health` и разбор драфта в браузере. Для проверки внешнего доступа нужен только порт FastAPI. Ollama остаётся на loopback.

## Cloudflare Quick Tunnel с проверкой email

Установите официальный 64-разрядный MSI из релизов Cloudflare, затем откройте новый PowerShell. [Официальные загрузки cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/)

```powershell
$installer = Join-Path $env:TEMP 'cloudflared-windows-amd64.msi'
Invoke-WebRequest 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.msi' -OutFile $installer
Start-Process msiexec.exe -ArgumentList @('/i', ('"' + $installer + '"')) -Wait
```

Для закрытого теста необходим cloudflared версии 2026.9.2 или новее с флагом `--allowed-mail`. Следующая команда предназначена для ручного запуска после решения предоставить доступ. [Quick Tunnels и проверка email](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

```powershell
cloudflared --version
if (-not (cloudflared tunnel --help | Select-String -SimpleMatch 'allowed-mail')) {
    throw 'Обновите cloudflared до версии с поддержкой --allowed-mail.'
}
$mail = Read-Host 'Email приглашённого тестировщика'
if ([string]::IsNullOrWhiteSpace($mail)) { throw 'Нужен email' }
cloudflared tunnel --url http://127.0.0.1:8000 --allowed-mail $mail
```

Откройте выданный HTTPS-адрес с другого устройства. Приглашённый тестировщик получает одноразовый PIN. Для нескольких адресов можно повторить флаг. Завершите процесс cloudflared через Ctrl+C после теста. Запуск без email-фильтра открывает приложение каждому обладателю URL.

## Render Free

В корне находятся `Dockerfile`, `.dockerignore` и `render.yaml`. Образ включает исходный код, локальные JSON и портреты через явный список COPY. Команда внутри контейнера раскрывает переменную окружения:

```sh
exec uvicorn main:app --host 0.0.0.0 --port "$PORT"
```

Локальная проверка контейнера при свободном порте 8000:

```powershell
docker compose up --build -d
Invoke-RestMethod http://127.0.0.1:8000/health
docker compose down
```

Blueprint создаёт публичный Docker-сервис на тарифе Free из ветки `codex/draft-agents-render` и проверяет `/health`. Интерфейс и анализ по локальным снимкам доступны по HTTPS-ссылке. Для закрытого теста владелец может установить `TEST_ACCESS_PASSWORD` в панели Render. Тогда браузер запросит логин `tester` и заданный пароль. [Спецификация Blueprint](https://render.com/docs/blueprint-spec)

Blueprint задаёт адрес Groq и модель `openai/gpt-oss-120b`. Создайте [ключ Groq](https://console.groq.com/keys) в организации на плане Free, сохраните его в Render → Environment как `LLM_API_KEY` и примените изменения с перезапуском сервиса. Посетителям сайта ключ не нужен. При отсутствии ключа остаётся доступен режим локальных правил.

Для проверки отправьте драфт с выбранной ролью и хотя бы одним героем. В ответе `POST /analysis` поле `actual_mode` показывает фактически выполненный режим, а `tool_calls` — вызовы инструментов. При исчерпании квоты приложение указывает причину перехода на правила. Бесплатная квота общая для посетителей и расходуется на каждый запрос агентов. [Лимиты Groq](https://console.groq.com/docs/rate-limits)

Free web service засыпает после 15 минут без входящего трафика. Первый запрос после простоя ожидает запуска. На рабочее пространство выделяется 750 часов бесплатных инстансов в календарный месяц. Диск эфемерный, а исходящий трафик и время сборки расходуют отдельные квоты. Снимки входят в образ и переживают пересоздание контейнера. [Ограничения Render Free](https://render.com/docs/free)

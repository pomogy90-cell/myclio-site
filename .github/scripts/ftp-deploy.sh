#!/usr/bin/env bash
# Деплой дерева проекта на Timeweb (shared hosting) по FTP/FTPS.
# Безопасность:
#  - учётные данные приходят только через env (GitHub Secrets), ничего не печатается;
#  - перед деплоем проверяется серверный маркер окружения (.klio-env);
#  - зеркалирование с --delete идёт с фиксированным списком исключений
#    (живые данные, живые JSON, .htaccess, маркер окружения, служебные каталоги репозитория).
#
# Обязательные env: FTP_HOST FTP_PORT FTP_USER FTP_PASSWORD DEPLOY_PATH EXPECTED_ENV LOCAL_DIR DEPLOY_SHA RUN_URL
set -euo pipefail

EXCLUDES=(
  --exclude '(^|/)\.git.*'
  --exclude '(^|/)\.htaccess$'
  --exclude '^api/data(/|$)'
  --exclude '^api/[^/]*\.json$'
  --exclude '^\.klio-env$'
  --exclude '^\.github(/|$)'
  --exclude '^docs(/|$)'
  --exclude '^android(/|$)'
  --exclude '^README\.md$'
  --exclude '^приёмка-md5\.txt$'
)

run_lftp() { # $1 = ssl-force (true|false), остальное — команды lftp
  local ssl="$1"; shift
  lftp -u "$FTP_USER","$FTP_PASSWORD" -p "$FTP_PORT" "$FTP_HOST" <<LFTP 2>&1
set ftp:ssl-force $ssl
set ssl:verify-certificate no
set net:max-retries 2
set net:timeout 25
$*
bye
LFTP
}

MARKER_PATH="${DEPLOY_PATH%/}/.klio-env"

echo "== Проверка маркера окружения на сервере ($MARKER_PATH) =="
MARKER="$( { run_lftp true  "cat $MARKER_PATH" || run_lftp false "cat $MARKER_PATH"; } 2>/dev/null | tr -d '[:space:]' || true )"
if [ "$MARKER" != "$EXPECTED_ENV" ]; then
  echo "ОШИБКА: маркер окружения '$MARKER' != '$EXPECTED_ENV'. Деплой остановлен."
  exit 1
fi
echo "Маркер окружения совпал: $EXPECTED_ENV"

MIRROR_CMD="cd $DEPLOY_PATH; mirror --reverse --delete --verbose ${EXCLUDES[*]} \"$LOCAL_DIR\" ."

echo "== Деплой (попытка FTPS) =="
TLS_MODE=false
if run_lftp true "$MIRROR_CMD" | tail -5; then
  TLS_MODE=true
else
  echo "FTPS недоступен, повторяю по обычному FTP..."
  run_lftp false "$MIRROR_CMD" | tail -5
fi
echo "Канал: $([ "$TLS_MODE" = true ] && echo FTPS || echo FTP)"

printf 'sha=%s\ndate=%s\nenv=%s\nrun=%s\n' "$DEPLOY_SHA" "$(date -u +%FT%TZ)" "$EXPECTED_ENV" "$RUN_URL" > /tmp/deploy-info.txt
run_lftp "$TLS_MODE" "cd $DEPLOY_PATH; put -O . /tmp/deploy-info.txt" >/dev/null
echo "== Деплой завершён, deploy-info.txt записан =="

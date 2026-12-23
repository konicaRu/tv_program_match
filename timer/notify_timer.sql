-- Точный запуск напоминаний: каждые 10 минут с 10:00 до 20:50 МСК просит GitHub запустить notify.yml.
-- Собственный крон GitHub срабатывает 1-3 раза в сутки с опозданием на часы, он остаётся запасным.
--
-- Стоит в базе Supabase проекта F1 Predict: там уже включены pg_cron, pg_net и Vault.
-- Токен GitHub лежит только в Vault под именем tv_notify_github_token (доступ к одному репозиторию,
-- право Actions: Read and write). Пока секрета нет, задание ничего не отправляет.
--
-- Файл можно применять повторно: задание с тем же именем заменяется.
-- Снять: select cron.unschedule('tv-notify');
-- Ответы GitHub (204 — запуск принят, 401 — токен истёк): select status_code, content, created
--   from net._http_response order by created desc limit 10;
select cron.schedule(
  'tv-notify',
  '*/10 7-17 * * *',
  $job$
  select net.http_post(
    url := 'https://api.github.com/repos/konicaRu/tv_program_match/actions/workflows/notify.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || decrypted_secret,
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'Content-Type', 'application/json',
      'User-Agent', 'pg-net-timer'
    ),
    body := '{"ref": "main", "inputs": {"test": "false"}}'::jsonb,
    timeout_milliseconds := 15000
  )
  from vault.decrypted_secrets
  where name = 'tv_notify_github_token';
  $job$
);

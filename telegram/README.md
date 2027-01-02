# Cloudflare deployment

The production Telegram report Worker is `refactor-model-selections`.
The separate Worker `refactor` is not the report receiver; its Git builds are disabled.

## Workers Builds configuration

- Repository: `Ronnyvdb2000/refactor`, production branch `main`.
- Root directory: `telegram`.
- Build command: `node --test worker.test.mjs`.
- Deploy command: `npx wrangler deploy --keep-vars`.
- Preview builds: disabled.
- Build watch include path: `telegram/**`.

The root directory keeps Cloudflare from installing the repository's Python
requirements for this JavaScript-only Worker. `--keep-vars` preserves the existing
runtime variables configured in the dashboard. Keep `WEBHOOK_SECRET` and
`TELEGRAM_CHAT_ID` on the existing Worker; never commit their values.
The `REPORTS` binding must continue to point only to `refactor-telegram-reports`.
Do not change the Telegram webhook URL or bind the project backup bucket.

A successful local test is not a successful deployment. Check the Cloudflare
build and deployment result after a change. The existing build token reported a
missing `workers_r2_write` permission during configuration; do not broaden its
permissions without reviewing the actual deployment error and required scope.

# telegram-offerte

Controlla ogni 15 minuti (GitHub Actions) il canale Telegram pubblico configurato
in `config.json` e invia via bot Telegram una copia dei post che corrispondono ai filtri.

- `config.json`: canale, filtri (regex sul titolo del post, `max_price` opzionale) ed esclusioni.
- `state.json`: id dell'ultimo post già controllato, aggiornato dal workflow.
- Credenziali: secret del repository `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`
  (in locale: `secrets.json`, escluso da git).

Comandi: `monitor.py --dry-run` (mostra i match senza inviare), `--test` (messaggio di prova),
`--get-chat-id`.

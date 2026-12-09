#!/usr/bin/env python3
"""Monitora un canale Telegram pubblico (via t.me/s/<canale>) e invia una
notifica tramite bot Telegram per i post che corrispondono ai filtri.

Uso:
  monitor.py               controlla i post nuovi e invia le notifiche
  monitor.py --dry-run     mostra i post visibili che corrispondono ai filtri (niente invio, stato invariato)
  monitor.py --test        invia un messaggio di prova al bot
  monitor.py --get-chat-id mostra il chat_id (scrivi prima un messaggio al bot)
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "config.json"
STATE = BASE / "state.json"
SECRETS = BASE / "secrets.json"  # locale, escluso da git
UA = "Mozilla/5.0 (X11; Linux x86_64) offerte-monitor"
MAX_PAGES = 5  # pagine extra da recuperare se ci sono stati molti post tra due controlli


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def html_to_text(fragment):
    t = re.sub(r"<br\s*/?>", "\n", fragment)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t).strip()


def fetch_page(channel, before=None):
    url = f"https://t.me/s/{channel}"
    if before:
        url += f"?before={before}"
    page = http_get(url)
    posts = []
    chunks = re.split(r'(?=<div class="tgme_widget_message [^"]*"[^>]*data-post=")', page)
    for chunk in chunks:
        m = re.search(r'data-post="[^"/]+/(\d+)"', chunk)
        if not m:
            continue
        tm = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', chunk, re.S)
        if not tm:
            continue
        posts.append({"id": int(m.group(1)), "text": html_to_text(tm.group(1))})
    return posts


def fetch_new(channel, last_id):
    """Post con id > last_id, recuperando pagine precedenti se necessario."""
    posts = {p["id"]: p for p in fetch_page(channel)}
    pages = 0
    while posts and last_id is not None and min(posts) > last_id + 1 and pages < MAX_PAGES:
        older = fetch_page(channel, before=min(posts))
        if not older:
            break
        posts.update({p["id"]: p for p in older})
        pages += 1
    return [posts[i] for i in sorted(posts) if last_id is None or i > last_id]


def parse_post(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    title = next((l.lstrip("📌").strip() for l in lines if l.startswith("📌")), lines[0] if lines else "")
    pm = re.search(r"💰\s*([\d.,]+)\s*€", text)
    price = None
    if pm:
        try:
            price = float(pm.group(1).replace(".", "").replace(",", "."))
        except ValueError:
            pass
    lm = re.search(r"https?://\S+", text)
    return {"title": title, "price": price, "link": lm.group(0) if lm else None}


def match(post, cfg):
    info = parse_post(post["text"])
    title = info["title"].lower()
    if any(x.lower() in title for x in cfg.get("exclude", [])):
        return None
    for f in cfg["filters"]:
        if re.search(f["pattern"], title, re.I):
            mp = f.get("max_price")
            if mp is not None and info["price"] is not None and info["price"] > mp:
                continue
            return {**info, "filter": f.get("name", f["pattern"])}
    return None


def send(cfg, text, preview_url=None):
    url = f"https://api.telegram.org/bot{cfg['bot_token']}/sendMessage"
    params = {"chat_id": cfg["chat_id"], "text": text, "parse_mode": "HTML"}
    if preview_url:
        # anteprima del link del prodotto, come nel post originale
        params["link_preview_options"] = json.dumps({"url": preview_url})
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.load(r)
    if not res.get("ok"):
        raise RuntimeError(f"Telegram: {res}")


def format_msg(cfg, post, info):
    """Copia del post originale, con il filtro in testa e il link al post in fondo."""
    e = html.escape
    head = f"🔔 <b>{e(info['filter'])}</b>\n\n"
    tail = f"\n\n🔗 Post originale: https://t.me/{cfg['channel']}/{post['id']}"
    body = post["text"]
    room = 4096 - len(head) - len(tail) - 50  # limite di Telegram per messaggio
    if len(body) > room:
        body = body[:room] + "…"
    return head + e(body) + tail


def notify(cfg, post, info):
    send(cfg, format_msg(cfg, post, info), preview_url=info["link"])


def load_json(path, default=None):
    if path.exists():
        return json.loads(path.read_text())
    return default


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--get-chat-id", action="store_true")
    args = ap.parse_args()

    cfg = load_json(CONFIG)
    if cfg is None:
        sys.exit(f"Manca {CONFIG}.")
    # credenziali: da secrets.json (uso locale) o da variabili d'ambiente (GitHub Actions)
    cfg.update(load_json(SECRETS, {}))
    cfg["bot_token"] = os.environ.get("TELEGRAM_BOT_TOKEN") or cfg.get("bot_token")
    cfg["chat_id"] = os.environ.get("TELEGRAM_CHAT_ID") or cfg.get("chat_id")
    if not cfg["bot_token"] or not cfg["chat_id"]:
        sys.exit("Mancano bot_token/chat_id: impostali in secrets.json o nelle variabili "
                 "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID.")

    if args.get_chat_id:
        res = json.loads(http_get(f"https://api.telegram.org/bot{cfg['bot_token']}/getUpdates"))
        chats = {u["message"]["chat"]["id"]: u["message"]["chat"].get("first_name", "")
                 for u in res.get("result", []) if "message" in u}
        if not chats:
            print("Nessun messaggio trovato: scrivi qualcosa al bot su Telegram e riprova.")
        for cid, name in chats.items():
            print(f"chat_id: {cid}  ({name})")
        return

    if args.test:
        send(cfg, "✅ Monitor offerte: il bot funziona.")
        print("Messaggio di prova inviato.")
        return

    if args.dry_run:
        for p in fetch_page(cfg["channel"]):
            info = match(p, cfg)
            if info:
                print(format_msg(cfg, p, info), end="\n\n")
        return

    state = load_json(STATE, {})
    last_id = state.get("last_id")
    posts = fetch_new(cfg["channel"], last_id)
    if not posts and not fetch_page(cfg["channel"]):
        sys.exit("Errore: la pagina del canale non contiene post (bloccata o cambiata?).")
    print(f"Ultimo post visto: {last_id}, post nuovi: {len(posts)}")
    if last_id is None:
        # primo avvio: segna come visti i post attuali senza notificare
        if posts:
            STATE.write_text(json.dumps({"last_id": max(p["id"] for p in posts)}))
        print(f"Primo avvio: {len(posts)} post segnati come già visti.")
        return

    for p in posts:
        info = match(p, cfg)
        if info:
            notify(cfg, p, info)
            print(f"Notificato post {p['id']}: {info['title']}")
        STATE.write_text(json.dumps({"last_id": p["id"]}))


if __name__ == "__main__":
    main()

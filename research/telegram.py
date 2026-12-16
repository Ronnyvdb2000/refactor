"""Plain-text Telegram research reports using the existing repository secrets."""
import json
import hashlib
import os
from urllib.request import Request, urlopen


def _delivery_receipt(status, message_ids, total, destination):
    """Only delivery metadata; no token, message text or raw chat identifier."""
    receipt = dict(status=status, confirmed_chunks=len(message_ids), total_chunks=total,
                   message_ids=list(message_ids), destination=destination)
    print('Research Telegram delivery: '+json.dumps(receipt), flush=True)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        try:
            with open(summary, 'a', encoding='utf-8') as output:
                output.write(f"\nTelegram research: **{status}** — {len(message_ids)}/{total} "
                             f"delen bevestigd; bestemming `{destination}`; "
                             f"bericht-ID's: {', '.join(map(str, message_ids)) or 'geen'}.\n")
        except OSError:
            # Delivery already happened; a summary failure must not trigger resending.
            print('::warning::Telegram-afleverstatus kon niet aan de jobsummary worden toegevoegd', flush=True)
    return receipt


def send_text(text):
    token = os.environ.get("TELEGRAM_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("TELEGRAM_TOKEN of TELEGRAM_CHAT_ID ontbreekt")
    if not isinstance(text, str) or not text:
        raise ValueError("Leeg Telegram-rapport")
    # Fingerprint permits comparisons between jobs without exposing the chat ID.
    destination = hashlib.sha256(chat.encode()).hexdigest()[:12]
    chunks = [text[start:start+1800] for start in range(0, len(text), 1800)]
    confirmed = []
    for chunk in chunks:
        body = json.dumps({"chat_id": chat, "text": chunk}).encode()
        request = Request("https://api.telegram.org/bot" + token + "/sendMessage",
                          data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=20) as response:
                result = json.load(response)
            message = result.get("result", {})
            message_id = message.get("message_id")
            target = message.get("chat", {})
            if (result.get("ok") is not True or type(message_id) is not int
                    or message_id <= 0):
                raise ValueError("Telegram API returned no confirmed message")
            if chat.lstrip('-').isdigit():
                matches = str(target.get("id")) == chat
            else:
                matches = str(target.get("username", "")).casefold() == chat.lstrip('@').casefold()
            if not matches:
                raise ValueError("Telegram destination not confirmed")
            confirmed.append(message_id)
        except Exception:
            # No automatic retry: a timeout can follow successful delivery.
            _delivery_receipt('uncertain', confirmed, len(chunks), destination)
            raise RuntimeError("Telegram-rapportage mislukt; mogelijk gedeeltelijk verzonden; "
                               "controleer afleverstatus voordat je opnieuw verstuurt") from None
    return _delivery_receipt('confirmed', confirmed, len(chunks), destination)


def format_result(result):
    manifest, simulation = result["manifest"], result["simulation"]
    currency = manifest["currency"]
    lines = ["Onderzoek — allocatiesimulatie (geen orders)",
             f"Run: {result['run_id']}",
             f"Valuta: {currency} | fictief kapitaal: {manifest['policy']['capital']:,.2f}",
             f"Blootstelling: {simulation['gross_exposure']:,.2f}",
             f"Resterende cash: {simulation['remaining_cash']:,.2f}",
             f"Geschat totaal stopverlies incl. kosten: {simulation['estimated_stop_loss']:,.2f}",
             "Stops bieden geen garantie bij koersgaten."]
    provenance = manifest.get("data_provenance")
    if result.get('archive'):
        archive = result['archive']
        lines.append(f"Mandje opgeslagen: {archive['basket_id']} | eerste vastlegging: {archive['recorded_at']}")
        if not archive['new']:
            lines.append('Herhaald mandje; oorspronkelijke vastlegging blijft gelden.')
    if isinstance(provenance, dict):
        lines.append(f"Bron: {provenance.get('source', 'onbekend')} | markt: {provenance.get('market', 'onbekend')} | koersdatum: {provenance.get('signal_date', 'onbekend')}")
    if not simulation["positions"]:
        lines.append("Geen signalen in het invoermandje.")
    for p in simulation["positions"]:
        lines.append(f"{p['ticker']}: {p['shares']} stuks | instap {p['entry']:.4g} | "
                     f"stop {p['stop']:.4g} | kosten instap {p['entry_commission']:.2f} | "
                     f"geschat stopverlies {p['estimated_stop_loss']:.2f} | {p['reason']}")
    return "\n".join(lines)


if __name__ == "__main__":
    status = os.environ.get("RESEARCH_TEST_STATUS", "onbekend")
    url = os.environ.get("RESEARCH_RUN_URL", "")
    send_text(f"Research principles checks: {status}\nAlleen offline tests; geen aandelenselectie of simulatie uitgevoerd.\n{url}")

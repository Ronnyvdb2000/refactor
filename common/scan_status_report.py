"""Opt-in Telegram scan status, separate from individual signal messages."""
import os


def detailed_telegram_enabled():
    return os.getenv("TELEGRAM_REPORT_ONLY") != "1"


def send_scan_status(title, errors, send):
    if os.getenv("TELEGRAM_REPORT_ONLY") != "1":
        return
    if not os.getenv("TELEGRAM_TOKEN") or not os.getenv("TELEGRAM_CHAT_ID"):
        print("Telegram-eindrapport uitgeschakeld: configuratie ontbreekt")
        return
    status = "ONVOLLEDIG" if errors else "AFGEROND"
    lines = [f"{title}: {status}", f"Fouten: {len(errors)}"]
    # One bounded status message; full diagnostics remain in email and logs.
    lines.extend(str(error).replace("\n", " ")[:180] for error in errors[:10])
    if len(errors) > 10:
        lines.append("Overige fouten: zie e-mail en workflowlog.")
    if not send("\n".join(lines), parse_mode=None):
        errors.append("Telegram-eindrapport niet verstuurd")

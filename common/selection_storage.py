"""Required selection storage for source bots, imported lazily for offline use."""


class SelectionStorageError(RuntimeError):
    """The source run cannot claim success without confirmed persistence."""


def log_selectie(*args, **kwargs):
    # Offline imports and backtests do not need a database driver. Once a live
    # selection is written, both import and persistence are mandatory.
    try:
        from common.db_logger import log_selectie as persist
    except Exception as exc:
        raise SelectionStorageError("DB-logger niet beschikbaar; selectie niet opgeslagen") from exc
    # Preserve the logger's exception and the R2 durability failure unchanged.
    confirmed = persist(*args, **kwargs)
    if confirmed is not True:
        ticker = kwargs.get("ticker", args[0] if args else "onbekend")
        raise SelectionStorageError(f"Opslag niet bevestigd voor {ticker}")
    return True

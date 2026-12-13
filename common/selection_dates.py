"""Calendar-only feature-date policy shared by manifests and model inputs."""
from datetime import timedelta


def technical_date(day):
    """Use the same weekday; Saturday/Sunday use Friday, without holiday fallback."""
    return day - timedelta(days=max(0, day.weekday() - 4))

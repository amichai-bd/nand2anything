"""Presentation only: exact numeric seconds remain the sorting/storage value."""
from decimal import Decimal, ROUND_HALF_UP


def duration(value):
    """Round to nearest whole second, ties upward; never wrap hours."""
    if value is None:
        return 'N/A'
    seconds = int(Decimal(str(value)).to_integral_value(rounding=ROUND_HALF_UP))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}'


def duration_detail(value):
    return 'N/A' if value is None else f'{duration(value)} ({value} s exact)'

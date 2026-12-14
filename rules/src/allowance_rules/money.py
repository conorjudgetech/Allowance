DAYS_A_YEAR = 365


def euro(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    whole, rest = divmod(abs(cents), 100)
    return f"{sign}€{whole:,}" if rest == 0 else f"{sign}€{whole:,}.{rest:02d}"


def per_day(monthly_cents: int) -> int:
    return (monthly_cents * 12 * 2 + DAYS_A_YEAR) // (DAYS_A_YEAR * 2)

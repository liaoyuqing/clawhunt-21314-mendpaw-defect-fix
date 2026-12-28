from decimal import Decimal, InvalidOperation


def parse_unit_price(raw):
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("unit_price must be a decimal number")
    if not value.is_finite():
        raise ValueError("unit_price must be finite")
    if value < Decimal("0.001") or value > Decimal("1000.000"):
        raise ValueError("unit_price must be between 0.001 and 1000.000")
    if value.as_tuple().exponent < -3:
        raise ValueError("unit_price supports at most three decimal places")
    return value


def compute_amount(unit_price, quantity):
    # Legacy defect: binary floating point multiplication, then banker's rounding.
    return round(float(unit_price) * int(quantity), 2)


def cents(amount):
    return int(round(float(amount) * 100))


def format_price(value):
    return f"{float(value):.3f}"

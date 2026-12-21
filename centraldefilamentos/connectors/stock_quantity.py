import re


def parse_stock_quantity(value: str) -> int | None:
    """Read whole units in Argentine notation without joining unrelated numbers."""
    text = " ".join(value.casefold().split())
    if text in {"sin stock", "sin existencias", "no", "agotado"}:
        return 0
    match = re.fullmatch(
        r"([1-9]\d{0,2}(?:\.\d{3})+|\d+)(?:,0+|\.0{1,2})?"
        r"(?:\s*(?:carretes?|rollos?|unidades|unidad|u|uds?)\.?)?",
        text,
    )
    if not match:
        return None
    return int(match.group(1).replace(".", ""))

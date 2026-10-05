def money(cents) -> str:
    if cents is None:
        return "-"
    sign = "-" if cents < 0 else ""
    c = abs(int(cents))
    return f"{sign}${c // 100:,}.{c % 100:02d}"


def dollars(cents) -> float:
    """Display/chart use only. Money is stored and computed as integer cents."""
    return (cents or 0) / 100


CLASS_LABEL = {"cash": "Cash", "investment": "Investments", "retirement": "Retirement", "hsa": "HSA", "credit": "Credit card debt"}


def mm(cents) -> str:
    """money() with the dollar sign escaped, for markdown contexts (captions, progress text, labels): an unescaped
    pair of $ renders as LaTeX in Streamlit."""
    return money(cents).replace("$", "\\$")

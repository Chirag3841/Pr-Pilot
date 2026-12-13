def safe_ratio(numerator: float, denominator: float) -> float:
    """Return the ratio; 0.0 when the denominator is zero."""
    if denominator == 0:
        return 0.0
    return numerator / denominator

def apply_promo_discount(subtotal: float, discount_pct: float, max_discount: float) -> float:
    """Apply percentage discount capped at max_discount; final price must not go below 0.0."""
    if subtotal < 0 or discount_pct < 0 or max_discount < 0:
        raise ValueError("Inputs must be non-negative")
    discount = subtotal * (discount_pct / 100.0)
    if discount > max_discount:
        discount = max_discount
    return max(0.0, round(subtotal - discount, 2))
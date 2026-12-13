def is_token_valid(expires_at: float, now: float) -> bool:
    """A token is expired at and after expires_at."""
    return now < expires_at

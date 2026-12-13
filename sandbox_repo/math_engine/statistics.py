def moving_average(values: list[float], window: int) -> list[float]:
    """Average of every full window."""
    if window <= 0:
        raise ValueError("Window size must be positive.")
    return [sum(values[i:i + window]) / window for i in range(len(values) - window + 1)]


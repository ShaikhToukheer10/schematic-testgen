"""Worst-case tolerance propagation for the blocks we know how to solve."""

from __future__ import annotations


def percent_span(nominal: float, tolerance_percent: float) -> tuple[float, float]:
    factor = tolerance_percent / 100.0
    return nominal * (1.0 - factor), nominal * (1.0 + factor)


def fb_divider_limits(
    vref: float,
    vref_tolerance_percent: float,
    r_top: float,
    r_bottom: float,
    resistor_tolerance_percent: float,
) -> tuple[float, float, float]:
    """Return min, typ, max for ``Vout = Vref * (Rtop + Rbot) / Rbot``.

    The low corner is low Vref, low Rtop, and high Rbot. The high corner is
    the opposite. That is the worst-case stack, not an RSS estimate.
    """

    top_min, top_max = percent_span(r_top, resistor_tolerance_percent)
    bot_min, bot_max = percent_span(r_bottom, resistor_tolerance_percent)
    vref_min, vref_max = percent_span(vref, vref_tolerance_percent)
    typical = vref * (r_top + r_bottom) / r_bottom
    low = vref_min * (top_min + bot_max) / bot_max
    high = vref_max * (top_max + bot_min) / bot_min
    return low, typical, high


def fb_divider_limits_abs(
    vref: float,
    vref_min: float,
    vref_max: float,
    r_top: float,
    r_bottom: float,
    resistor_tolerance_percent: float,
) -> tuple[float, float, float]:
    """Same divider stack as ``fb_divider_limits``, with an absolute Vref band."""

    top_min, top_max = percent_span(r_top, resistor_tolerance_percent)
    bot_min, bot_max = percent_span(r_bottom, resistor_tolerance_percent)
    typical = vref * (r_top + r_bottom) / r_bottom
    low = vref_min * (top_min + bot_max) / bot_max
    high = vref_max * (top_max + bot_min) / bot_min
    return low, typical, high


def series_resistance_limits(
    ohms: list[float],
    tolerance_percent: float,
) -> tuple[float, float, float]:
    typical = sum(ohms)
    low = sum(percent_span(value, tolerance_percent)[0] for value in ohms)
    high = sum(percent_span(value, tolerance_percent)[1] for value in ohms)
    return low, typical, high

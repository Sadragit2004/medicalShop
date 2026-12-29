"""Automatic logistics selection based on order weight and destination.

All weight math is done in grams per product unit, while logistics weight
ranges are stored in kilograms. Nothing in this module is meant to expose
weights to the customer; it only decides which carriers are usable.
"""
from decimal import Decimal, InvalidOperation


GRAMS_PER_KG = Decimal("1000")

# Status values returned by geography/weight checks.
MATCH = "match"
NEEDS_ADDRESS = "needs_address"
MISMATCH = "mismatch"


def calculate_total_weight_kg(lines):
    """Return total weight in kg from ``(unit_weight_grams, quantity)`` pairs."""
    total_grams = Decimal("0")

    for unit_weight_grams, quantity in lines or ():
        try:
            grams = Decimal(str(unit_weight_grams or 0))
        except (InvalidOperation, TypeError, ValueError):
            grams = Decimal("0")

        if grams < 0:
            grams = Decimal("0")

        try:
            qty = int(quantity or 0)
        except (TypeError, ValueError):
            qty = 0

        if qty > 0:
            total_grams += grams * Decimal(qty)

    return total_grams / GRAMS_PER_KG


def location_status(provider, state_id, city_id):
    """Check whether ``provider`` serves the given destination.

    - No state/city on the provider: serves every destination.
    - State only: matches every city inside that state.
    - City set: matches only that city (its state is kept in sync on save).
    """
    if not provider.state_id and not provider.city_id:
        return MATCH

    if city_id is None:
        return NEEDS_ADDRESS

    if (
        provider.state_id is not None
        and state_id is not None
        and int(provider.state_id) != int(state_id)
    ):
        return MISMATCH

    if provider.city_id:
        return (
            MATCH
            if int(provider.city_id) == int(city_id)
            else MISMATCH
        )

    if state_id is None:
        return NEEDS_ADDRESS

    return (
        MATCH
        if int(provider.state_id) == int(state_id)
        else MISMATCH
    )


def weight_status(provider, weight_kg):
    """Check the inclusive weight range; an empty bound means unlimited."""
    if weight_kg is None:
        return MATCH

    weight = Decimal(str(weight_kg))

    if (
        provider.min_weight_kg is not None
        and weight < provider.min_weight_kg
    ):
        return MISMATCH

    if (
        provider.max_weight_kg is not None
        and weight > provider.max_weight_kg
    ):
        return MISMATCH

    return MATCH


def is_logistics_allowed(provider, state_id, city_id, weight_kg):
    """A carrier is usable only when both geography and weight match."""
    return (
        location_status(provider, state_id, city_id) == MATCH
        and weight_status(provider, weight_kg) == MATCH
    )


def _suggestion_sort_key(provider):
    """Lower tuple wins: city-specific -> state-specific -> general,
    then the narrowest fully-defined weight range, then the oldest id.
    """
    if provider.city_id:
        location_rank = 0
    elif provider.state_id:
        location_rank = 1
    else:
        location_rank = 2

    if (
        provider.min_weight_kg is not None
        and provider.max_weight_kg is not None
    ):
        range_rank = 0
        range_size = provider.max_weight_kg - provider.min_weight_kg
    else:
        range_rank = 1
        range_size = Decimal("0")

    return (location_rank, range_rank, range_size, provider.id)


def choose_default_logistics(providers, eligible_ids):
    """Pick the system-suggested carrier from the eligible ones."""
    eligible_keys = {str(item) for item in eligible_ids}
    candidates = [
        provider
        for provider in providers
        if str(provider.id) in eligible_keys
    ]

    if not candidates:
        return None

    return min(candidates, key=_suggestion_sort_key)

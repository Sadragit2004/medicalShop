from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from .logistics import (
    MATCH,
    MISMATCH,
    NEEDS_ADDRESS,
    calculate_total_weight_kg,
    choose_default_logistics,
    is_logistics_allowed,
    location_status,
    weight_status,
)


def provider(**overrides):
    data = {
        "id": 1,
        "state_id": None,
        "city_id": None,
        "min_weight_kg": None,
        "max_weight_kg": None,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


class LogisticsWeightTests(SimpleTestCase):
    def test_total_weight_is_sum_of_unit_grams_times_quantity(self):
        # 10 syringes x 10 g = 100 g, 100 syringes x 10 g = 1 kg
        self.assertEqual(
            calculate_total_weight_kg([(Decimal("10"), 10)]),
            Decimal("0.1"),
        )
        self.assertEqual(
            calculate_total_weight_kg([(Decimal("10"), 100)]),
            Decimal("1"),
        )
        self.assertEqual(
            calculate_total_weight_kg([(Decimal("10"), 30), (Decimal("500"), 1)]),
            Decimal("0.8"),
        )

    def test_weight_range_is_inclusive_and_optional(self):
        ranged = provider(
            min_weight_kg=Decimal("4"),
            max_weight_kg=Decimal("15"),
        )
        self.assertEqual(weight_status(ranged, Decimal("4")), MATCH)
        self.assertEqual(weight_status(ranged, Decimal("15")), MATCH)
        self.assertEqual(weight_status(ranged, Decimal("10")), MATCH)
        self.assertEqual(weight_status(ranged, Decimal("3.99")), MISMATCH)
        self.assertEqual(weight_status(ranged, Decimal("15.01")), MISMATCH)

        self.assertEqual(weight_status(provider(), Decimal("999")), MATCH)
        self.assertEqual(
            weight_status(provider(min_weight_kg=Decimal("4")), Decimal("4")),
            MATCH,
        )
        self.assertEqual(
            weight_status(provider(max_weight_kg=Decimal("15")), Decimal("16")),
            MISMATCH,
        )


class LogisticsLocationTests(SimpleTestCase):
    def test_city_specific_provider_only_matches_that_city(self):
        city_provider = provider(state_id=1, city_id=10)
        self.assertEqual(location_status(city_provider, 1, 10), MATCH)
        self.assertEqual(location_status(city_provider, 1, 11), MISMATCH)
        self.assertEqual(location_status(city_provider, 2, 10), MISMATCH)
        self.assertEqual(location_status(city_provider, None, None), NEEDS_ADDRESS)

    def test_state_specific_provider_matches_every_city_of_state(self):
        state_provider = provider(state_id=1)
        self.assertEqual(location_status(state_provider, 1, 10), MATCH)
        self.assertEqual(location_status(state_provider, 1, 11), MATCH)
        self.assertEqual(location_status(state_provider, 2, 12), MISMATCH)
        self.assertEqual(location_status(state_provider, None, None), NEEDS_ADDRESS)

    def test_general_provider_matches_every_destination(self):
        general = provider()
        self.assertEqual(location_status(general, 1, 10), MATCH)
        self.assertEqual(location_status(general, None, None), MATCH)


class LogisticsSuggestionTests(SimpleTestCase):
    def test_city_specific_provider_wins_over_general(self):
        general = provider(id=1)
        state_only = provider(id=2, state_id=1)
        city_only = provider(id=3, state_id=1, city_id=10)

        eligible = [
            str(item.id)
            for item in (general, state_only, city_only)
            if is_logistics_allowed(item, 1, 10, Decimal("10"))
        ]

        self.assertEqual(
            choose_default_logistics(
                [general, state_only, city_only],
                eligible,
            ).id,
            3,
        )

    def test_ineligible_provider_is_never_suggested(self):
        city_only = provider(
            id=1,
            state_id=1,
            city_id=10,
            min_weight_kg=Decimal("4"),
            max_weight_kg=Decimal("15"),
        )
        general = provider(id=2)

        # 1 kg order is below the city provider's minimum weight.
        self.assertFalse(
            is_logistics_allowed(city_only, 1, 10, Decimal("1"))
        )
        suggested = choose_default_logistics(
            [city_only, general],
            [str(general.id)],
        )
        self.assertEqual(suggested.id, 2)

    def test_no_eligible_provider_returns_none(self):
        self.assertIsNone(choose_default_logistics([provider(id=1)], []))

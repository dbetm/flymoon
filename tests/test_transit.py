import json
import unittest
from datetime import datetime, timedelta, timezone
from math import atan2, cos, degrees, radians, sin
from typing import Iterator, Tuple

import numpy as np
from skyfield.toposlib import GeographicPosition
from skyfield.vectorlib import VectorSum

from src.astro import CelestialObject
from src.constants import WINDOW_SECS, PossibilityLevel
from src.position import (
    direction_to_altaz,
    get_directions_from_observer,
    get_my_pos,
    predict_position,
)
from src.transit import EARTH, check_transits
from tests import reference

# (observer position, target, datetime)
SCENARIOS = [
    ((19.4326, -99.1332, 2240), "sun", datetime(2026, 6, 21, 21, tzinfo=timezone.utc)),
    ((19.4326, -99.1332, 2240), "moon", datetime(2026, 6, 22, 1, tzinfo=timezone.utc)),
    ((-33.87, 151.21, 20), "sun", datetime(2026, 6, 21, 2, tzinfo=timezone.utc)),
]
SPEED_KMH = 850
LAG_SECS = 30


def get_bearing(lat_1: float, lon_1: float, lat_2: float, lon_2: float) -> float:
    lat_1, lon_1, lat_2, lon_2 = map(radians, (lat_1, lon_1, lat_2, lon_2))
    y = sin(lon_2 - lon_1) * cos(lat_2)
    x = cos(lat_1) * sin(lat_2) - sin(lat_1) * cos(lat_2) * cos(lon_2 - lon_1)

    return degrees(atan2(y, x)) % 360


def get_point_seen_at(
    altitude: float, azimuth: float, elevation: float, observer: GeographicPosition
) -> Tuple[float, float]:
    """Coordinates of the point at the given elevation that is seen at that alt-az."""
    obs_lat, obs_lon = observer.latitude.degrees, observer.longitude.degrees
    bearing = azimuth

    for _ in range(5):
        near, far = 0.0, 500.0  # km
        for _ in range(50):
            distance = (near + far) / 2
            lat, lon = predict_position(obs_lat, obs_lon, 60, bearing, distance)
            alt, az = direction_to_altaz(
                get_directions_from_observer(lat, lon, elevation, observer)
            )
            near, far = (distance, far) if alt > altitude else (near, distance)
        bearing += (azimuth - az + 180) % 360 - 180

    return float(lat), float(lon)


def make_crossing_flight(
    secs: float,
    heading: float,
    observer_position: VectorSum,
    target: CelestialObject,
    ref_datetime: datetime,
    elevation: float = 11_000,
) -> dict:
    """Flight that passes over the center of the target `secs` after `ref_datetime`, whose
    position was recorded `LAG_SECS` before `ref_datetime`."""
    direction = target.get_directions(ref_datetime, [secs])[0]
    altitude, azimuth = map(float, direction_to_altaz(direction))
    lat, lon = get_point_seen_at(altitude, azimuth, elevation, observer_position.target)
    start_lat, start_lon = map(
        float,
        predict_position(lat, lon, SPEED_KMH, heading + 180, (secs + LAG_SECS) / 60),
    )

    return make_flight(
        start_lat,
        start_lon,
        get_bearing(start_lat, start_lon, lat, lon),
        ref_datetime,
        elevation,
    )


def make_flight(
    lat: float,
    lon: float,
    direction: float,
    ref_datetime: datetime,
    elevation: float = 11_000,
) -> dict:
    return {
        "name": "TEST1",
        "origin": "A",
        "destination": "B",
        "latitude": float(lat),
        "longitude": float(lon),
        "direction": float(direction),
        "speed": SPEED_KMH,
        "elevation": elevation,
        "elevation_change": "-",
        "last_update": (ref_datetime - timedelta(seconds=LAG_SECS)).isoformat(),
    }


class CheckTransitsTest(unittest.TestCase):
    def iter_scenarios(
        self,
    ) -> Iterator[Tuple[VectorSum, CelestialObject, datetime]]:
        for position, name, ref_datetime in SCENARIOS:
            observer_position = get_my_pos(*position, EARTH)
            target = CelestialObject(name, observer_position)
            target.update_position(ref_datetime)
            self.assertGreater(target.altitude.degrees, 15)

            yield observer_position, target, ref_datetime

    def test_directions_match_skyfield(self):
        rng = np.random.default_rng(1)

        for observer_position, _, ref_datetime in self.iter_scenarios():
            observer = observer_position.target
            lats = observer.latitude.degrees + rng.uniform(-1.9, 1.9, 20)
            lons = observer.longitude.degrees + rng.uniform(-1.9, 1.9, 20)
            elevations = rng.uniform(3_000, 12_500, 20)
            alts, azs = direction_to_altaz(
                get_directions_from_observer(lats, lons, elevations, observer)
            )

            for lat, lon, elevation, alt, az in zip(lats, lons, elevations, alts, azs):
                expected = reference.get_plane_altaz(
                    lat, lon, elevation, observer_position, ref_datetime
                )
                self.assertAlmostEqual(alt, expected[0], places=5)
                self.assertAlmostEqual(az, expected[1], places=5)

    def test_matches_reference_algorithm(self):
        rng = np.random.default_rng(2)

        for observer_position, target, ref_datetime in self.iter_scenarios():
            observer = observer_position.target
            flights = [
                make_crossing_flight(
                    secs, heading, observer_position, target, ref_datetime
                )
                for secs, heading in ((40, 10), (400, 200))
            ] + [
                make_flight(
                    observer.latitude.degrees + rng.uniform(-1.5, 1.5),
                    observer.longitude.degrees + rng.uniform(-1.5, 1.5),
                    rng.uniform(0, 360),
                    ref_datetime,
                )
                for _ in range(3)
            ]
            results = check_transits(flights, ref_datetime, observer_position, target)
            self.assertEqual(len(results), len(flights))

            for flight, result in zip(flights, results):
                args = (flight, target.name, observer_position, ref_datetime)
                secs = result["eta"] * 60

                # `eta` is rounded to 0.01 min, a plane can move ~0.4° in that time
                self.assertAlmostEqual(
                    reference.get_separation(*args, secs),
                    result["angular_separation"],
                    delta=0.45,
                )

                # The reference must not find anything closer, in all the window time
                # nor second by second around the result
                times = np.concatenate(
                    [
                        np.arange(0, WINDOW_SECS + 1, 15),
                        np.clip(secs + np.arange(-15, 16), 0, WINDOW_SECS),
                    ]
                )
                separation, _ = reference.find_min_separation(*args, times)
                self.assertLessEqual(result["angular_separation"], separation + 0.01)

    def test_central_transit_is_found_with_its_eta(self):
        for observer_position, target, ref_datetime in self.iter_scenarios():
            for secs in (3.3, 123.4, 851.7):
                flight = make_crossing_flight(
                    secs, 75, observer_position, target, ref_datetime
                )
                result = check_transits(
                    [flight], ref_datetime, observer_position, target
                )[0]

                self.assertLessEqual(result["angular_separation"], 0.02)
                self.assertAlmostEqual(result["eta"], secs / 60, delta=0.011)
                self.assertEqual(
                    result["possibility_level"], PossibilityLevel.HIGH.value
                )
                self.assertEqual(result["is_possible_transit"], 1)

    def test_past_transit_is_not_reported(self):
        for observer_position, target, ref_datetime in self.iter_scenarios():
            flight = make_crossing_flight(
                -20, 75, observer_position, target, ref_datetime
            )
            result = check_transits([flight], ref_datetime, observer_position, target)[
                0
            ]

            self.assertEqual(result["is_possible_transit"], 0)
            self.assertIsNone(result["transit_datetime"])

    def test_no_flights(self):
        for observer_position, target, ref_datetime in self.iter_scenarios():
            self.assertEqual(
                check_transits([], ref_datetime, observer_position, target), []
            )

    def test_result_is_json_serializable(self):
        for observer_position, target, ref_datetime in self.iter_scenarios():
            flight = make_crossing_flight(
                60, 75, observer_position, target, ref_datetime
            )
            results = check_transits([flight], ref_datetime, observer_position, target)

            self.assertEqual(json.loads(json.dumps(results)), results)


if __name__ == "__main__":
    unittest.main()

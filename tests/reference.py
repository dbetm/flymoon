"""Step by step transit search used up to Flymoon 2.0, kept only as the reference to
validate `src.transit.check_transits`. It is slow: evaluates the whole Skyfield chain for
each second of the window time.
"""

from datetime import datetime, timedelta
from math import acos, asin, atan2, cos, degrees, radians, sin
from typing import Iterable, Tuple

from skyfield.api import wgs84
from skyfield.vectorlib import VectorSum

from src.constants import ASTRO_EPHEMERIS, EARTH_RADIOUS, EARTH_TIMESCALE

EARTH = ASTRO_EPHEMERIS["earth"]


def predict_position(
    lat: float, lon: float, speed: float, direction: float, minutes: float
) -> Tuple[float, float]:
    ratio_d_r = speed / 60 * minutes / EARTH_RADIOUS
    bearing, lat_rads = radians(direction), radians(lat)

    new_lat = asin(
        sin(lat_rads) * cos(ratio_d_r) + cos(lat_rads) * sin(ratio_d_r) * cos(bearing)
    )
    new_lon = radians(lon) + atan2(
        sin(bearing) * sin(ratio_d_r) * cos(lat_rads),
        cos(ratio_d_r) - sin(lat_rads) * sin(new_lat),
    )

    return degrees(new_lat), degrees(new_lon)


def get_plane_altaz(
    lat: float,
    lon: float,
    elevation: float,
    observer_position: VectorSum,
    time: datetime,
) -> Tuple[float, float]:
    plane = EARTH + wgs84.latlon(lat, lon, elevation_m=elevation)
    alt, az, _ = (
        (plane - observer_position).at(EARTH_TIMESCALE.from_datetime(time)).altaz()
    )

    return alt.degrees, az.degrees


def get_target_altaz(
    name: str, observer_position: VectorSum, time: datetime
) -> Tuple[float, float]:
    time_ = EARTH_TIMESCALE.from_datetime(time)
    astrometric = observer_position.at(time_).observe(ASTRO_EPHEMERIS[name])
    alt, az, _ = astrometric.apparent().altaz()

    return alt.degrees, az.degrees


def calculate_angular_separation(
    alt_1: float, az_1: float, alt_2: float, az_2: float
) -> float:
    alt_1, az_1, alt_2, az_2 = map(radians, (alt_1, az_1, alt_2, az_2))
    cos_theta = sin(alt_1) * sin(alt_2) + cos(alt_1) * cos(alt_2) * cos(az_1 - az_2)

    return degrees(acos(min(1.0, max(-1.0, cos_theta))))


def get_separation(
    flight: dict,
    name: str,
    observer_position: VectorSum,
    ref_datetime: datetime,
    secs: float,
) -> float:
    """Angular separation `secs` seconds after `ref_datetime`."""
    lag_secs = (
        ref_datetime - datetime.fromisoformat(flight["last_update"])
    ).total_seconds()
    lat, lon = predict_position(
        flight["latitude"],
        flight["longitude"],
        flight["speed"],
        flight["direction"],
        (secs + lag_secs) / 60,
    )
    time = ref_datetime + timedelta(seconds=secs)

    return calculate_angular_separation(
        *get_target_altaz(name, observer_position, time),
        *get_plane_altaz(lat, lon, flight["elevation"], observer_position, time),
    )


def find_min_separation(
    flight: dict,
    name: str,
    observer_position: VectorSum,
    ref_datetime: datetime,
    secs: Iterable[float],
) -> Tuple[float, float]:
    """Return the minimum separation and when it happens, checking each one of `secs`."""
    return min(
        (get_separation(flight, name, observer_position, ref_datetime, s), s)
        for s in secs
    )

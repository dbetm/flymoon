from dataclasses import dataclass
from math import asin, atan2, cos, degrees, radians, sin, sqrt
from typing import Tuple, Union

import numpy as np
from numpy.typing import ArrayLike, NDArray
from skyfield.api import wgs84
from skyfield.toposlib import GeographicPosition

from src.constants import EARTH_RADIOUS, NUM_MINUTES_PER_HOUR

FloatArray = NDArray[np.float64]
# The vectorised functions return a float for a single value and an array for many
FloatOrArray = Union[float, FloatArray]


@dataclass
class AreaBoundingBox:
    lat_lower_left: float
    long_lower_left: float
    lat_upper_right: float
    long_upper_right: float


def get_bounding_box(lat: float, lon: float, radius_km: float) -> AreaBoundingBox:
    """Compute the smallest bounding box that contains the circle of `radius_km`
    centered on a position.

    Parameters
    ----------
    lat : float
        Latitude of the center in decimal degrees.
    lon : float
        Longitude of the center in decimal degrees.
    radius_km : float
        Radius of the circle in kilometers.

    Returns
    -------
    AreaBoundingBox
        Bounding box in decimal degrees, clamped to valid latitudes and longitudes.
    """
    angular_radius = radius_km / EARTH_RADIOUS
    delta_lat = degrees(angular_radius)

    # Max longitude extent of a spherical circle; if it contains a pole, it spans
    # every meridian
    ratio = sin(angular_radius) / cos(radians(lat))
    delta_lon = degrees(asin(ratio)) if abs(ratio) < 1 else 180.0

    return AreaBoundingBox(
        lat_lower_left=round(max(lat - delta_lat, -90.0), 6),
        long_lower_left=round(max(lon - delta_lon, -180.0), 6),
        lat_upper_right=round(min(lat + delta_lat, 90.0), 6),
        long_upper_right=round(min(lon + delta_lon, 180.0), 6),
    )


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great circle distance between two points on Earth using the Haversine formula.

    Parameters
    ----------
    lat1 : float
        Latitude of the first point in decimal degrees.
    lon1 : float
        Longitude of the first point in decimal degrees.
    lat2 : float
        Latitude of the second point in decimal degrees.
    lon2 : float
        Longitude of the second point in decimal degrees.

    Returns
    -------
    float
        Distance between the two points in kilometers.

    Notes
    -----
    The Haversine formula calculates the shortest distance over the earth's surface,
    giving an "as-the-crow-flies" distance between the points (ignoring any hills, etc.).

    Formula:
        a = sin²(Δlat/2) + cos(lat1) * cos(lat2) * sin²(Δlon/2)
        c = 2 * atan2(√a, √(1-a))
        distance = R * c

    where R is the Earth's radius and Δlat, Δlon are the differences in latitude and longitude.
    """
    lat1_rad, lon1_rad = radians(lat1), radians(lon1)
    lat2_rad, lon2_rad = radians(lat2), radians(lon2)

    dlat = lat2_rad - lat1_rad
    dlon = lon2_rad - lon1_rad

    a = sin(dlat / 2) ** 2 + cos(lat1_rad) * cos(lat2_rad) * sin(dlon / 2) ** 2
    c = 2 * atan2(sqrt(a), sqrt(1 - a))
    distance_km = EARTH_RADIOUS * c

    return distance_km


def predict_position(
    lat: ArrayLike,
    lon: ArrayLike,
    speed: ArrayLike,
    direction: ArrayLike,
    minutes: ArrayLike,
) -> Tuple[FloatOrArray, FloatOrArray]:
    """Compute the future latitude and longitude of a plane given its current coordinates,
    speed, direction, and the time ahead to know the position. It also accepts arrays, to
    compute many planes and moments at once.

    Parameters
    ----------
    lat : float or array_like
        Current latitude of the plane in decimal degrees.
    lon : float or array_like
        Current longitude of the plane in decimal degrees.
    speed : float or array_like
        Ground speed of the plane in kilometers per hour (km/h).
    direction : float or array_like
        Direction of the plane in degrees from North (0° to 360°).
    minutes : float or array_like
        Time ahead in minutes to predict the future position.

    Returns
    -------
    new_lat : float or np.ndarray
        Predicted future latitude of the plane in decimal degrees.
    new_lon : float or np.ndarray
        Predicted future longitude of the plane in decimal degrees.

    Notes
    -----
    This function uses the Haversine formula to calculate the new position of the plane.
    The following mathematical steps are involved:

    1. Calculate the distance traveled in kilometers.
       Distance (km) = (Speed (km/h) / 60) * Minutes

    2. Convert the direction (bearing) from degrees to radians.
       Bearing (radians) = Direction (degrees) * π / 180

    3. Compute the new latitude using the formula:
       new_lat = asin(sin(lat) * cos(d/R) + cos(lat) * sin(d/R) * cos(bearing))

    4. Compute the new longitude using the formula:
       new_lon = lon + atan2(sin(bearing) * sin(d/R) * cos(lat), cos(d/R) - sin(lat) * sin(new_lat))

    where:
    - lat and lon are the initial latitude and longitude in radians.
    - d is the distance traveled.
    - R is the Earth's radius (mean radius = 6,371 km).
    """
    distance = (speed / NUM_MINUTES_PER_HOUR) * minutes

    # Convert direction to radians
    bearing = np.radians(direction)

    lat_rads = np.radians(lat)
    ratio_d_r = distance / EARTH_RADIOUS

    # Calculate new latitude
    new_lat_rads = np.arcsin(
        np.sin(lat_rads) * np.cos(ratio_d_r)
        + np.cos(lat_rads) * np.sin(ratio_d_r) * np.cos(bearing)
    )
    # Calculate new longitude
    new_lon_rads = np.radians(lon) + np.arctan2(
        np.sin(bearing) * np.sin(ratio_d_r) * np.cos(lat_rads),
        np.cos(ratio_d_r) - np.sin(lat_rads) * np.sin(new_lat_rads),
    )

    return np.degrees(new_lat_rads), np.degrees(new_lon_rads)


def geographic_to_ecef(
    lat: ArrayLike, lon: ArrayLike, elevation: ArrayLike
) -> FloatArray:
    """Convert geographic coordinates (WGS84) to Earth-centered, Earth-fixed ones.

    Parameters
    ----------
    lat, lon : float or array_like
        Latitude and longitude in decimal degrees.
    elevation : float or array_like
        Elevation in meters.

    Returns
    -------
    np.ndarray
        Position (x, y, z) in kilometers, in the last axis.
    """
    lat_rads, lon_rads = np.radians(lat), np.radians(lon)
    elevation_km = np.asarray(elevation) / 1_000
    flattening = 1 / wgs84.inverse_flattening
    ecc_squared = flattening * (2 - flattening)

    # Distance from the surface to the polar axis along the ellipsoid normal
    normal_radius = wgs84.radius.km / np.sqrt(1 - ecc_squared * np.sin(lat_rads) ** 2)
    axis_distance = (normal_radius + elevation_km) * np.cos(lat_rads)

    return np.stack(
        np.broadcast_arrays(
            axis_distance * np.cos(lon_rads),
            axis_distance * np.sin(lon_rads),
            (normal_radius * (1 - ecc_squared) + elevation_km) * np.sin(lat_rads),
        ),
        axis=-1,
    )


def get_directions_from_observer(
    lat: ArrayLike, lon: ArrayLike, elevation: ArrayLike, observer: GeographicPosition
) -> FloatArray:
    """Get the directions in which an observer sees the given positions.

    The observer and the aircraft are both fixed to the rotating Earth, so the direction
    doesn't depend on the time and no astronomical computation is needed.

    Parameters
    ----------
    lat, lon : float or array_like
        Latitude and longitude in decimal degrees.
    elevation : float or array_like
        Elevation in meters.
    observer : GeographicPosition
        Skyfield geographic position of the observer.

    Returns
    -------
    np.ndarray
        Unit vectors (east, north, up), in the last axis.
    """
    obs_lat, obs_lon = observer.latitude.degrees, observer.longitude.degrees
    offset = geographic_to_ecef(lat, lon, elevation) - geographic_to_ecef(
        obs_lat, obs_lon, observer.elevation.m
    )

    sin_lat, cos_lat = sin(radians(obs_lat)), cos(radians(obs_lat))
    sin_lon, cos_lon = sin(radians(obs_lon)), cos(radians(obs_lon))
    ecef_to_enu = np.array(
        [
            [-sin_lon, cos_lon, 0],
            [-sin_lat * cos_lon, -sin_lat * sin_lon, cos_lat],
            [cos_lat * cos_lon, cos_lat * sin_lon, sin_lat],
        ]
    )

    return normalize(offset @ ecef_to_enu.T)


def normalize(vectors: FloatArray) -> FloatArray:
    return vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)


def altaz_to_direction(altitude: ArrayLike, azimuth: ArrayLike) -> FloatArray:
    """Convert altitude and azimuth in degrees to unit vectors (east, north, up)."""
    alt_rads, az_rads = np.radians(altitude), np.radians(azimuth)

    return np.stack(
        [
            np.cos(alt_rads) * np.sin(az_rads),
            np.cos(alt_rads) * np.cos(az_rads),
            np.sin(alt_rads),
        ],
        axis=-1,
    )


def direction_to_altaz(directions: FloatArray) -> Tuple[FloatOrArray, FloatOrArray]:
    """Convert unit vectors (east, north, up) to altitude and azimuth in degrees."""
    east, north, up = np.moveaxis(directions, -1, 0)

    return (
        np.degrees(np.arcsin(np.clip(up, -1, 1))),
        np.degrees(np.arctan2(east, north)) % 360,
    )


def get_angular_separation(
    directions_1: FloatArray, directions_2: FloatArray
) -> FloatOrArray:
    """Angular separation in degrees between unit vectors. It uses the chord between
    them, which keeps the precision for very small angles."""
    chord = np.linalg.norm(directions_1 - directions_2, axis=-1)

    return np.degrees(2 * np.arcsin(np.clip(chord / 2, 0, 1)))


def get_my_pos(lat, lon, elevation, base_ref):
    return base_ref + wgs84.latlon(lat, lon, elevation_m=elevation)

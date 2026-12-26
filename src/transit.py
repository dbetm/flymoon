import os
from datetime import datetime, timedelta
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
from skyfield.vectorlib import VectorSum
from tzlocal import get_localzone_name

from src import logger
from src.astro import CelestialObject
from src.constants import (
    ASTRO_EPHEMERIS,
    CHANGE_ELEVATION,
    COARSE_STEP_SECS,
    NUM_SECONDS_PER_MIN,
    SEARCH_RADIUS_KM,
    TARGET_SAMPLE_STEP_SECS,
    TIME_PRECISION_SECS,
    WEATHER_API_KEY,
    WINDOW_SECS,
    PossibilityLevel,
)
from src.demo import generate_test_flightaware_data
from src.flight_data import AirLabsClient, FlightAwareAeroAPIClient
from src.position import (
    AreaBoundingBox,
    FloatArray,
    direction_to_altaz,
    get_angular_separation,
    get_bounding_box,
    get_directions_from_observer,
    get_my_pos,
    haversine_distance,
    normalize,
    predict_position,
)
from src.weather import get_weather_condition

EARTH = ASTRO_EPHEMERIS["earth"]


def get_possibility_level(angular_separation: float) -> str:
    """Classify transit probability based on angular separation.

    Using 1.0° target diameter (expanded from actual ~0.5° to increase detection
    of partial transits). Classification based on how close the aircraft passes
    to the target center.

    Parameters
    ----------
    angular_separation : float
        Angular separation in degrees between aircraft and target

    Returns
    -------
    str
        Possibility level: HIGH (≤2°), MEDIUM (≤4°), LOW (≤12°), or UNLIKELY (>12°)
    """
    if angular_separation <= 2.0:
        return PossibilityLevel.HIGH.value
    elif angular_separation <= 4.0:
        return PossibilityLevel.MEDIUM.value
    elif angular_separation <= 12.0:
        return PossibilityLevel.LOW.value
    else:
        return PossibilityLevel.UNLIKELY.value


def resolve_flight_ref_datetime(
    default_ref_datetime: datetime, flight: dict
) -> datetime:
    """Use flight's last_update as the positional anchor when available, so the prediction
    starts from the moment the position was actually recorded rather than the current time.
    This reduces positional drift caused by processing lag."""
    flight_ref_datetime = default_ref_datetime
    last_update_str = flight.get("last_update")
    if last_update_str:
        try:
            # Normalize "Z" suffix to "+00:00" for Python < 3.11 compatibility
            normalized = str(last_update_str).replace("Z", "+00:00")
            parsed = datetime.fromisoformat(normalized)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=default_ref_datetime.tzinfo)
            flight_ref_datetime = parsed
        except (ValueError, TypeError):
            logger.warning(
                f"Could not parse last_update='{last_update_str}' for flight {flight.get('name')}, "
                "falling back to ref_datetime"
            )

    return flight_ref_datetime


def find_closest_approaches(
    flights: List[dict],
    ref_datetime: datetime,
    observer_position: VectorSum,
    target: CelestialObject,
) -> Tuple[FloatArray, FloatArray, FloatArray]:
    """Find when each flight will be seen the closest to the target, from now until the end
    of the window time. All flights are computed at once.

    Parameters
    ----------
    flights : List[dict]
        Parsed data of the flights, at least one. See `check_transits`.
    ref_datetime : datetime
        Current datetime (timezone-aware).
    observer_position : VectorSum
        Skyfield position of the observer.
    target : CelestialObject
        Moon or Sun.

    Returns
    -------
    secs : np.ndarray
        Seconds from `ref_datetime` to the closest approach, shape (n,).
    plane_directions, target_directions : np.ndarray
        Unit vectors (east, north, up) in which the plane and the target will be seen at
        that moment, shape (n, 3).

    Notes
    -----
    Planes are assumed to keep their speed, direction and elevation. A coarse grid of times
    locates the minimum angular separation, and then the grid is refined around it. A fixed
    step of 1 second is not enough: a plane can move about 1° per second, and the radius of
    the Moon and Sun is only 0.25°.
    """
    lat, lon, speed, direction, elevation = (
        np.array([flight[key] for flight in flights], dtype=float)[:, np.newaxis]
        for key in ("latitude", "longitude", "speed", "direction", "elevation")
    )
    # Seconds elapsed since the position of each flight was recorded
    lag_secs = np.array(
        [
            (
                ref_datetime - resolve_flight_ref_datetime(ref_datetime, flight)
            ).total_seconds()
            for flight in flights
        ]
    )[:, np.newaxis]

    sample_secs = np.arange(
        0, WINDOW_SECS + TARGET_SAMPLE_STEP_SECS, TARGET_SAMPLE_STEP_SECS
    )
    target_samples = target.get_directions(ref_datetime, sample_secs)

    def get_plane_directions(secs: FloatArray) -> FloatArray:
        future_lat, future_lon = predict_position(
            lat, lon, speed, direction, (secs + lag_secs) / NUM_SECONDS_PER_MIN
        )
        return get_directions_from_observer(
            future_lat, future_lon, elevation, observer_position.target
        )

    def get_target_directions(secs: FloatArray) -> FloatArray:
        return normalize(
            np.stack(
                [np.interp(secs, sample_secs, axis) for axis in target_samples.T],
                axis=-1,
            )
        )

    def pick_closest(secs: FloatArray) -> FloatArray:
        separation = get_angular_separation(
            get_plane_directions(secs), get_target_directions(secs)
        )
        return np.take_along_axis(secs, separation.argmin(axis=1)[:, np.newaxis], 1)

    # The search starts now and not when the position was recorded, otherwise transits
    # that already happened would be reported
    coarse_secs = np.arange(0, WINDOW_SECS + COARSE_STEP_SECS, COARSE_STEP_SECS)
    closest = pick_closest(np.tile(coarse_secs, (len(flights), 1)))

    step = COARSE_STEP_SECS
    while step > TIME_PRECISION_SECS:
        nearby_secs = closest + step * np.linspace(-1, 1, 21)
        closest = pick_closest(np.clip(nearby_secs, 0, WINDOW_SECS))
        step /= 10

    return (
        closest[:, 0],
        get_plane_directions(closest)[:, 0],
        get_target_directions(closest)[:, 0],
    )


def check_transits(
    flights: List[dict],
    ref_datetime: datetime,
    observer_position: VectorSum,
    target: CelestialObject,
) -> List[dict]:
    """Given the data of the flights, compute their possible transits with the target.

    Parameters
    ----------
    flights : List[dict]
        Dictionaries containing the flight data: latitude, longitude, speed, direction,
        elevation, name (which is the id of the flight), origin, destination, coded
        elevation_change and last_update.
    ref_datetime : datetime
        Current datetime (timezone-aware). Used as the time origin for ETA reporting and as
        fallback when flight.last_update is unavailable or unparseable.
    observer_position : VectorSum
        Skyfield position of the observer (latitude, longitude and elevation).
    target : CelestialObject
        It could be the Moon or Sun, or whatever celestial object to compute a possible transit.

    Returns
    -------
    List[dict]
        One result for each flight, in the same order, with the data of the moment when it
        will be the closest to the target. The ETA is in minutes from `ref_datetime`.
    """
    if not flights:
        return []

    closest_secs, plane_directions, target_directions = find_closest_approaches(
        flights, ref_datetime, observer_position, target
    )
    separations = get_angular_separation(plane_directions, target_directions)
    plane_alts, plane_azs = direction_to_altaz(plane_directions)
    target_alts, target_azs = direction_to_altaz(target_directions)

    observer = observer_position.target
    POSSIBLE_TRANSIT_LEVELS = {
        PossibilityLevel.HIGH.value,
        PossibilityLevel.MEDIUM.value,
    }
    results = list()

    for idx, flight in enumerate(flights):
        secs, separation, plane_alt, plane_az, target_alt, target_az = (
            float(values[idx])
            for values in (
                closest_secs,
                separations,
                plane_alts,
                plane_azs,
                target_alts,
                target_azs,
            )
        )
        possibility_level = get_possibility_level(separation)
        is_possible_transit = 1 if possibility_level in POSSIBLE_TRANSIT_LEVELS else 0
        az_diff = abs(plane_az - target_az)

        # Horizontal distance from observer to aircraft in kilometers
        distance_km = haversine_distance(
            float(observer.latitude.degrees),
            float(observer.longitude.degrees),
            flight["latitude"],
            flight["longitude"],
        )

        results.append(
            {
                "id": flight["name"],
                "aircraft_type": flight.get("aircraft_type", "N/A"),
                "fa_flight_id": flight.get("fa_flight_id", ""),
                "origin": flight["origin"],
                "destination": flight["destination"],
                "alt_diff": round(abs(plane_alt - target_alt), 2),
                "az_diff": round(min(az_diff, 360 - az_diff), 2),
                "angular_separation": round(separation, 2),
                "eta": round(secs / NUM_SECONDS_PER_MIN, 2),
                "transit_datetime": (
                    (ref_datetime + timedelta(seconds=secs)).strftime("%H:%M:%S")
                    if is_possible_transit == 1
                    else None
                ),
                "target_alt": round(target_alt, 2),
                "plane_alt": round(plane_alt, 2),
                "target_az": round(target_az, 2),
                "plane_az": round(plane_az, 2),
                "is_possible_transit": is_possible_transit,
                "possibility_level": possibility_level,
                "elevation_change": CHANGE_ELEVATION.get(
                    flight["elevation_change"], None
                ),
                "direction": flight["direction"],
                "speed": flight["speed"],
                "target": target.name,
                "latitude": flight["latitude"],
                "longitude": flight["longitude"],
                "aircraft_elevation": round(
                    flight.get("elevation", 0) / 1_000, 2
                ),  # Current altitude in kilometers
                "distance_km": round(distance_km, 1),  # Distance from observer in km
                # "waypoints": flight.get("waypoints"),
                "last_data_update": flight.get("last_update"),
            }
        )

    return results


def get_bounding_box_from_env() -> Optional[AreaBoundingBox]:
    """Get the optional fixed search area from .env, only if all its values are set."""
    values = [
        os.getenv(name)
        for name in (
            "LAT_LOWER_LEFT",
            "LONG_LOWER_LEFT",
            "LAT_UPPER_RIGHT",
            "LONG_UPPER_RIGHT",
        )
    ]

    if not all(values):
        if any(values):
            logger.warning(
                "Incomplete bounding box in .env, ignoring it and computing it"
                " from the observer position"
            )
        return None

    lat_lower_left, long_lower_left, lat_upper_right, long_upper_right = map(
        float, values
    )

    return AreaBoundingBox(
        lat_lower_left=lat_lower_left,
        long_lower_left=long_lower_left,
        lat_upper_right=lat_upper_right,
        long_upper_right=long_upper_right,
    )


def get_transits(
    latitude: float,
    longitude: float,
    elevation: float,
    target_name: str = "auto",
    test_mode: bool = False,
    min_altitude: float = 15,
    custom_bbox: dict = None,
    adsb_provider: str = "flightaware-aeroapi",
    check_weather: bool = True,
) -> dict:
    """Get transit predictions for celestial targets.

    Parameters
    ----------
    target_name : str
        'moon', 'sun', or 'auto' (checks both if conditions permit)
    min_altitude : float
        Minimum altitude in degrees for target to be tracked (default 15)
    test_mode : bool
        If True, return mock results for demonstration
    custom_bbox : dict
        Optional custom bounding box with keys: lat_lower_left, lon_lower_left, lat_upper_right, lon_upper_right.
        If not given, the bounding box from .env is used if set, otherwise it is computed
        from the observer position.
    adsb_provider: str:
        Optional ADSB provider name to use. You must set the API Key for the choosen one. Default: `flightaware-aeroapi`.
    check_weather : bool
        If True, check weather only if the API key was configured.
    """
    OBSERVER_POSITION = get_my_pos(
        lat=latitude,
        lon=longitude,
        elevation=elevation,
        base_ref=EARTH,
    )

    if min_altitude < 0:
        min_altitude = 0
        logger.warning(
            "Min altitude was changed to 0, no below horizon is tracking possible"
        )

    logger.info(
        f"Starting transit computation for {target_name} target, using {adsb_provider} ADS-B provider"
    )

    # Get the local timezone using tzlocal
    local_timezone = get_localzone_name()
    naive_datetime_now = datetime.now()
    ref_datetime = naive_datetime_now.replace(tzinfo=ZoneInfo(local_timezone))

    # Determine which targets to check
    target_names = ["moon", "sun"] if target_name == "auto" else [target_name]
    targets_to_check = []
    target_coordinates = {}

    # Check both moon and sun if conditions permit
    for target in target_names:
        obj = CelestialObject(name=target, observer_position=OBSERVER_POSITION)
        obj.update_position(ref_datetime=ref_datetime)
        coords = obj.get_coordinates(precision=4)

        target_coordinates[target] = coords

        if coords["altitude"] >= min_altitude:
            targets_to_check.append(target)
        else:
            reason = (
                "below horizon or threshold"
                if coords["altitude"] < min_altitude
                else "weather"
            )
            logger.info(f"{target} at {coords['altitude']}° - skipped ({reason})")

    data = list()
    tracking_targets = targets_to_check.copy()  # For response

    # Search area priority: custom bounding box > fixed one from .env > computed from
    # the observer position (distance an aircraft flies during the window time)
    if custom_bbox:
        search_bbox = AreaBoundingBox(
            lat_lower_left=custom_bbox["lat_lower_left"],
            long_lower_left=custom_bbox["lon_lower_left"],
            lat_upper_right=custom_bbox["lat_upper_right"],
            long_upper_right=custom_bbox["lon_upper_right"],
        )
    else:
        search_bbox = get_bounding_box_from_env()

        if search_bbox:
            logger.info(f"Using bounding box as search area from ENV: {search_bbox}")
        else:
            search_bbox = get_bounding_box(latitude, longitude, SEARCH_RADIUS_KM)
            logger.info(
                f"Using bounding box computed from observer position: {search_bbox}"
            )

    # Instanciate the ADSB provider client
    if adsb_provider == "flightaware-aeroapi":
        adsb_client = FlightAwareAeroAPIClient(
            search_bbox, os.getenv("AEROAPI_API_KEY")
        )
    elif adsb_provider == "airlabs":
        adsb_client = AirLabsClient(search_bbox, os.getenv("AIRLABS_API_KEY"))
    else:
        raise ValueError(
            "Pass a valid ADSB provider name, allowed values: flightaware-aeroapi, airlabs"
        )

    # Check weather conditions
    if targets_to_check and check_weather:
        is_clear, weather_info = get_weather_condition(
            latitude, longitude, WEATHER_API_KEY, test_mode
        )
    else:
        is_clear, weather_info = get_weather_condition(
            latitude, longitude, WEATHER_API_KEY, return_default_response=True
        )

    if targets_to_check and is_clear:
        # Fetch flight data once
        if test_mode:
            logger.info("🧪 TEST MODE: generating test flight data...")
            raw_flight_data = generate_test_flightaware_data(
                OBSERVER_POSITION, targets_to_check, target_coordinates
            )
        else:
            raw_flight_data = adsb_client.get_flight_data()

        flight_data = list()
        for flight in raw_flight_data["flights"]:
            # flight_data.append(parse_fligh_data(flight))
            parsed_data_flight = adsb_client.parse(flight)

            if parsed_data_flight:
                flight_data.append(parsed_data_flight)

        num_discarded = len(raw_flight_data["flights"]) - len(flight_data)
        logger.info(
            f"there are {len(flight_data)} flights near"
            f" ({num_discarded} discarded due to incomplete data)"
        )

        # Check transits for each target
        for target in targets_to_check:
            celestial_obj = CelestialObject(
                name=target, observer_position=OBSERVER_POSITION
            )

            naive_datetime_now = (
                datetime.now()
            )  # get again datetime as reference, must be updated as possible
            ref_datetime = naive_datetime_now.replace(tzinfo=ZoneInfo(local_timezone))
            transit_results = check_transits(
                flight_data, ref_datetime, OBSERVER_POSITION, celestial_obj
            )
            data.extend(transit_results)

            for transit_result in transit_results:
                logger.info(transit_result)

    return {
        "flights": data,
        "targetCoordinates": target_coordinates,
        "trackingTargets": tracking_targets,
        "weather": weather_info,
        "boundingBox": {
            "latLowerLeft": float(search_bbox.lat_lower_left),
            "lonLowerLeft": float(search_bbox.long_lower_left),
            "latUpperRight": float(search_bbox.lat_upper_right),
            "lonUpperRight": float(search_bbox.long_upper_right),
        },
        "observerPosition": {
            "latitude": latitude,
            "longitude": longitude,
            "elevation": elevation,
        },
        "isTestMode": test_mode,
    }

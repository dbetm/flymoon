from datetime import datetime, timedelta
from typing import Iterable, Tuple

from skyfield.timelib import Time
from skyfield.units import Angle
from skyfield.vectorlib import VectorSum

from src.constants import ASTRO_EPHEMERIS, EARTH_TIMESCALE
from src.position import FloatArray, altaz_to_direction


class CelestialObject:

    def __init__(self, name: str, observer_position: VectorSum) -> None:
        self.name = name
        self.altitude = None
        self.azimuthal = None
        self.observer_position = observer_position
        self.data_obj = ASTRO_EPHEMERIS[name]

    def update_position(self, ref_datetime: datetime) -> None:
        """Get the position of celestial object given the datetime reference from the
        current observer position.

        Parameters
        ----------
        ref_datetime : datetime
            Python datetime object to get the future or past position of the celestial object.
        """
        self.altitude, self.azimuthal = self._get_altaz(
            EARTH_TIMESCALE.from_datetime(ref_datetime)
        )

    def get_directions(
        self, ref_datetime: datetime, secs: Iterable[float]
    ) -> FloatArray:
        """Get the directions in which the celestial object is seen at several moments.

        Parameters
        ----------
        ref_datetime : datetime
            Time origin (timezone-aware).
        secs : array_like
            Seconds from `ref_datetime`, shape (n,).

        Returns
        -------
        np.ndarray
            Unit vectors (east, north, up), shape (n, 3).
        """
        times = EARTH_TIMESCALE.from_datetimes(
            [ref_datetime + timedelta(seconds=float(sec)) for sec in secs]
        )
        altitude, azimuthal = self._get_altaz(times)

        return altaz_to_direction(altitude.degrees, azimuthal.degrees)

    def _get_altaz(self, time_: Time) -> Tuple[Angle, Angle]:
        astrometric = self.observer_position.at(time_).observe(self.data_obj)
        altitude, azimuthal, _ = astrometric.apparent().altaz()

        return altitude, azimuthal

    def __str__(self):
        return f"{self.name=}, {self.altitude=}, {self.azimuthal=}"

    def get_coordinates(self, precision: int = 2) -> dict:
        return {
            "altitude": round(self.altitude.degrees, precision),
            "azimuthal": round(self.azimuthal.degrees, precision),
        }

import copy
import json
import unittest

from src.flight_data import AirLabsClient, FlightAwareAeroAPIClient


class FlightAwareParseTest(unittest.TestCase):
    def setUp(self):
        with open("data/raw_flight_data_aeroapi_example.json") as f:
            self.flights = json.load(f)["flights"]
        self.flight = copy.deepcopy(self.flights[0])
        self.client = FlightAwareAeroAPIClient(None, None)

    def test_parses_all_example_flights(self):
        for flight in self.flights:
            self.assertIsNotNone(self.client.parse(flight))

    def test_discards_flight_without_essential_data(self):
        for col in ("latitude", "longitude", "heading", "groundspeed", "altitude"):
            flight = copy.deepcopy(self.flight)
            flight["last_position"][col] = None
            self.assertIsNone(self.client.parse(flight), col)

        self.flight["last_position"] = None
        self.assertIsNone(self.client.parse(self.flight))

    def test_keeps_flight_without_optional_data(self):
        for col in ("origin", "destination", "waypoints"):
            self.flight[col] = None

        parsed = self.client.parse(self.flight)

        self.assertEqual(parsed["origin"], "N/D")
        self.assertEqual(parsed["destination"], "N/D")
        self.assertIsNone(parsed["waypoints"])

    def test_destination_could_be_a_text(self):
        self.flight["destination"] = "None"
        self.assertEqual(self.client.parse(self.flight)["destination"], "N/D")

    def test_heading_to_north_is_valid(self):
        self.flight["last_position"]["heading"] = 0
        self.assertEqual(self.client.parse(self.flight)["direction"], 0)


class AirLabsParseTest(unittest.TestCase):
    def setUp(self):
        with open("data/raw_flight_data_airlabs_example.json") as f:
            self.flights = json.load(f)["response"]
        self.flight = copy.deepcopy(self.flights[0])
        self.client = AirLabsClient(None, None)

    def test_parses_all_example_flights(self):
        for flight in self.flights:
            self.assertIsNotNone(self.client.parse(flight))

    def test_heading_to_north_is_valid(self):
        self.flight["dir"] = 0
        self.assertEqual(self.client.parse(self.flight)["direction"], 0)

    def test_discards_flight_without_essential_data_or_on_ground(self):
        for col in ("speed", "lat", "lng", "dir", "alt"):
            self.assertIsNone(self.client.parse({**self.flight, col: None}), col)

        for col in ("speed", "alt"):
            self.assertIsNone(self.client.parse({**self.flight, col: 0}), col)

    def test_keeps_flight_without_optional_data(self):
        self.flight["v_speed"] = None
        for col in ("flight_icao", "dep_iata", "arr_iata", "updated"):
            self.flight.pop(col)

        parsed = self.client.parse(self.flight)

        self.assertEqual(parsed["name"], self.flight["flight_iata"])
        self.assertEqual(parsed["origin"], "N/D")
        self.assertEqual(parsed["destination"], "N/D")
        self.assertEqual(parsed["elevation_change"], "-")
        self.assertIsNone(parsed["last_update"])


if __name__ == "__main__":
    unittest.main()

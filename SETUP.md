# Flymoon — Setup & Configuration

## Pre-requisites

- Python 3.9+
- Download or clone this project from GitHub. If you downloaded a zip file, extract it first.

---

## Installation

### Linux / macOS

1. Open a Terminal and navigate to the project directory.
2. Run setup — this creates a virtual environment and installs all required dependencies:

```shell
make setup
```

3. Activate the virtual environment:

```shell
source .venv/bin/activate
```

### Windows

1. Open CMD and navigate to the project directory.
2. Create the `.env` file from the template:

```shell
copy .env.mock .env
```

3. Create a virtual environment:

```shell
python -m venv .venv
```

4. Activate it:

```shell
.venv\Scripts\activate
```

5. Install dependencies:

```shell
pip install -r requirements.txt
```

---

## Configuration

You need to set up at minimum an ADSB API key before running the app. The flight search area is computed automatically from your location. You can do this interactively with the wizard or manually by editing the `.env` file.

### Option A — Interactive wizard (recommended)

Run the wizard and follow the on-screen prompts:

```shell
python3 src/config_wizard.py --setup
```

On Windows, use `python` instead of `python3`:

```shell
python src\config_wizard.py --setup
```

The wizard guides you through 3 steps:

1. **ADSB Provider API key** — At least one is required for real-time flight data. You can set one or both:
   - [FlightAware AeroAPI](https://flightaware.com/aeroapi/signup/personal) *(recommended, 100 free requests/month)*
   - [AirLabs](https://airlabs.co/) *(1000 free requests/month)*

2. **Push notifications** *(optional)* — A [Pushbullet](https://www.pushbullet.com/) API key to receive smartphone alerts when a transit is detected in auto mode.

3. **Weather filtering** *(optional)* — An [OpenWeatherMap](https://openweathermap.org/api) API key to skip transit checks when cloud cover is too high.

All settings are saved to the `.env` file. You can re-run the wizard at any time to update your configuration.

To validate the current configuration without making changes:

```shell
python3 src/config_wizard.py --validate
```

---

### Option B — Manual setup

Open the `.env` file with any text editor. You may need to enable hidden files visibility in your file explorer.

> On Windows, if you don't have a suitable text editor, [Notepad++](https://notepad-plus-plus.org/downloads/) is a good option.

**Required**

| Variable | Description |
|---|---|
| `AEROAPI_API_KEY` | [FlightAware AeroAPI](https://www.flightaware.com/aeroapi/signup/personal) key — recommended, 100 free requests/month |
| `AIRLABS_API_KEY` | [AirLabs](https://airlabs.co/) key — alternative, 1000 free requests/month |

At least one ADSB key is required.

**Optional**

| Variable | Description |
|---|---|
| `PUSH_BULLET_API_KEY` | [Pushbullet](https://www.pushbullet.com/) key for smartphone push notifications in auto mode. Go to *Settings* > *Create Access Token* after installing the app. |
| `OPENWEATHER_API_KEY` | [OpenWeatherMap](https://openweathermap.org/api) key for weather-based filtering (skips checks when too cloudy). |
| `LAT_LOWER_LEFT` / `LONG_LOWER_LEFT` | Southwest corner of a fixed flight search area (see below) |
| `LAT_UPPER_RIGHT` / `LONG_UPPER_RIGHT` | Northeast corner of a fixed flight search area (see below) |

**Flight search area**

By default, the area to search for flights is computed from your location: a box around you covering the distance an average commercial aircraft flies in 15 minutes (about 212 km at 850 km/h). In the browser, you can still adjust it by dragging the corners of the box in the map view; saving a different position or clearing it brings back the computed one.

To always use a fixed area instead (in the web app and in monitor mode), set the four bounding box variables. Use [MAPS.ie](https://www.maps.ie/coordinates.html) or right-click on Google Maps to get coordinates.

![](data/assets/bounding-box-example.png)

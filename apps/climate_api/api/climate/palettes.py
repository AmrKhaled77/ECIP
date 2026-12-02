"""Standard 5-class color palettes for climate metrics."""

DEFAULT_CLIMATE_COLORS = [
    "#0D9488",  # Blue-green (Very Low)
    "#2DD4BF",  # Teal-green (Low)
    "#FACC15",  # Amber-yellow (Medium)
    "#F97316",  # Orange (High)
    "#DC2626",  # Orange-red (Very high)
]

_TEMPERATURE_COLORS = [
    "#2B83BA",  # Cool blue
    "#74ADD1",  # Light blue
    "#FEE090",  # Warm yellow
    "#F46D43",  # Orange
    "#D73027",  # Red
]

_HEAT_DAYS_COLORS = [
    "#FEF0D9",  # Pale yellow
    "#FDCC8A",  # Light orange
    "#FC8D59",  # Orange
    "#E34A33",  # Red-orange
    "#B30000",  # Deep red
]

_PRECIPITATION_COLORS = [
    "#D8B365",  # Dry tan
    "#C7EAE5",  # Light aqua
    "#5AB4AC",  # Teal
    "#2B8CBE",  # Medium blue
    "#08519C",  # Deep blue
]

_HUMIDITY_COLORS = [
    "#DFC27D",  # Dry sand
    "#C7EAE5",  # Pale cyan
    "#80CDC1",  # Teal
    "#35978F",  # Deep teal
    "#01665E",  # Dark blue-green
]

_WIND_COLORS = [
    "#E0F3F8",  # Calm pale cyan
    "#91BFDB",  # Light blue
    "#4575B4",  # Blue
    "#756BB1",  # Indigo
    "#54278F",  # Deep purple
]

_RADIATION_COLORS = [
    "#FFFFCC",  # Pale yellow
    "#FED976",  # Gold
    "#FD8D3C",  # Orange
    "#E31A1C",  # Red
    "#800026",  # Deep crimson
]

_PRESSURE_COLORS = [
    "#3288BD",  # Low pressure blue
    "#66C2A5",  # Blue-green
    "#FEE08B",  # Neutral yellow
    "#F46D43",  # High orange
    "#D53E4F",  # High red
]

_CLOUD_COLORS = [
    "#6BAED6",  # Clear sky blue
    "#BDD7E7",  # Mostly clear
    "#D9D9D9",  # Partly cloudy
    "#969696",  # Mostly cloudy
    "#525252",  # Overcast
]

METRIC_COLOR_PALETTES = {
    # Temperature
    "tmp": _TEMPERATURE_COLORS,
    "tas": _TEMPERATURE_COLORS,
    "temp": _TEMPERATURE_COLORS,
    "temp_avg": _TEMPERATURE_COLORS,
    "tmx": _TEMPERATURE_COLORS,
    "tmax": _TEMPERATURE_COLORS,
    "tasmax": _TEMPERATURE_COLORS,
    "temp_max": _TEMPERATURE_COLORS,
    "tmn": _TEMPERATURE_COLORS,
    "tmin": _TEMPERATURE_COLORS,
    "tasmin": _TEMPERATURE_COLORS,
    "temp_min": _TEMPERATURE_COLORS,
    # Heat days
    "heat_days_over_threshold": _HEAT_DAYS_COLORS,
    # Precipitation
    "pre": _PRECIPITATION_COLORS,
    "pr": _PRECIPITATION_COLORS,
    "precip": _PRECIPITATION_COLORS,
    "precipitation": _PRECIPITATION_COLORS,
    # Humidity
    "hurs": _HUMIDITY_COLORS,
    "rh": _HUMIDITY_COLORS,
    "huss": _HUMIDITY_COLORS,
    "spec_humidity": _HUMIDITY_COLORS,
    # Wind
    "sfcwind": _WIND_COLORS,
    "wind_speed": _WIND_COLORS,
    # Radiation
    "rsds": _RADIATION_COLORS,
    "solar_rad": _RADIATION_COLORS,
    "rlds": _RADIATION_COLORS,
    "longwave_rad": _RADIATION_COLORS,
    # Pressure
    "psl": _PRESSURE_COLORS,
    "pressure_sl": _PRESSURE_COLORS,
    # Cloud cover
    "cld": _CLOUD_COLORS,
    "clt": _CLOUD_COLORS,
}


def get_climate_metric_colors(variable_code):
    """Return a 5-color hex list for a climate variable code, or the default ramp."""
    key = (variable_code or "").strip().lower()
    palette = METRIC_COLOR_PALETTES.get(key, DEFAULT_CLIMATE_COLORS)
    return list(palette)

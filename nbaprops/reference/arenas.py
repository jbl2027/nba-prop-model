"""Static venue table for travel / time-zone / altitude context, keyed by ESPN venue id.

Coordinates are arena locations (good to ~1 km). altitude_m is the city elevation. HIGH_ALTITUDE_M flags
DEN and UTA (spec §4). Venues that are not a team's regular arena (Mexico City, Paris, Berlin, London,
Las Vegas NBA Cup, Austin) are listed too; an unknown venue id falls back to the home team's arena and is
logged by the caller.
"""
from __future__ import annotations

HIGH_ALTITUDE_M = 1000

# espn_venue_id: (name, lat, lon, tz, altitude_m, home_tricode or None for neutral)
VENUES: dict[str, tuple[str, float, float, str, int, str | None]] = {
    "1827": ("State Farm Arena", 33.7573, -84.3963, "America/New_York", 320, "ATL"),
    "1824": ("TD Garden", 42.3662, -71.0621, "America/New_York", 6, "BOS"),
    "3559": ("Barclays Center", 40.6826, -73.9754, "America/New_York", 15, "BKN"),
    "1893": ("Spectrum Center", 35.2251, -80.8392, "America/New_York", 230, "CHA"),
    "1847": ("United Center", 41.8807, -87.6742, "America/Chicago", 180, "CHI"),
    "3417": ("Rocket Arena", 41.4965, -81.6882, "America/New_York", 200, "CLE"),
    "516": ("American Airlines Center", 32.7905, -96.8103, "America/Chicago", 140, "DAL"),
    "892": ("Ball Arena", 39.7487, -105.0077, "America/Denver", 1609, "DEN"),
    "5404": ("Little Caesars Arena", 42.3411, -83.0553, "America/Detroit", 190, "DET"),
    "6270": ("Chase Center", 37.7680, -122.3877, "America/Los_Angeles", 5, "GSW"),
    "1394": ("Toyota Center", 29.7508, -95.3621, "America/Chicago", 15, "HOU"),
    "2183": ("Gainbridge Fieldhouse", 39.7640, -86.1555, "America/Indiana/Indianapolis", 220, "IND"),
    "10642": ("Intuit Dome", 33.9450, -118.3430, "America/Los_Angeles", 30, "LAC"),
    "1841": ("Crypto.com Arena", 34.0430, -118.2673, "America/Los_Angeles", 90, "LAL"),
    "1392": ("FedExForum", 35.1382, -90.0506, "America/Chicago", 80, "MEM"),
    "3438": ("Kaseya Center", 25.7814, -80.1870, "America/New_York", 2, "MIA"),
    "5777": ("Fiserv Forum", 43.0451, -87.9172, "America/Chicago", 190, "MIL"),
    "2029": ("Target Center", 44.9795, -93.2761, "America/Chicago", 260, "MIN"),
    "985": ("Smoothie King Center", 29.9490, -90.0821, "America/Chicago", 2, "NOP"),
    "1830": ("Madison Square Garden", 40.7505, -73.9934, "America/New_York", 10, "NYK"),
    "2559": ("Paycom Center", 35.4634, -97.5151, "America/Chicago", 370, "OKC"),
    "3432": ("Kia Center", 28.5392, -81.3839, "America/New_York", 30, "ORL"),
    "1845": ("Wells Fargo / Xfinity Mobile Arena", 39.9012, -75.1720, "America/New_York", 10, "PHI"),
    "1949": ("Footprint / Mortgage Matchup Center", 33.4457, -112.0712, "America/Phoenix", 330, "PHX"),
    "3423": ("Moda Center", 45.5316, -122.6668, "America/Los_Angeles", 15, "POR"),
    "5310": ("Golden 1 Center", 38.5802, -121.4997, "America/Los_Angeles", 9, "SAC"),
    "780": ("Frost Bank Center", 29.4270, -98.4375, "America/Chicago", 200, "SAS"),
    "1838": ("Scotiabank Arena", 43.6435, -79.3791, "America/Toronto", 80, "TOR"),
    "3093": ("Delta Center", 40.7683, -111.9011, "America/Denver", 1288, "UTA"),
    "1823": ("Capital One Arena", 38.8981, -77.0209, "America/New_York", 20, "WAS"),
    # neutral / alternate sites
    "5060": ("T-Mobile Arena (NBA Cup)", 36.1029, -115.1784, "America/Los_Angeles", 610, None),
    "5779": ("Arena CDMX", 19.4910, -99.1690, "America/Mexico_City", 2240, None),
    "11593": ("Uber Arena Berlin", 52.5053, 13.4430, "Europe/Berlin", 35, None),
    "6272": ("The O2 London", 51.5030, 0.0032, "Europe/London", 5, None),
    "7317": ("Moody Center Austin", 30.2820, -97.7320, "America/Chicago", 150, None),
}

TEAM_HOME_VENUE = {v[5]: k for k, v in VENUES.items() if v[5]}

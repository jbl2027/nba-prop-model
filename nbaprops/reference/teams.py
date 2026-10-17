"""Static team table: NBA (stats.nba.com / injury report) ids and tricodes <-> ESPN ids and abbreviations."""
from __future__ import annotations

# tricode: (nba_team_id, espn_team_id, espn_abbr, full_name as printed on the official injury report)
TEAMS: dict[str, tuple[int, str, str, str]] = {
    "ATL": (1610612737, "1", "ATL", "Atlanta Hawks"),
    "BOS": (1610612738, "2", "BOS", "Boston Celtics"),
    "BKN": (1610612751, "17", "BKN", "Brooklyn Nets"),
    "CHA": (1610612766, "30", "CHA", "Charlotte Hornets"),
    "CHI": (1610612741, "4", "CHI", "Chicago Bulls"),
    "CLE": (1610612739, "5", "CLE", "Cleveland Cavaliers"),
    "DAL": (1610612742, "6", "DAL", "Dallas Mavericks"),
    "DEN": (1610612743, "7", "DEN", "Denver Nuggets"),
    "DET": (1610612765, "8", "DET", "Detroit Pistons"),
    "GSW": (1610612744, "9", "GS", "Golden State Warriors"),
    "HOU": (1610612745, "10", "HOU", "Houston Rockets"),
    "IND": (1610612754, "11", "IND", "Indiana Pacers"),
    "LAC": (1610612746, "12", "LAC", "LA Clippers"),
    "LAL": (1610612747, "13", "LAL", "Los Angeles Lakers"),
    "MEM": (1610612763, "29", "MEM", "Memphis Grizzlies"),
    "MIA": (1610612748, "14", "MIA", "Miami Heat"),
    "MIL": (1610612749, "15", "MIL", "Milwaukee Bucks"),
    "MIN": (1610612750, "16", "MIN", "Minnesota Timberwolves"),
    "NOP": (1610612740, "3", "NO", "New Orleans Pelicans"),
    "NYK": (1610612752, "18", "NY", "New York Knicks"),
    "OKC": (1610612760, "25", "OKC", "Oklahoma City Thunder"),
    "ORL": (1610612753, "19", "ORL", "Orlando Magic"),
    "PHI": (1610612755, "20", "PHI", "Philadelphia 76ers"),
    "PHX": (1610612756, "21", "PHX", "Phoenix Suns"),
    "POR": (1610612757, "22", "POR", "Portland Trail Blazers"),
    "SAC": (1610612758, "23", "SAC", "Sacramento Kings"),
    "SAS": (1610612759, "24", "SA", "San Antonio Spurs"),
    "TOR": (1610612761, "28", "TOR", "Toronto Raptors"),
    "UTA": (1610612762, "26", "UTAH", "Utah Jazz"),
    "WAS": (1610612764, "27", "WSH", "Washington Wizards"),
}

ESPN_ID_TO_TRICODE = {v[1]: k for k, v in TEAMS.items()}
ESPN_ABBR_TO_TRICODE = {v[2]: k for k, v in TEAMS.items()}
NBA_ID_TO_TRICODE = {v[0]: k for k, v in TEAMS.items()}

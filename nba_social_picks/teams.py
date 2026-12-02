"""NBA team names, nicknames and abbreviations used to spot which team a post is about."""

TEAMS = {
    "ATL": ["Hawks", "Atlanta", "ATL"],
    "BOS": ["Celtics", "Boston", "BOS", "Celts"],
    "BKN": ["Nets", "Brooklyn", "BKN"],
    "CHA": ["Hornets", "Charlotte", "CHA"],
    "CHI": ["Bulls", "Chicago", "CHI"],
    "CLE": ["Cavaliers", "Cavs", "Cleveland", "CLE"],
    "DAL": ["Mavericks", "Mavs", "Dallas", "DAL"],
    "DEN": ["Nuggets", "Denver", "DEN", "Nugs"],
    "DET": ["Pistons", "Detroit", "DET"],
    "GSW": ["Warriors", "Golden State", "GSW", "Dubs"],
    "HOU": ["Rockets", "Houston", "HOU"],
    "IND": ["Pacers", "Indiana", "IND"],
    "LAC": ["Clippers", "Clips", "LAC"],
    "LAL": ["Lakers", "LAL"],
    "MEM": ["Grizzlies", "Grizz", "Memphis", "MEM"],
    "MIA": ["Heat", "Miami", "MIA"],
    "MIL": ["Bucks", "Milwaukee", "MIL"],
    "MIN": ["Timberwolves", "Wolves", "Minnesota", "MIN"],
    "NOP": ["Pelicans", "Pels", "New Orleans", "NOP"],
    "NYK": ["Knicks", "New York", "NYK"],
    "OKC": ["Thunder", "Oklahoma City", "OKC"],
    "ORL": ["Magic", "Orlando", "ORL"],
    "PHI": ["76ers", "Sixers", "Philadelphia", "Philly", "PHI"],
    "PHX": ["Suns", "Phoenix", "PHX", "PHO"],
    "POR": ["Trail Blazers", "Blazers", "Portland", "POR"],
    "SAC": ["Kings", "Sacramento", "SAC"],
    "SAS": ["Spurs", "San Antonio", "SAS"],
    "TOR": ["Raptors", "Toronto", "TOR"],
    "UTA": ["Jazz", "Utah", "UTA"],
    "WAS": ["Wizards", "Washington", "WAS", "Wiz"],
}


def aliases(code: str) -> list[str]:
    return TEAMS[code.upper()]


def find_code(name: str) -> str:
    """Turn 'Nuggets', 'denver' or 'DEN' into 'DEN'."""
    n = name.strip().lower()
    for code, names in TEAMS.items():
        if n == code.lower() or any(n == a.lower() for a in names):
            return code
    raise ValueError(f"Unknown NBA team: {name}")

"""The filing cabinet: creates the database file and its two tables."""
import sqlite3
from pathlib import Path

# The database file will live at chess_coach/data/chess.db
DB_PATH = Path(__file__).resolve().parent / "data" / "chess.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id            TEXT PRIMARY KEY,   -- the game's chess.com URL (unique for every game)
    username      TEXT NOT NULL,
    played_at     INTEGER,            -- when the game ended (unix timestamp)
    time_class    TEXT,               -- bullet / blitz / rapid / daily
    time_control  TEXT,               -- e.g. "600" or "180+2"
    rated         INTEGER,            -- 1 = rated, 0 = casual
    my_color      TEXT,               -- 'white' or 'black'
    my_rating     INTEGER,
    opp_rating    INTEGER,
    result        TEXT,               -- 'win' / 'loss' / 'draw' (from MY side)
    result_reason TEXT,               -- resigned, timeout, checkmated...
    eco           TEXT,               -- opening code, e.g. B01
    opening       TEXT,               -- opening name
    pgn           TEXT NOT NULL       -- the full game in standard chess notation
);

CREATE TABLE IF NOT EXISTS moves (
    game_id     TEXT NOT NULL REFERENCES games(id),
    ply         INTEGER NOT NULL,     -- move number counting both sides: 1 = White's 1st move
    color       TEXT NOT NULL,        -- who played this move
    san         TEXT NOT NULL,        -- the move, e.g. "Nf3"
    uci         TEXT NOT NULL,        -- same move in computer format, e.g. "g1f3"
    fen_before  TEXT NOT NULL,        -- board position BEFORE the move (what the player saw)
    clock_after REAL,                 -- seconds left on the clock after this move
    time_spent  REAL,                 -- seconds spent thinking on this move
    PRIMARY KEY (game_id, ply)
);
"""

def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database (creating it and its tables if they don't exist yet)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn

if __name__ == "__main__":
    conn = connect()
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    print("Database ready at:", DB_PATH)
    print("Tables:", [t[0] for t in tables])
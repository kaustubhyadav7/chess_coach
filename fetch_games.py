"""Downloads all your Chess.com games and stores them (plus every move) in the database.

Run:  python fetch_games.py Kaustubh1409
Safe to re-run: games already in the database are skipped.
"""
import io
import sys
import time

import chess
import chess.pgn
import requests

from db import connect

# Chess.com asks API users to identify themselves; requests without this can get blocked.
HEADERS = {"User-Agent": "chess-coach personal project (github: your-username)"}
DRAW_CODES = {"agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"}


def get_json(url: str) -> dict:
    """Fetch a URL and return its JSON, retrying a few times if Chess.com is busy."""
    for attempt in range(4):
        r = requests.get(url, headers=HEADERS, timeout=30)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 429:          # "too many requests": wait and retry
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
    raise RuntimeError(f"Gave up on {url}")


def parse_time_control(tc: str):
    """'180+2' -> (180, 2).  '600' -> (600, 0).  Daily games like '1/86400' -> (None, None)."""
    if not tc or "/" in tc:
        return None, None
    base, _, inc = tc.partition("+")
    return float(base), float(inc or 0)


def my_result(me: dict) -> str:
    """Chess.com gives each side a code like 'win', 'resigned', 'agreed'. Squash it to win/loss/draw."""
    if me["result"] == "win":
        return "win"
    if me["result"] in DRAW_CODES:
        return "draw"
    return "loss"


def extract_moves(game_id: str, pgn_text: str, time_control: str):
    """Replay the game move by move and build one row per move."""
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    base, inc = parse_time_control(time_control)
    prev_clock = {chess.WHITE: base, chess.BLACK: base}   # clock before each side's move

    rows = []
    board = game.board()
    for ply, node in enumerate(game.mainline(), start=1):
        move = node.move
        mover = board.turn
        fen_before = board.fen()          # the position the player was looking at
        san = board.san(move)

        clock_after = node.clock()        # reads the [%clk ...] comment, in seconds (or None)
        time_spent = None
        if clock_after is not None and prev_clock[mover] is not None:
            # time used = clock before - clock after + increment you got back
            time_spent = round(max(prev_clock[mover] - clock_after + inc, 0.0), 1)
            prev_clock[mover] = clock_after

        rows.append((game_id, ply, "white" if mover == chess.WHITE else "black",
                     san, move.uci(), fen_before, clock_after, time_spent))
        board.push(move)
    return rows, game.headers


def store_game(conn, username: str, g: dict) -> bool:
    """Insert one game + its moves. Returns True if it was new."""
    if g.get("rules") != "chess" or "pgn" not in g:   # skip variants like Chess960 / bughouse
        return False
    game_id = g["url"]
    if conn.execute("SELECT 1 FROM games WHERE id = ?", (game_id,)).fetchone():
        return False                                   # already stored

    is_white = g["white"]["username"].lower() == username.lower()
    me, opp = (g["white"], g["black"]) if is_white else (g["black"], g["white"])

    moves, headers = extract_moves(game_id, g["pgn"], g.get("time_control"))
    opening = headers.get("ECOUrl", "").rsplit("/", 1)[-1].replace("-", " ") or None

    conn.execute(
        "INSERT INTO games VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (game_id, username, g.get("end_time"), g.get("time_class"), g.get("time_control"),
         int(g.get("rated", False)), "white" if is_white else "black",
         me.get("rating"), opp.get("rating"), my_result(me), me["result"],
         headers.get("ECO"), opening, g["pgn"]),
    )
    conn.executemany(
        "INSERT INTO moves (game_id, ply, color, san, uci, fen_before, clock_after, time_spent) "
        "VALUES (?,?,?,?,?,?,?,?)", moves)
    return True


def main(username: str):
    conn = connect()
    archives = get_json(f"https://api.chess.com/pub/player/{username.lower()}/games/archives")["archives"]
    print(f"Found {len(archives)} months of games for {username}")

    total_new = 0
    for i, month_url in enumerate(archives, start=1):
        games = get_json(month_url)["games"]
        new = sum(store_game(conn, username, g) for g in games)
        conn.commit()                                  # save after every month
        total_new += new
        print(f"[{i}/{len(archives)}] {month_url[-7:]}: {len(games)} games, {new} new")
        time.sleep(0.5)                                # be polite to Chess.com's servers

    n_games = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    n_moves = conn.execute("SELECT COUNT(*) FROM moves").fetchone()[0]
    print(f"\nDone. Added {total_new} new games. Database now has {n_games} games, {n_moves} moves.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "Kaustubh1409")
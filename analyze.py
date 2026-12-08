"""Grades every move with Stockfish and labels blunders / mistakes / inaccuracies.

Run:   python analyze.py            (all un-analysed games)
       python analyze.py 5          (only 5 games, for a quick test)
Safe to stop any time with Ctrl+C; re-running continues where it left off.
"""
import math
import sys
import time
from pathlib import Path

import chess
import chess.engine

from db import connect

ENGINE_PATH = Path(__file__).resolve().parent / "engine" / "stockfish.exe"
THINK_TIME = 0.05        # seconds per position. Higher = more accurate but slower.
MATE = 10000             # we treat "mate in N" as +/-10000 centipawns

NEW_COLUMNS = {
    "eval_before": "INTEGER",   # Stockfish score BEFORE the move (centipawns, from White's side)
    "eval_after":  "INTEGER",   # score AFTER the move
    "best_move":   "TEXT",      # what Stockfish would have played instead
    "win_drop":    "REAL",      # how many win-% points the mover threw away with this move
    "label":       "TEXT",      # 'blunder' / 'mistake' / 'inaccuracy' / NULL
}


def add_columns(conn):
    """Add the analysis columns to the moves table (only the first time)."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(moves)")}
    for name, kind in NEW_COLUMNS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE moves ADD COLUMN {name} {kind}")
    conn.commit()


def win_percent(cp: int) -> float:
    """Turn a centipawn score into a 'chance of winning' (0-100) for White.
    Same S-curve Lichess uses: +100cp is ~59%, +300cp ~75%, +1000cp ~98%."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def label_for(drop: float):
    """Lichess-style thresholds, in win-% points lost."""
    if drop >= 15:
        return "blunder"
    if drop >= 10:
        return "mistake"
    if drop >= 5:
        return "inaccuracy"
    return None


def evaluate(engine, board: chess.Board):
    """Return (score in centipawns from White's side, best move) for one position."""
    if board.is_checkmate():                       # side to move has been mated
        return (-MATE if board.turn == chess.WHITE else MATE), None
    if board.is_game_over():                       # stalemate, insufficient material...
        return 0, None
    info = engine.analyse(board, chess.engine.Limit(time=THINK_TIME))
    cp = info["score"].white().score(mate_score=MATE)
    pv = info.get("pv")
    return cp, (pv[0].uci() if pv else None)


def analyze_game(conn, engine, game_id: str):
    moves = conn.execute(
        "SELECT ply, color, uci, fen_before FROM moves WHERE game_id = ? ORDER BY ply", (game_id,)
    ).fetchall()
    if not moves:
        return 0

    # Evaluate every position once: before move 1, before move 2, ..., and the final position.
    # Then 'eval_after' of move N is simply 'eval_before' of move N+1.
    evals, bests = [], []
    for _, _, _, fen in moves:
        cp, best = evaluate(engine, chess.Board(fen))
        evals.append(cp)
        bests.append(best)
    final = chess.Board(moves[-1][3])
    final.push_uci(moves[-1][2])
    evals.append(evaluate(engine, final)[0])

    updates = []
    for i, (ply, color, _, _) in enumerate(moves):
        before, after = evals[i], evals[i + 1]
        wp_before, wp_after = win_percent(before), win_percent(after)
        # A drop for White means win% went DOWN; for Black it means White's win% went UP.
        drop = (wp_before - wp_after) if color == "white" else (wp_after - wp_before)
        drop = round(max(drop, 0.0), 1)
        updates.append((before, after, bests[i], drop, label_for(drop), game_id, ply))

    conn.executemany(
        "UPDATE moves SET eval_before=?, eval_after=?, best_move=?, win_drop=?, label=? "
        "WHERE game_id=? AND ply=?", updates)
    conn.commit()
    return len(moves)


def start_engine():
    # timeout=60: give each position up to a minute before giving up (laptop hiccups, sleep...)
    engine = chess.engine.SimpleEngine.popen_uci(str(ENGINE_PATH), timeout=60)
    engine.configure({"Threads": 2, "Hash": 64})    # 2 of your 4 threads -> laptop stays usable
    return engine


def main(limit=None):
    conn = connect()
    add_columns(conn)
    todo = [r[0] for r in conn.execute(
        "SELECT id FROM games "
        "WHERE id IN (SELECT game_id FROM moves WHERE eval_before IS NULL) "
        "ORDER BY played_at DESC")]
    if limit:
        todo = todo[:limit]
    print(f"{len(todo)} games to analyse")

    engine = start_engine()
    start, done_moves, skipped = time.time(), 0, 0
    try:
        for i, game_id in enumerate(todo, start=1):
            try:
                done_moves += analyze_game(conn, engine, game_id)
            except (chess.engine.EngineError, TimeoutError) as e:
                # Stockfish got stuck or crashed: restart it, skip this game (next run retries it)
                skipped += 1
                print(f"\nEngine hiccup ({type(e).__name__}) on a game - restarting engine, moving on")
                try:
                    engine.close()
                except Exception:
                    pass
                engine = start_engine()
                continue
            elapsed = time.time() - start
            eta_min = elapsed / i * (len(todo) - i) / 60
            print(f"[{i}/{len(todo)}] {done_moves} moves graded | ~{eta_min:.0f} min left", end="\r")
    except KeyboardInterrupt:
        print("\nStopped. Progress is saved; run again to continue.")
    finally:
        try:
            engine.quit()
        except Exception:
            pass

    if skipped:
        print(f"\n{skipped} games skipped due to engine hiccups - just run again to retry them.")
    counts = conn.execute(
        "SELECT label, COUNT(*) FROM moves WHERE label IS NOT NULL GROUP BY label").fetchall()
    print("\nLabels so far:", dict(counts))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
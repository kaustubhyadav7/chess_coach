"""The insight engine: turns raw games + graded moves into findings about YOU as a player.

Kept separate from the dashboard on purpose: later the web backend (Phase 4) can reuse
the exact same functions for any username.
"""
import sqlite3

import chess
import numpy as np
import pandas as pd

from db import DB_PATH

IST = pd.Timedelta(hours=5, minutes=30)
WINNING = 300            # +3 pawns (~75% win chance) = "clearly winning"
PIECE_VALUE = {"q": 9, "r": 5, "b": 3, "n": 3}
PIECE_NAME = {"P": "Pawn", "N": "Knight", "B": "Bishop", "R": "Rook", "Q": "Queen", "K": "King"}
SESSION_GAP_MIN = 40     # games less than 40 min apart belong to the same sitting


# ======================================================================
# Loading + derived columns
# ======================================================================
def _piece_at(fen: str, square: str) -> str:
    """Which piece stands on e.g. 'e2' in a FEN, without building a whole board (fast)."""
    rows = fen.split(" ", 1)[0].split("/")
    file, rank = ord(square[0]) - 97, int(square[1])
    col = 0
    for ch in rows[8 - rank]:
        if ch.isdigit():
            col += int(ch)
        else:
            if col == file:
                return ch
            col += 1
    return ""


def _nonpawn_material(fen: str) -> int:
    board = fen.split(" ", 1)[0].lower()
    return sum(PIECE_VALUE.get(ch, 0) for ch in board)


def load(path=DB_PATH):
    conn = sqlite3.connect(path)
    games = pd.read_sql("SELECT * FROM games", conn)
    moves = pd.read_sql(
        """SELECT m.*, g.my_color, g.result, g.time_class, g.time_control, g.played_at
           FROM moves m JOIN games g ON g.id = m.game_id
           ORDER BY m.game_id, m.ply""", conn)
    conn.close()

    # ---- games ----
    games["date"] = pd.to_datetime(games["played_at"], unit="s") + IST
    games["hour"] = games["date"].dt.hour
    games["weekday"] = games["date"].dt.day_name()
    games["score"] = games["result"].map({"win": 1.0, "draw": 0.5, "loss": 0.0})
    games["rating_gap"] = games["opp_rating"] - games["my_rating"]
    games["expected"] = 1 / (1 + 10 ** (games["rating_gap"] / 400))   # Elo formula
    games = _add_sessions(games)

    # ---- moves ----
    moves["mine"] = moves["color"] == moves["my_color"]
    moves["move_no"] = (moves["ply"] + 1) // 2
    sign = np.where(moves["my_color"] == "white", 1, -1)
    moves["my_eval_before"] = moves["eval_before"] * sign      # + = good for ME
    moves["my_eval_after"] = moves["eval_after"] * sign
    moves["graded"] = moves["eval_before"].notna()

    inc = moves["time_control"].str.split("+").str[1].astype(float).fillna(0)
    moves["clock_before"] = moves["clock_after"] + moves["time_spent"] - inc
    # Opponent's clock when I'm about to move = clock after THEIR previous move
    moves["opp_clock"] = moves.groupby("game_id")["clock_after"].shift(1)
    moves["clock_edge"] = moves["clock_before"] - moves["opp_clock"]   # + = I have more time

    moves["piece"] = [_piece_at(f, u[:2]).upper() for f, u in zip(moves["fen_before"], moves["uci"])]
    material = moves["fen_before"].map(_nonpawn_material)
    moves["phase"] = np.select(
        [material <= 26, moves["move_no"] <= 10], ["Endgame", "Opening"], default="Middlegame")

    # The opponent's NEXT move row tells us what they could do after my move
    nxt = moves.groupby("game_id")
    moves["next_label"] = nxt["label"].shift(-1)
    moves["next_best"] = nxt["best_move"].shift(-1)
    moves["next_fen"] = nxt["fen_before"].shift(-1)
    moves["prev_label"] = nxt["label"].shift(1)
    return games, moves


def _add_sessions(games):
    g = games.sort_values("played_at").copy()
    gap = g["played_at"].diff().fillna(1e9) / 60
    g["session"] = (gap > SESSION_GAP_MIN).cumsum()
    g["game_in_session"] = g.groupby("session").cumcount() + 1
    # How many losses in a row right before this game (within the same sitting)
    streaks, prev_session, run = [], None, 0
    for s, r in zip(g["session"], g["result"]):
        if s != prev_session:
            run, prev_session = 0, s
        streaks.append(run)
        run = run + 1 if r == "loss" else 0
    g["losses_before"] = streaks
    g["prev_result"] = g.groupby("session")["result"].shift(1).fillna("first game")
    return g.sort_values("played_at", ascending=False)


def diff_test(a, b):
    """Is group a's average score really different from group b's, or could it be luck?
    Returns (difference in points, z). |z| >= 2 means roughly 'less than a 5% chance this is luck'."""
    a, b = pd.Series(a).dropna(), pd.Series(b).dropna()
    if len(a) < 2 or len(b) < 2:
        return None, 0.0
    diff = (a.mean() - b.mean()) * 100
    se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)) * 100
    return round(diff, 1), (round(diff / se, 2) if se > 0 else 0.0)


def pct(x):
    return round(float(x) * 100, 1) if pd.notna(x) else None


def is_blunder(s):
    return (s == "blunder").mean() * 100


# ======================================================================
# 1. Overview
# ======================================================================
def overview(g, m):
    mine = m[m["mine"] & m["graded"]]
    return {
        "games": len(g),
        "graded_games": mine["game_id"].nunique(),
        "score": pct(g["score"].mean()),
        "win": pct((g["result"] == "win").mean()),
        "rating": int(g.iloc[0]["my_rating"]) if len(g) else None,
        "peak": int(g["my_rating"].max()) if len(g) else None,
        "blunders_per_100": round(is_blunder(mine["label"]), 1) if len(mine) else None,
        "avg_loss": round(mine["win_drop"].mean(), 2) if len(mine) else None,   # win% lost per move
    }


# ======================================================================
# 2. Tilt: does losing make you play worse?
# ======================================================================
def tilt(g, m):
    mine = m[m["mine"] & m["graded"]]
    per_game_blunders = mine.groupby("game_id")["label"].apply(is_blunder).rename("blunder_pct")
    gg = g.join(per_game_blunders, on="id")

    streak = gg.assign(after=gg["losses_before"].clip(upper=3).map(
        {0: "Not after a loss", 1: "After 1 loss", 2: "After 2 losses", 3: "After 3+ losses"}))
    by_streak = (streak.groupby("after").agg(games=("id", "size"), score=("score", "mean"),
                                             blunder_pct=("blunder_pct", "mean"))
                 .reindex(["Not after a loss", "After 1 loss", "After 2 losses", "After 3+ losses"])
                 .dropna(subset=["games"]).reset_index())
    by_streak["score"] = (by_streak["score"] * 100).round(1)

    idx = gg.assign(nth=gg["game_in_session"].clip(upper=8).astype(str).replace("8", "8+"))
    by_index = (idx.groupby("nth").agg(games=("id", "size"), score=("score", "mean"),
                                        blunder_pct=("blunder_pct", "mean")).reset_index())
    by_index["order"] = by_index["nth"].str.replace("+", "").astype(int)
    by_index = by_index.sort_values("order").drop(columns="order")
    by_index["score"] = (by_index["score"] * 100).round(1)

    # Verdicts. A drop only becomes a RULE if it's big (8+ points) AND unlikely to be luck (z <= -2).
    # Big drops that could still be luck become an "early warning" instead.
    base = by_streak.iloc[0]["score"] if len(by_streak) else None
    overall = round(gg["score"].mean() * 100, 1)
    fresh = gg[gg["losses_before"] == 0]["score"]
    stop_after, weak_signal = None, None
    for k, label in [(1, "1 loss"), (2, "2 losses"), (3, "3+ losses")]:
        grp = gg[gg["losses_before"] >= k]["score"]          # k OR MORE losses in a row
        diff, z = diff_test(grp, fresh)
        if diff is None or diff > -8:
            continue
        if z <= -2 and len(grp) >= 15:
            stop_after = label
            break
        if weak_signal is None and len(grp) >= 5:
            weak_signal = (f"After {label}", round(grp.mean() * 100, 1), len(grp))

    fatigue_at = None   # first N where games N, N+1, ... score clearly (and provably) below games 1..N-1
    for n in range(3, 9):
        later, earlier = gg[gg["game_in_session"] >= n]["score"], gg[gg["game_in_session"] < n]["score"]
        diff, z = diff_test(later, earlier)
        if diff is not None and diff <= -8 and z <= -2 and len(later) >= 30:
            fatigue_at = n
            break
    sessions = gg.groupby("session").size()
    return {"by_streak": by_streak, "by_index": by_index, "baseline": base, "overall": overall,
            "stop_after": stop_after, "fatigue_at": fatigue_at, "weak_signal": weak_signal, "avg_session": round(sessions.mean(), 1),
            "longest_session": int(sessions.max()) if len(sessions) else 0}


# ======================================================================
# 3. Thrown wins and comebacks
# ======================================================================
SUSTAIN = 3   # a position only counts as "clearly winning" if it stays +3 for 3 of your moves in a row


def _first_run(values, test, k=SUSTAIN):
    """Index where `test` first holds for k consecutive values, else None."""
    run = 0
    for i, v in enumerate(values):
        run = run + 1 if test(v) else 0
        if run == k:
            return i - k + 1
    return None


def swings(g, m):
    """Games where you were clearly winning (or lost) for a sustained stretch, and what happened."""
    mine = m[m["mine"] & m["graded"]].sort_values(["game_id", "ply"])
    win_start, lose_start = {}, {}
    for gid, gm in mine.groupby("game_id"):
        ev = gm["my_eval_before"].tolist()
        i = _first_run(ev, lambda v: v >= WINNING)
        if i is not None:
            win_start[gid] = gm.iloc[i]["ply"]
        j = _first_run(ev, lambda v: v <= -WINNING)
        if j is not None:
            lose_start[gid] = True
    graded = g[g["id"].isin(mine["game_id"].unique())]

    had_win = graded[graded["id"].isin(win_start)]
    thrown = had_win[had_win["result"] != "win"]
    was_lost = graded[graded["id"].isin(lose_start)]
    saved = was_lost[was_lost["result"] != "loss"]

    # For each thrown game: the single biggest mistake AFTER you became clearly winning
    rows = []
    for _, game in thrown.iterrows():
        gm = mine[(mine["game_id"] == game["id"]) & (mine["ply"] >= win_start[game["id"]])]
        worst = gm.loc[gm["win_drop"].idxmax()]
        rows.append({"date": game["date"].date(), "result": game["result"],
                     "how": game["result_reason"], "move": int(worst["move_no"]),
                     "you played": worst["san"], "engine wanted": worst["best_move"],
                     "win% thrown": worst["win_drop"], "phase": worst["phase"],
                     "clock left (s)": worst["clock_before"], "link": game["id"]})
    collapse = pd.DataFrame(rows)
    return {
        "graded_games": len(graded),
        "winning_games": len(had_win), "thrown": len(thrown),
        "conversion": pct(1 - len(thrown) / len(had_win)) if len(had_win) else None,
        "lost_games": len(was_lost), "saved": len(saved),
        "save_rate": pct(len(saved) / len(was_lost)) if len(was_lost) else None,
        "collapse": collapse.sort_values("date", ascending=False) if len(collapse) else collapse,
    }


# ======================================================================
# 4. Blunders: what kind, with which piece, and missed punishments
# ======================================================================
def blunders(m):
    mine = m[m["mine"] & m["graded"]]
    bl = mine[mine["label"] == "blunder"].copy()

    def kind(r):
        """Name the blunder by looking at the opponent's best reply (and what I could have done)."""
        if r["my_eval_after"] <= -9000:
            return "Walked into a mate"
        if r["my_eval_before"] >= 9000 and r["my_eval_after"] < 9000:
            return "Missed a forced mate"
        if isinstance(r["best_move"], str):              # did I skip a free piece?
            mine_target = _piece_at(r["fen_before"], r["best_move"][2:4])
            if mine_target and PIECE_VALUE.get(mine_target.lower(), 0) >= 3 and r["uci"] != r["best_move"]:
                return "Missed a chance to win material"
        if not (isinstance(r["next_best"], str) and isinstance(r["next_fen"], str)):
            return "Deeper tactic / bad plan"
        target = _piece_at(r["next_fen"], r["next_best"][2:4])
        if target and target.upper() != "K":
            return f"Left your {PIECE_NAME[target.upper()]} to be taken"
        board = chess.Board(r["next_fen"])
        reply = chess.Move.from_uci(r["next_best"])
        if board.gives_check(reply):
            return "Allowed a check that wins something"
        board.push(reply)
        attacker = board.piece_at(reply.to_square)
        if attacker:
            hit = [board.piece_at(sq) for sq in board.attacks(reply.to_square)]
            big = [p for p in hit if p and p.color != attacker.color
                   and (p.piece_type == chess.KING or PIECE_VALUE.get(p.symbol().lower(), 0) >= 3)]
            if len(big) >= 2:
                return "Allowed a fork"
        return "Deeper tactic / bad plan"

    if len(bl):
        bl["kind"] = bl.apply(kind, axis=1)
        bl["piece_name"] = bl["piece"].map(PIECE_NAME)
    kinds = bl["kind"].value_counts().reset_index() if len(bl) else pd.DataFrame(columns=["kind", "count"])
    kinds.columns = ["kind", "count"]

    # Which piece, normalised by how often you move it
    by_piece = (mine.assign(piece_name=mine["piece"].map(PIECE_NAME)).groupby("piece_name")
                .agg(moves=("label", "size"), blunder_pct=("label", is_blunder)).reset_index()
                .sort_values("blunder_pct", ascending=False))

    by_phase = (mine.groupby("phase").agg(moves=("label", "size"), blunder_pct=("label", is_blunder),
                                         avg_loss=("win_drop", "mean"))
                .reindex(["Opening", "Middlegame", "Endgame"]).dropna().reset_index())

    # Opponent blundered right before my move: did I punish it?
    chances = mine[mine["prev_label"] == "blunder"]
    missed = chances[chances["win_drop"] >= 10]
    return {"kinds": kinds, "by_piece": by_piece, "by_phase": by_phase,
            "opp_blunders": len(chances), "missed": len(missed),
            "missed_pct": pct(len(missed) / len(chances)) if len(chances) else None,
            "total": len(bl)}


# ======================================================================
# 5. Clock: how you spend your time
# ======================================================================
def clock(g, m):
    mine = m[m["mine"] & m["graded"] & m["time_spent"].notna()]
    spent = pd.cut(mine["time_spent"], [-1, 2, 5, 10, 20, 1e9],
                   labels=["<2s", "2–5s", "5–10s", "10–20s", "20s+"])
    by_spent = (mine.assign(spent=spent).groupby("spent", observed=True)
                .agg(moves=("label", "size"), blunder_pct=("label", is_blunder)).reset_index())

    left = pd.cut(mine["clock_before"], [-1, 10, 30, 60, 120, 300, 1e9],
                  labels=["<10s", "10–30s", "30–60s", "1–2 min", "2–5 min", "5+ min"])
    by_left = (mine.assign(left=left).groupby("left", observed=True)
               .agg(moves=("label", "size"), blunder_pct=("label", is_blunder)).reset_index())

    edge = pd.cut(mine["clock_edge"], [-1e9, -60, -15, 15, 60, 1e9],
                  labels=["Way behind (60s+)", "Behind", "Level", "Ahead", "Way ahead (60s+)"])
    by_edge = (mine.assign(edge=edge).groupby("edge", observed=True)
               .agg(moves=("label", "size"), blunder_pct=("label", is_blunder)).reset_index())

    # Average seconds per move by move number: you vs your opponents
    timed = m[m["time_spent"].notna() & (m["move_no"] <= 40)]
    curve = (timed.groupby(["move_no", "mine"])["time_spent"].mean().reset_index()
             .assign(who=lambda d: np.where(d["mine"], "You", "Opponents")))

    losses = g[g["result"] == "loss"]
    timeout_share = pct((losses["result_reason"] == "timeout").mean()) if len(losses) else None
    fast_bl = mine[(mine["label"] == "blunder")]
    return {"by_spent": by_spent, "by_left": by_left, "by_edge": by_edge, "curve": curve,
            "timeout_share": timeout_share,
            "median_time_on_blunders": round(fast_bl["time_spent"].median(), 1) if len(fast_bl) else None,
            "median_time_overall": round(mine["time_spent"].median(), 1) if len(mine) else None}


# ======================================================================
# 6. Your hunches, tested
# ======================================================================
def _verdict(ok, n, min_n=30):
    if n < min_n:
        return "🤷 Not enough games yet"
    return "✅ Confirmed" if ok else "❌ Busted"


def hunches(g, m):
    mine = m[m["mine"] & m["graded"]]
    out = []

    w, b = g[g["my_color"] == "white"], g[g["my_color"] == "black"]
    out.append({"hunch": "I play better as Black",
                "verdict": _verdict(b["score"].mean() > w["score"].mean() + 0.03, min(len(w), len(b))),
                "evidence": f"Score as Black {pct(b['score'].mean())}% vs White {pct(w['score'].mean())}% "
                            f"({len(b)} vs {len(w)} games)"})

    ph = mine.groupby("phase")["win_drop"].mean()
    if {"Endgame", "Middlegame"} <= set(ph.index):
        n_end = (mine["phase"] == "Endgame").sum()
        out.append({"hunch": "I'm strong in endgames",
                    "verdict": _verdict(ph["Endgame"] < ph["Middlegame"], n_end, 200),
                    "evidence": f"You lose {ph['Endgame']:.1f} win% per endgame move vs "
                                f"{ph['Middlegame']:.1f} in the middlegame (lower = better)"})

    sw = swings(g, m)
    if sw["save_rate"] is not None:
        out.append({"hunch": "I'm a crisis player (I fight back from bad positions)",
                    "verdict": _verdict(sw["save_rate"] >= 25, sw["lost_games"]),
                    "evidence": f"From clearly lost positions (−3 or worse for 3+ moves) you saved {sw['saved']} of "
                                f"{sw['lost_games']} games ({sw['save_rate']}%)"})

    early_q = (mine[(mine["piece"] == "Q") & (mine["move_no"] <= 12)]
               .groupby("game_id").size().reindex(g["id"]).fillna(0))
    gq = g.assign(early_q=early_q.values)
    heavy, light = gq[gq["early_q"] >= 3], gq[gq["early_q"] < 3]
    out.append({"hunch": "I overextend my queen early",
                "verdict": _verdict(heavy["score"].mean() < light["score"].mean() - 0.05, len(heavy), 20),
                "evidence": f"In {len(heavy)} games you moved your queen 3+ times before move 12; "
                            f"score {pct(heavy['score'].mean())}% vs {pct(light['score'].mean())}% otherwise"})

    ck = clock(g, m)
    if ck["timeout_share"] is not None:
        out.append({"hunch": "Clock management costs me games",
                    "verdict": _verdict(ck["timeout_share"] >= 20, (g["result"] == "loss").sum()),
                    "evidence": f"{ck['timeout_share']}% of your losses are on time"})
    return pd.DataFrame(out)


# ======================================================================
# 7. Openings: bad position out of the opening, or lost later?
# ======================================================================
def openings(g, m, min_games=8):
    mine = m[m["mine"] & m["graded"]]
    at12 = (mine[mine["move_no"].between(11, 13)].groupby("game_id")["my_eval_before"].mean()
            .clip(-1000, 1000))
    gg = g.join(at12.rename("eval12"), on="id")
    ops = (gg.groupby(["my_color", "opening"])
           .agg(games=("id", "size"), score=("score", "mean"), eval12=("eval12", "mean"))
           .reset_index())
    ops = ops[ops["games"] >= min_games].copy()
    ops["score"] = (ops["score"] * 100).round(0)
    ops["eval12"] = (ops["eval12"] / 100).round(2)

    def diagnose(r):
        if pd.isna(r["eval12"]):
            return ""
        if r["eval12"] <= -0.7:
            return "Opening itself goes wrong: study the theory"
        if r["eval12"] >= 0.3 and r["score"] < 50:
            return "Good positions, but you lose them later"
        if r["score"] >= 55:
            return "Keep playing it"
        return "Fine"
    ops["diagnosis"] = ops.apply(diagnose, axis=1)
    return ops.sort_values("score")


# ======================================================================
# 8. When and against whom you play best
# ======================================================================
def when(g):
    slot = pd.cut(g["hour"], [-1, 5, 11, 16, 20, 23],
                  labels=["Late night (12–6am)", "Morning (6–12)", "Afternoon (12–5pm)",
                          "Evening (5–9pm)", "Night (9pm–12)"])
    by_slot = (g.assign(slot=slot).groupby("slot", observed=True)
               .agg(games=("id", "size"), score=("score", "mean")).reset_index())
    by_slot["score"] = (by_slot["score"] * 100).round(1)
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    by_day = (g.groupby("weekday").agg(games=("id", "size"), score=("score", "mean"))
              .reindex(days).dropna().reset_index())
    by_day["score"] = (by_day["score"] * 100).round(1)
    return {"by_slot": by_slot, "by_day": by_day}


def vs_rating(g):
    gap = pd.cut(g["rating_gap"], [-1e9, -150, -50, 50, 150, 1e9],
                 labels=["Much weaker (150+ below)", "Weaker", "Similar (±50)", "Stronger",
                         "Much stronger (150+ above)"])
    t = (g.assign(gap=gap).groupby("gap", observed=True)
         .agg(games=("id", "size"), actual=("score", "mean"), expected=("expected", "mean"))
         .reset_index())
    t["actual"] = (t["actual"] * 100).round(1)
    t["expected"] = (t["expected"] * 100).round(1)
    t["vs expectation"] = (t["actual"] - t["expected"]).round(1)
    return t

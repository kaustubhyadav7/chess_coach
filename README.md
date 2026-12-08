# ♟️ Chess Coach

Chess.com tells you what went wrong in one game. I wanted to know what goes wrong **across all of them**.

So I pulled every game I've played on Chess.com, had Stockfish grade all ~100,000 moves, and wrote an analysis layer that looks for patterns no single-game review can show: where my wins slip away, whether I tilt, how I use my clock, and whether the things I *believe* about my chess are actually true.

![Report: conversion](docs/report-conversion.png)

## What it found (my 1,494 rapid games)

- **I win positions, not games.** I hold a clearly winning position (+3 for 3+ moves) in 58% of games but convert only 65% of them, usually by getting checkmated with 5+ minutes still on my clock.
- **It's not the opening or the clock.** I'm +1.6 on average by move 12, and only 7% of my losses are on time.
- **Free points left on the board.** 39% of my opponents' blunders go unpunished.
- **Myths busted.** I was sure I play better as Black. I score 56% as White vs 50% as Black.
- **Myths confirmed.** I really am better in endgames (half the win% lost per move compared to the middlegame) and I do fight back from lost positions (30% saved).

| Blunders | Tilt & clock | Hunches tested |
|---|---|---|
| ![](docs/report-blunders.png) | ![](docs/report-tilt-clock.png) | ![](docs/report-hunches.png) |

## How it works

```mermaid
flowchart LR
    A[Chess.com public API] -->|fetch_games.py| B[(SQLite: games + moves)]
    B -->|analyze.py + Stockfish 19| B
    B -->|insights.py| C[Findings]
    C --> D[dashboard.py<br/>Streamlit]
    C --> E[report.py<br/>HTML / PDF report]
```

1. **`fetch_games.py`** downloads every month of games from the Chess.com API, replays each PGN with `python-chess`, and stores one row per game and one row per move (position, clock, time spent).
2. **`analyze.py`** asks Stockfish for an evaluation of every position, converts it to a **win probability** (same curve Lichess uses), and labels moves as inaccuracy / mistake / blunder by how much winning chance they threw away.
3. **`insights.py`** is the brain: tilt, conversion, blunder types, clock profile, openings, and "hunches" checked against the data. It's kept separate from the UI so a future web backend can reuse it unchanged.
4. **`dashboard.py`** (Streamlit) to explore, **`report.py`** to generate a designed, shareable report.

## Decisions worth explaining

- **Two tables, not one.** Game info lives in `games`, each move in `moves` with a `game_id` link, so a rating isn't copied 80 times per game.
- **Win %, not raw centipawns.** Dropping from +10 to +7 doesn't matter; +1 to −2 does. The S-curve captures that.
- **Safe to stop, safe to re-run.** Grading 100k positions took ~1.5 h on my laptop. Every game is committed as soon as it's graded, Stockfish is restarted automatically if it hangs, and re-running only processes what's new.
- **Don't trust small samples.** A tilt or fatigue "rule" is only reported if the drop is big *and* statistically solid (Welch-style z ≥ 2). Every bar shows its `n`; small samples are greyed out.
- **"Clearly winning" has to last.** At club level evals swing every move, so a position only counts as winning if it stays +3 for 3 of my moves in a row.

## Run it on your own games

```bash
git clone https://github.com/kaustubhyadav7/chess-coach.git
cd chess-coach
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Download Stockfish from [stockfishchess.org](https://stockfishchess.org/download/) and save the binary as `engine/stockfish.exe` (or edit `ENGINE_PATH` in `analyze.py`). Then:

```bash
python fetch_games.py <your_chesscom_username>
python analyze.py            # slow the first time; Ctrl+C is safe, re-run to continue
streamlit run dashboard.py   # explore
python report.py             # writes report.html -> open in Chrome -> Print -> Save as PDF
```

## Limitations

- Stockfish gets 0.05 s per position: plenty for catching club-level blunders, but some labels will be wrong.
- Game phases are approximate (move number + material left).
- Around move 12 a positive eval at my level mostly means my opponents erred early, not that my opening theory is deep.

## Roadmap

- [x] **Phase 1:** data pipeline, Stockfish grading, insight engine, dashboard, report
- [ ] **Phase 2:** ML model that predicts when *I* am about to blunder (position + clock features)
- [ ] **Phase 3:** a neural net that plays like me, trained on players at my rating, then fine-tuned on my games
- [ ] **Phase 4:** FastAPI + React web app that works for any Chess.com username, with an LLM coach that explains mistakes

---

Built with Python, python-chess, Stockfish 19, SQLite, pandas, Plotly and Streamlit.

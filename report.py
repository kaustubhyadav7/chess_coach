"""Builds a designed, shareable chess report as one HTML file (print it to PDF from Chrome).

Run:   python report.py                 (your most-played time control)
       python report.py blitz           (a specific one)
Output: report.html in this folder. Open it in Chrome -> Ctrl+P -> Save as PDF
        (tick "Background graphics" under More settings).
"""
import html
import sys
from datetime import datetime
from pathlib import Path

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

import insights as ins

OUT = Path(__file__).resolve().parent / "report.html"
USERNAME = "Kaustubh1409"
NAME = "Kaustubh"

# Colour roles (dark mode, validated palette). Text never wears a series colour.
C = {
    "surface": "#191919", "card": "#222222", "line": "#333333",
    "text": "#efefef", "muted": "#9c9c9c",
    "you": "#338ced", "opp": "#e76624",
    "good": "#0aac23", "warn": "#fbb315", "bad": "#dc3c3d", "neutral": "#5a5a5a",
}


# ---------------------------------------------------------------- chart helpers
def _style(fig, height=320, y_title="", x_title=""):
    fig.update_layout(
        height=height, margin=dict(l=50, r=20, t=20, b=50),
        paper_bgcolor=C["card"], plot_bgcolor=C["card"],
        font=dict(family="Inter, Segoe UI, sans-serif", color=C["muted"], size=13),
        hoverlabel=dict(bgcolor="#2c2c2c", font_color=C["text"], bordercolor=C["line"]),
        legend=dict(orientation="h", y=1.12, x=0, font=dict(color=C["text"])),
        bargap=0.35,
    )
    fig.update_xaxes(title=x_title, showgrid=False, linecolor=C["line"], tickfont=dict(color=C["muted"]))
    fig.update_yaxes(title=y_title, gridcolor=C["line"], zeroline=False, tickfont=dict(color=C["muted"]))
    return fig


def _div(fig):
    return fig.to_html(full_html=False, include_plotlyjs=False,
                       config={"displayModeBar": False, "responsive": True})


def bars(x, y, y_title, highlight=None, n=None, unit="games", min_n=30, fmt="{:.1f}", height=320, colors=None):
    """Single-series bar chart.
    highlight = index of the bar the text talks about (red).
    n         = sample size behind each bar; bars below min_n turn grey (too few to trust)."""
    x, y = [str(v) for v in x], list(y)
    small = [n is not None and k < min_n for k in (n if n is not None else [0] * len(x))]
    if colors is None:
        colors = [C["bad"] if i == highlight else C["you"] for i in range(len(x))]
    colors = [C["neutral"] if small[i] else c for i, c in enumerate(colors)]   # small samples always grey
    ticks = x if n is None else [f"{lab}<br><span style='font-size:11px'>n={k:,}</span>" for lab, k in zip(x, n)]
    fig = go.Figure(go.Bar(
        x=ticks, y=y, marker=dict(color=colors, cornerradius=4),
        text=[fmt.format(v) for v in y], textposition="outside",
        textfont=dict(color=C["text"]), cliponaxis=False,
        hovertemplate="%{x}: %{y}<extra></extra>"))
    return _div(_style(fig, height, y_title))


SMALL_NOTE = ("<p class='note'>Grey bars rest on too few games (or moves) to trust; treat them as noise. "
              "n = how many games/moves each bar is based on.</p>")


# ---------------------------------------------------------------- html helpers
def pc(v, d=0):
    """Format a percentage that may be missing."""
    return "–" if v is None else f"{v:.{d}f}%"


def esc(x):
    return html.escape(str(x))


def section(kicker, title, body, lead=""):
    lead_html = f'<p class="lead">{lead}</p>' if lead else ""
    return f"""<section><div class="kicker">{esc(kicker)}</div><h2>{title}</h2>{lead_html}{body}</section>"""


def stat(value, label, tone=""):
    return f'<div class="stat {tone}"><div class="v">{value}</div><div class="l">{esc(label)}</div></div>'


def callout(text, tone="warn"):
    icon = {"bad": "▲", "warn": "●", "good": "✔"}[tone]
    return f'<div class="callout {tone}"><span class="ic">{icon}</span><div>{text}</div></div>'


# ---------------------------------------------------------------- the report
def build(time_class=None):
    games_all, moves_all = ins.load()
    if time_class is None:
        time_class = games_all["time_class"].value_counts().idxmax()
    g = games_all[games_all["time_class"] == time_class]
    m = moves_all[moves_all["game_id"].isin(g["id"])]
    mine = m[m["mine"] & m["graded"]]

    ov, t, sw = ins.overview(g, m), ins.tilt(g, m), ins.swings(g, m)
    bl, ck, hz = ins.blunders(m), ins.clock(g, m), ins.hunches(g, m)
    ops, wh, vr = ins.openings(g, m, min_games=15), ins.when(g), ins.vs_rating(g)

    first, last = g["date"].min(), g["date"].max()
    n_moves = len(m[m["graded"]])
    parts = []

    # ---------- Cover
    parts.append(f"""
<header class="cover">
  <div class="brand">♟ CHESS COACH</div>
  <h1>{esc(NAME)}'s Chess Report</h1>
  <p class="sub">{ov['games']:,} {esc(time_class)} games · {n_moves:,} moves graded by Stockfish 19 ·
     {first:%b %Y} – {last:%b %Y}</p>
  <div class="stats">
    {stat(ov['rating'], 'Rating now')}{stat(ov['peak'], 'Peak rating')}
    {stat(f"{ov['score']}%", 'Score (wins + ½ draws)')}{stat(ov['blunders_per_100'], 'Blunders per 100 moves')}
  </div>
</header>""")

    # ---------- One-line verdict (built from the numbers)
    lines = []
    if sw["conversion"] is not None:
        share = sw["winning_games"] / sw["graded_games"] * 100 if sw["graded_games"] else 0
        lines.append(f"You get a clearly winning position in <b>{share:.0f}%</b> of your games, "
                     f"but only convert <b>{sw['conversion']:.0f}%</b> of them.")
    good_openings = ops["eval12"].dropna()
    if len(good_openings) and good_openings.mean() > 0.3:
        lines.append(f"The opening phase isn't the problem: on average you're "
                     f"<b>{good_openings.mean():+.1f} pawns</b> up by move 12.")
    if ck["timeout_share"] is not None and ck["timeout_share"] < 15:
        lines.append(f"Neither is the clock: only <b>{ck['timeout_share']:.0f}%</b> of losses are on time.")
    parts.append(section("THE SHORT VERSION", "Your chess, summed up",
                         "<div class='verdict'>" + " ".join(lines) + "</div>"))

    # ---------- 1. Conversion
    if sw["winning_games"]:
        col = sw["collapse"]
        phase_counts = col["phase"].value_counts().reindex(["Opening", "Middlegame", "Endgame"]).fillna(0)
        how = col["how"].mode()[0] if len(col) else "–"
        med_clock = col["clock left (s)"].median()
        collapse_msg = (f"The most common ending of a thrown win is <b>{esc(how)}</b>. "
                        + ("This is not time trouble: you still had minutes on the clock when it slipped. "
                           if med_clock and med_clock >= 60 else "Most of these slipped in time trouble. ")
                        + "Winning positions need <b>more</b> care, not less.")
        conv_title = ("You win positions, not games" if (sw["conversion"] or 100) < 75
                      else "You convert your chances well")
        body = f"""
<div class="stats">
  {stat(f"{sw['winning_games']:,}", 'games where you were +3 or better for 3+ moves')}
  {stat(f"{sw['thrown']:,}", "of those you didn't win", 'bad')}
  {stat(pc(sw['conversion']), 'conversion rate', 'bad')}
  {stat(f"{col['clock left (s)'].median() / 60:.1f} min", 'median clock left when it slipped')}
</div>
{callout(collapse_msg, 'bad')}
<div class="grid2">
  <div class="card"><h3>Where the win slipped away</h3>
    {bars(phase_counts.index, phase_counts.values, 'Thrown wins', highlight=int(phase_counts.values.argmax()), fmt="{:.0f}")}</div>
  <div class="card"><h3>…and the comebacks</h3>
    <div class="stats tight">{stat(f"{sw['lost_games']:,}", 'games where you were −3 or worse for 3+ moves')}
    {stat(pc(sw['save_rate']), 'saved as a draw or win', 'good')}</div>
    <p class="note">You fight back from bad positions far more often than you let good ones go. Your problem
    isn't nerve; it's switching off once you're ahead.</p></div>
</div>"""
        parts.append(section("CONVERSION", conv_title, body))

    # ---------- 2. Openings
    if len(ops):
        o = ops.sort_values("eval12")
        def short(name, n=40):
            return name if len(name) <= n else name[:17] + "…" + name[-(n - 18):]
        labels = [f"{short(r['opening'])} ({r['my_color'][0].upper()})" for _, r in o.iterrows()]
        fig = go.Figure(go.Bar(
            y=labels, x=o["eval12"], orientation="h",
            marker=dict(color=[C["you"] if v >= 0 else C["bad"] for v in o["eval12"]], cornerradius=4),
            text=[f"{v:+.1f}" for v in o["eval12"]], textposition="outside",
            textfont=dict(color=C["text"]), cliponaxis=False,
            customdata=o[["games", "score"]].values,
            hovertemplate="%{y}<br>Eval @ move 12: %{x:+.2f}<br>Games: %{customdata[0]}"
                          "<br>Score: %{customdata[1]:.0f}%<extra></extra>"))
        chart = _div(_style(fig, 70 + 38 * len(o), x_title="Average engine eval at move 12 (pawns, for you)"))
        rows = "".join(f"<tr><td>{esc(r['opening'])}</td><td>{r['my_color']}</td><td>{r['games']}</td>"
                       f"<td>{r['score']:.0f}%</td><td>{r['eval12']:+.2f}</td><td>{esc(r['diagnosis'])}</td></tr>"
                       for _, r in ops.sort_values("games", ascending=False).head(10).iterrows())
        body = f"""<div class="card">{chart}</div>
<p class="note">Your 10 most-played openings:</p>
<table><tr><th>Opening (as named by Chess.com)</th><th>You</th><th>Games</th><th>Score</th><th>Eval @12</th><th>Diagnosis</th></tr>{rows}</table>"""
        avg12 = ops["eval12"].mean()
        op_title = ("You usually come out of the opening ahead" if avg12 > 0.3
                    else "Your openings need some work" if avg12 < -0.3 else "Your openings are roughly even")
        parts.append(section("OPENINGS", op_title, body,
                             "Eval @12 = Stockfish's average verdict around move 12. Positive (bars pointing "
                             "right) means you were ahead by then. At club level that's mostly opponents' "
                             "early mistakes, not deep theory, but it does show which setups give you "
                             "comfortable games."))

    # ---------- 3. Blunders
    if bl["total"]:
        kinds = bl["kinds"].sort_values("count")
        kfig = go.Figure(go.Bar(y=kinds["kind"], x=kinds["count"], orientation="h",
                                marker=dict(color=C["you"], cornerradius=4), text=kinds["count"],
                                textposition="outside", textfont=dict(color=C["text"]), cliponaxis=False))
        bp = bl["by_piece"]
        top_piece = bp.iloc[0]["piece_name"]
        body = f"""
<div class="stats">
  {stat(pc(bl['missed_pct']), "of your opponents' blunders went unpunished", 'bad')}
  {stat(f"{bl['missed']:,}", 'free chances missed')}
  {stat(esc(top_piece), 'your most error-prone piece', 'warn')}
</div>
{callout(f"Your opponents blundered <b>{bl['opp_blunders']:,}</b> times. In <b>{bl['missed']:,}</b> of those "
         f"you replied with a move that gave the advantage straight back. That's the cheapest rating you can gain.", 'warn')}
<div class="grid2">
  <div class="card"><h3>What kind of blunders</h3>{_div(_style(kfig, 330))}</div>
  <div class="card"><h3>Blunders per 100 moves, by piece moved</h3>
    {bars(bp['piece_name'], bp['blunder_pct'], 'Blunders / 100 moves', highlight=0, n=list(bp['moves']), unit="moves", min_n=300)}</div>
</div>"""
        parts.append(section("BLUNDERS", "Where the points actually go", body))

    # ---------- 4. Tilt
    tl = []
    if t["stop_after"]:
        tl.append(f"After <b>{esc(t['stop_after'])} in a row</b> your score falls well below your normal {t['baseline']:.0f}%.")
    if t["fatigue_at"]:
        tl.append(f"From <b>game {t['fatigue_at']}</b> of a sitting onwards you score far below your {t['overall']:.0f}% average.")
    if t.get("weak_signal"):
        a, sc, n = t["weak_signal"]
        tl.append(f"Early warning sign: <b>{esc(a.lower())}</b> you score {sc:.0f}%, but that's only {n} games, so it's "
                  f"too few to be sure.")
    tone = "bad" if (t["stop_after"] or t["fatigue_at"]) else "warn"
    tilt_call = callout(" ".join(tl), tone) if tl else callout("No reliable tilt: losses and long sittings don't clearly drag your results down. Single bars that dip "
                     "on small samples are usually noise.", "good")
    bs, bi = t["by_streak"], t["by_index"]
    hi_s = next((i for i, a in enumerate(bs["after"]) if t["stop_after"] and a.endswith(t["stop_after"])), None)
    hi_i = next((i for i, n in enumerate(bi["nth"]) if t["fatigue_at"] and int(n.replace("+", "")) >= t["fatigue_at"]), None)
    body = f"""{tilt_call}
<div class="grid2">
  <div class="card"><h3>Score after losing streaks</h3>
    {bars(bs['after'], bs['score'], 'Score %', highlight=hi_s, n=list(bs['games']))}</div>
  <div class="card"><h3>Score by game number in a sitting</h3>
    {bars(bi['nth'], bi['score'], 'Score %', highlight=hi_i, n=list(bi['games']))}</div>
</div>
<p class="note">Red = a drop that is both big and statistically solid (not luck). A "sitting" = games less than {ins.SESSION_GAP_MIN} minutes apart. Your average sitting is
{t['avg_session']} games; your longest was {t['longest_session']}.</p>{SMALL_NOTE}"""
    parts.append(section("TILT & FATIGUE", "When to close the app", body))

    # ---------- 5. Clock
    curve = ck["curve"]
    cfig = go.Figure()
    for who, colr in [("You", C["you"]), ("Opponents", C["opp"])]:
        d = curve[curve["who"] == who]
        cfig.add_trace(go.Scatter(x=d["move_no"], y=d["time_spent"], name=who, mode="lines",
                                  line=dict(color=colr, width=2),
                                  hovertemplate=f"{who}: %{{y:.1f}}s on move %{{x}}<extra></extra>"))
    cfig.update_layout(hovermode="x unified")
    edge = ck["by_edge"]
    body = f"""
{callout(f"Median time on moves that turned out to be blunders: <b>{ck['median_time_on_blunders']}s</b>, vs "
         f"<b>{ck['median_time_overall']}s</b> on a typical move. "
         + ("Your blunders are not rushed; they're miscalculations in hard positions."
            if (ck['median_time_on_blunders'] or 0) >= (ck['median_time_overall'] or 0)
            else "Your blunders are rushed: slow down when the position gets sharp."), 'warn')}
<div class="grid2">
  <div class="card"><h3>Seconds per move: you vs opponents</h3>{_div(_style(cfig, 320, 'Avg seconds', 'Move number'))}</div>
  <div class="card"><h3>Blunders / 100 moves vs clock situation</h3>
    {bars([str(x).replace("Way behind (60s+)", "60s+ behind").replace("Way ahead (60s+)", "60s+ ahead") for x in edge['edge']], edge['blunder_pct'], 'Blunders / 100 moves', highlight=int(edge['blunder_pct'].values.argmax()), n=list(edge['moves']), unit="moves", min_n=300)}</div>
</div>
<p class="note">Careful reading: blunders rise with thinking time because you think longest in the hardest
positions, not because thinking causes mistakes.</p>"""
    clock_title = ("Time isn't your enemy" if (ck["timeout_share"] or 0) < 15 else "The clock is costing you")
    parts.append(section("CLOCK", clock_title, body))

    # ---------- 6. Hunches
    cards = ""
    for _, h in hz.iterrows():
        tone = "good" if "Confirmed" in h["verdict"] else ("bad" if "Busted" in h["verdict"] else "neutral")
        word = h["verdict"].split(" ", 1)[1]
        cards += (f'<div class="hunch {tone}"><div class="badge">{esc(word)}</div>'
                  f'<div class="q">“{esc(h["hunch"])}”</div><div class="ev">{esc(h["evidence"])}</div></div>')
    parts.append(section("MYTH-BUSTING", "Things I believed about my chess",
                         f'<div class="hunches">{cards}</div>'))

    # ---------- 7. When & who
    s_ = wh["by_slot"]
    body = f"""<div class="grid2">
  <div class="card"><h3>Score by time of day (IST)</h3>
    {bars([str(x).split(" (")[0] for x in s_['slot']], s_['score'], 'Score %', n=list(s_['games']))}</div>
  <div class="card"><h3>Actual score minus rating-expected score</h3>
    {bars([str(x).replace("Much weaker (150+ below)", "150+ weaker").replace("Much stronger (150+ above)", "150+ stronger").replace(" (±50)", "") for x in vr['gap']], vr['vs expectation'], 'Points vs expected', n=list(vr['games']),
          fmt="{:+.1f}", colors=[C['good'] if v >= 0 else C['bad'] for v in vr['vs expectation']])}</div>
</div>
<p class="note">Positive bars mean you score more than the rating difference predicts. If they're positive across
the board, you're underrated and your rating should keep climbing.</p>{SMALL_NOTE}"""
    parts.append(section("CONTEXT", "When and against whom", body))

    # ---------- 8. Training plan (generated from the numbers)
    plan = []
    if sw["conversion"] is not None and sw["conversion"] < 80:
        plan.append(("Play winning positions slower, not faster",
                     "When you're +3, check every opponent check, capture and threat before each move. "
                     "Trade pieces, keep pawns, and kill counterplay before going for the kill."))
    if bl["missed_pct"] and bl["missed_pct"] > 20:
        plan.append(("Ask “what did that move leave behind?”",
                     "After every opponent move, look for loose pieces and new checks first. "
                     f"You're leaving {pc(bl['missed_pct'])} of their blunders on the table."))
    if bl["total"]:
        plan.append((f"Drill {top_piece.lower()} tactics",
                     f"Your {top_piece.lower()} is your most blunder-prone piece. Do 10 themed puzzles a day "
                     "(forks, pins, trapped pieces) for two weeks."))
    if t["fatigue_at"] or t["stop_after"]:
        rule = []
        if t["stop_after"]:
            rule.append(f"stop after {t['stop_after']} in a row")
        if t["fatigue_at"]:
            rule.append(f"cap sittings at {t['fatigue_at'] - 1} games")
        plan.append(("House rule", " and ".join(rule).capitalize() + "."))
    items = "".join(f"<li><b>{esc(a)}</b><span>{esc(b)}</span></li>" for a, b in plan)
    parts.append(section("WHAT TO DO", "Your training plan", f'<ol class="plan">{items}</ol>'))

    # ---------- Footer
    parts.append(f"""<footer>Built with Python, the Chess.com public API, Stockfish 19 and SQLite.
Every position graded at 0.05 s; a move counts as a blunder if it throws away 15+ points of winning chance
(Lichess's win-probability curve). Generated {datetime.now():%d %b %Y} for {esc(USERNAME)}.</footer>""")

    page = TEMPLATE.replace("{{PLOTLY}}", get_plotlyjs()).replace("{{BODY}}", "\n".join(parts)) \
                   .replace("{{TITLE}}", f"{esc(NAME)}'s Chess Report")
    for k, v in C.items():
        page = page.replace(f"[[{k}]]", v)
    OUT.write_text(page, encoding="utf-8")
    return OUT


TEMPLATE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{{TITLE}}</title>
<script>{{PLOTLY}}</script>
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&display=swap');
:root{color-scheme:dark}
*{box-sizing:border-box}
html{-webkit-print-color-adjust:exact;print-color-adjust:exact}
html,body{background:[[surface]]}
body{margin:0;color:[[text]];font:15px/1.55 Inter,'Segoe UI',sans-serif}
main{max-width:1060px;margin:0 auto;padding:40px 28px 60px}
.cover{padding:56px 0 30px;border-bottom:1px solid [[line]];margin-bottom:10px}
.brand{letter-spacing:.25em;font-size:12px;color:[[muted]];font-weight:600}
h1{font-size:46px;line-height:1.1;margin:14px 0 10px;font-weight:800}
.sub{color:[[muted]];margin:0 0 28px}
section{padding:38px 0 30px;border-bottom:1px solid [[line]];break-inside:avoid}
.kicker{font-size:12px;letter-spacing:.2em;color:[[muted]];font-weight:600}
h2{font-size:30px;margin:6px 0 14px;font-weight:800}
h3{font-size:14px;margin:0 0 8px;color:[[text]];font-weight:600}
.lead,.note{color:[[muted]]}
.note{font-size:13.5px;margin:14px 2px 0}
.verdict{font-size:22px;line-height:1.5}
.verdict b{color:[[text]];border-bottom:3px solid [[you]]}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin:8px 0 18px}
.stats.tight{grid-template-columns:1fr 1fr}
.stat{background:[[card]];border:1px solid [[line]];border-radius:12px;padding:16px 18px;border-top:3px solid [[line]]}
.stat .v{font-size:32px;font-weight:800;line-height:1.1}
.stat .l{color:[[muted]];font-size:13px;margin-top:4px}
.stat.bad{border-top-color:[[bad]]}.stat.good{border-top-color:[[good]]}.stat.warn{border-top-color:[[warn]]}
.callout{display:flex;gap:12px;align-items:flex-start;background:[[card]];border:1px solid [[line]];
  border-left:4px solid [[warn]];border-radius:10px;padding:14px 16px;margin:6px 0 18px}
.callout.bad{border-left-color:[[bad]]}.callout.good{border-left-color:[[good]]}
.callout .ic{font-size:13px;margin-top:3px}
.callout.bad .ic{color:[[bad]]}.callout.warn .ic{color:[[warn]]}.callout.good .ic{color:[[good]]}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.card{background:[[card]];border:1px solid [[line]];border-radius:12px;padding:16px}
table{width:100%;border-collapse:collapse;margin-top:16px;font-size:13.5px}
th{text-align:left;color:[[muted]];font-weight:600;border-bottom:1px solid [[line]];padding:8px 6px}
td{border-bottom:1px solid [[line]];padding:8px 6px}
.hunches{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
.hunch{background:[[card]];border:1px solid [[line]];border-radius:12px;padding:18px}
.hunch .badge{display:inline-block;font-size:12px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;
  padding:4px 10px;border-radius:999px;border:1px solid [[neutral]]}
.hunch.good .badge{border-color:[[good]]}.hunch.good .badge::before{content:"✔ ";color:[[good]]}
.hunch.bad .badge{border-color:[[bad]]}.hunch.bad .badge::before{content:"✖ ";color:[[bad]]}
.hunch .q{font-size:19px;font-weight:600;margin:12px 0 6px}
.hunch .ev{color:[[muted]];font-size:14px}
.plan{counter-reset:p;list-style:none;padding:0;margin:0;display:grid;gap:12px}
.plan li{counter-increment:p;background:[[card]];border:1px solid [[line]];border-radius:12px;padding:16px 18px 16px 64px;position:relative}
.plan li::before{content:counter(p);position:absolute;left:18px;top:14px;font-size:28px;font-weight:800;color:[[you]]}
.plan b{display:block;font-size:17px;margin-bottom:3px}
.plan span{color:[[muted]]}
footer{color:[[muted]];font-size:12.5px;padding-top:26px}
@media (max-width:760px){.grid2{grid-template-columns:1fr}h1{font-size:34px}}
@media print{@page{size:A4;margin:10mm}body{font-size:13px}main{padding:0 8mm}
  section{border-bottom:1px solid [[line]]}
  .card,.grid2,.stats,.hunch,.callout,.plan li,tr,h2,.kicker{break-inside:avoid}
  h2,.kicker{break-after:avoid}.cover{min-height:auto}}
</style></head><body><main>
{{BODY}}
</main></body></html>"""


if __name__ == "__main__":
    path = build(sys.argv[1] if len(sys.argv) > 1 else None)
    print(f"Report written to {path}\nOpen it in Chrome. To save as PDF: Ctrl+P -> Save as PDF -> "
          f"More settings -> tick 'Background graphics'.")

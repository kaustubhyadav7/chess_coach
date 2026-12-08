"""Chess Coach dashboard.   Run:  streamlit run dashboard.py"""
import plotly.express as px
import streamlit as st

import insights as ins

st.set_page_config(page_title="Chess Coach", page_icon="♟️", layout="wide")
W = "stretch"


@st.cache_data(show_spinner="Crunching your games... (first load takes ~20s)")
def load():
    return ins.load()


def bar(df, x, y, title_y, color=None, text=".1f", **kw):
    fig = px.bar(df, x=x, y=y, text_auto=text, color=color, labels={y: title_y, x: ""}, **kw)
    fig.update_layout(margin=dict(t=10, b=10), showlegend=color is not None)
    fig.update_traces(hovertemplate=None)
    st.plotly_chart(fig, width=W)


def verdict(text, kind="info"):
    getattr(st, kind)(text)


games_all, moves_all = load()

# ---------------- Sidebar ----------------
st.sidebar.title("♟️ Chess Coach")
if st.sidebar.button("🔄 Reload data"):
    load.clear()
classes = sorted(games_all["time_class"].dropna().unique())
picked = st.sidebar.multiselect("Time control", classes,
                                default=["blitz"] if "blitz" in classes else classes)
recent = st.sidebar.select_slider("Which games", ["All time", "Last 6 months", "Last 3 months",
                                                  "Last month"], value="All time")
g = games_all[games_all["time_class"].isin(picked)]
if recent != "All time":
    months = {"Last 6 months": 6, "Last 3 months": 3, "Last month": 1}[recent]
    g = g[g["date"] >= g["date"].max() - ins.pd.DateOffset(months=months)]
m = moves_all[moves_all["game_id"].isin(g["id"])]

ov = ins.overview(g, m)
st.sidebar.caption(f"{ov['graded_games']} of {ov['games']} games graded by Stockfish")
if g.empty:
    st.warning("No games for this filter.")
    st.stop()

st.title("Kaustubh's Chess Report")
c = st.columns(6)
c[0].metric("Games", ov["games"])
c[1].metric("Score", f"{ov['score']}%")
c[2].metric("Rating now", ov["rating"])
c[3].metric("Peak", ov["peak"])
c[4].metric("Blunders / 100 moves", ov["blunders_per_100"])
c[5].metric("Avg win% lost / move", ov["avg_loss"],
            help="Like accuracy, inverted: how much winning chance you give away per move on average.")

tabs = st.tabs(["📈 Overview", "😤 Tilt", "🏳️ Thrown wins", "💥 Blunders", "⏱️ Clock",
                "🔮 Your hunches", "📚 Openings", "🕐 When & who"])

# ---------------- Overview ----------------
with tabs[0]:
    st.subheader("Rating journey")
    fig = px.line(g.sort_values("date"), x="date", y="my_rating", color="time_class",
                  labels={"my_rating": "Rating", "date": ""})
    st.plotly_chart(fig, width=W)

    mine = m[m["mine"] & m["graded"]]
    if len(mine):
        st.subheader("Are you blundering less over time?")
        monthly = (mine.assign(month=mine["game_id"].map(g.set_index("id")["date"]).dt.to_period("M")
                               .dt.to_timestamp())
                   .groupby("month").agg(blunder_pct=("label", ins.is_blunder),
                                         moves=("label", "size")).reset_index())
        monthly = monthly[monthly["moves"] >= 100]
        fig = px.line(monthly, x="month", y="blunder_pct", markers=True,
                      labels={"blunder_pct": "Blunders per 100 moves", "month": ""})
        st.plotly_chart(fig, width=W)

# ---------------- Tilt ----------------
with tabs[1]:
    t = ins.tilt(g, m)
    msgs = []
    if t["stop_after"]:
        msgs.append(f"After **{t['stop_after']} in a row** your score falls well below your normal "
                    f"{t['baseline']}%.")
    if t["fatigue_at"]:
        msgs.append(f"From **game {t['fatigue_at']} of a sitting** onwards you score far below your "
                    f"{t['overall']}% average. Fatigue is real: stop after {t['fatigue_at'] - 1} games.")
    if t.get("weak_signal"):
        a, sc, n = t["weak_signal"]
        msgs.append(f"Early warning: **{a.lower()}** you score {sc:.0f}%, but that's only {n} games.")
    if msgs:
        verdict("😤 " + " ".join(msgs), "error" if (t["stop_after"] or t["fatigue_at"]) else "warning")
    else:
        verdict("No clear tilt found: losses don't seem to drag your next games down much. 👏", "success")
    st.caption(f"A 'sitting' = games less than {ins.SESSION_GAP_MIN} min apart. "
               f"Average sitting: {t['avg_session']} games. Longest: {t['longest_session']}.")
    a, b = st.columns(2)
    with a:
        st.markdown("**Score after losing streaks**")
        bar(t["by_streak"], "after", "score", "Score %", hover_data=["games", "blunder_pct"])
    with b:
        st.markdown("**Score by game number within a sitting**")
        bar(t["by_index"], "nth", "score", "Score %", hover_data=["games", "blunder_pct"])

# ---------------- Thrown wins ----------------
with tabs[2]:
    s = ins.swings(g, m)
    a, b, c2 = st.columns(3)
    a.metric("Games clearly winning (+3 for 3+ moves)", s["winning_games"])
    b.metric("…that you didn't win", s["thrown"])
    c2.metric("Conversion rate", f"{s['conversion']}%" if s["conversion"] is not None else "–")
    if s["winning_games"]:
        verdict(f"You held +3 or better for 3+ moves in {s['winning_games']} games and still failed to win "
                f"{s['thrown']} of them. Every thrown win is rating you already earned and gave back.",
                "warning")
    a, b = st.columns(2)
    a.metric("Games clearly lost (−3 for 3+ moves)", s["lost_games"])
    b.metric("…that you saved (draw or win)",
             f"{s['saved']} ({s['save_rate']}%)" if s["save_rate"] is not None else "–")
    if len(s["collapse"]):
        st.subheader("The exact moment each win slipped away")
        col = s["collapse"]
        a, b = st.columns(2)
        with a:
            bar(col["phase"].value_counts().reset_index(), "phase", "count", "Thrown wins", text="d")
        with b:
            st.markdown(f"Median clock left at the collapse: **{col['clock left (s)'].median():.0f}s**")
            st.markdown(f"Most common way it ended: **{col['how'].mode()[0]}**")
        st.dataframe(col, width=W, hide_index=True,
                     column_config={"link": st.column_config.LinkColumn("Game", display_text="open ↗")})

# ---------------- Blunders ----------------
with tabs[3]:
    bl = ins.blunders(m)
    if bl["total"]:
        top = bl["kinds"].iloc[0]
        verdict(f"Your #1 blunder type: **{top['kind']}** ({top['count']} of {bl['total']} blunders).", "error")
    if bl["missed_pct"] is not None:
        verdict(f"Your opponents blundered {bl['opp_blunders']} times, and **you failed to punish "
                f"{bl['missed']} of them ({bl['missed_pct']}%)**. Free points left on the board.", "warning")
    a, b = st.columns(2)
    with a:
        st.markdown("**What kind of blunders**")
        fig = px.pie(bl["kinds"], names="kind", values="count", hole=0.45)
        fig.update_layout(legend=dict(orientation="h", y=-0.15), margin=dict(t=10))
        st.plotly_chart(fig, width=W)
    with b:
        st.markdown("**Blunder rate by the piece you moved**")
        bar(bl["by_piece"], "piece_name", "blunder_pct", "Blunders per 100 moves of that piece",
            hover_data=["moves"])
    st.markdown("**Blunder rate by game phase** (phase decided by material left on the board)")
    bar(bl["by_phase"], "phase", "blunder_pct", "Blunders per 100 moves", hover_data=["moves", "avg_loss"])

# ---------------- Clock ----------------
with tabs[4]:
    ck = ins.clock(g, m)
    if ck["median_time_on_blunders"] is not None:
        verdict(f"You spend a median **{ck['median_time_on_blunders']}s** on moves that turn out to be "
                f"blunders, vs **{ck['median_time_overall']}s** on moves in general. "
                f"{'Your blunders are rushed: slow down on forcing moments.' if ck['median_time_on_blunders'] < ck['median_time_overall'] else 'You do think on them, so these are calculation errors, not hurry.'}",
                "info")
    if ck["timeout_share"] is not None:
        st.caption(f"{ck['timeout_share']}% of your losses come from running out of time.")
    a, b = st.columns(2)
    with a:
        st.markdown("**Blunder rate vs time spent on the move**")
        bar(ck["by_spent"], "spent", "blunder_pct", "Blunders per 100 moves", hover_data=["moves"])
    with b:
        st.markdown("**Blunder rate vs time left on your clock**")
        bar(ck["by_left"], "left", "blunder_pct", "Blunders per 100 moves", hover_data=["moves"])
    st.markdown("**Blunder rate when you're ahead / behind on the clock vs your opponent**")
    bar(ck["by_edge"], "edge", "blunder_pct", "Blunders per 100 moves", hover_data=["moves"])
    st.markdown("**Where you spend your time: seconds per move, you vs opponents**")
    fig = px.line(ck["curve"], x="move_no", y="time_spent", color="who",
                  color_discrete_map={"You": "#338ced", "Opponents": "#e76624"},
                  labels={"move_no": "Move number", "time_spent": "Avg seconds", "who": ""})
    fig.update_layout(legend=dict(orientation="h", y=1.1))
    st.plotly_chart(fig, width=W)

# ---------------- Hunches ----------------
with tabs[5]:
    st.subheader("Things you believe about your chess, checked against the data")
    for _, h in ins.hunches(g, m).iterrows():
        with st.container(border=True):
            st.markdown(f"### {h['verdict']}  \n**\"{h['hunch']}\"**")
            st.caption(h["evidence"])

# ---------------- Openings ----------------
with tabs[6]:
    mg = st.slider("Minimum games per opening", 3, 30, 8)
    ops = ins.openings(g, m, mg)
    st.caption("**Eval @12** = average engine score (in pawns, for you) around move 12. "
               "It separates *'the opening went wrong'* from *'I got a good position and lost it later'*.")
    st.dataframe(ops.rename(columns={"my_color": "As", "opening": "Opening", "games": "Games",
                                     "score": "Score %", "eval12": "Eval @12", "diagnosis": "Diagnosis"}),
                 width=W, hide_index=True)

# ---------------- When & who ----------------
with tabs[7]:
    wh = ins.when(g)
    best = wh["by_slot"].loc[wh["by_slot"]["score"].idxmax()]
    worst = wh["by_slot"].loc[wh["by_slot"]["score"].idxmin()]
    verdict(f"You play best in the **{best['slot']}** ({best['score']}%) and worst "
            f"**{worst['slot']}** ({worst['score']}%).", "info")
    a, b = st.columns(2)
    with a:
        bar(wh["by_slot"], "slot", "score", "Score %", hover_data=["games"])
    with b:
        bar(wh["by_day"], "weekday", "score", "Score %", hover_data=["games"])
    st.markdown("**Against stronger vs weaker players: actual score vs what ratings predict**")
    vr = ins.vs_rating(g)
    bar(vr, "gap", "vs expectation", "Points above/below expected",
        hover_data=["games", "actual", "expected"])

"""Monte Christo dashboard.  Run:  streamlit run dashboard.py"""
import pandas as pd
import streamlit as st
import yaml

from mc import risk, news, journal, validation
from mc.config import load_config, CONFIG_PATH
from mc.volatility import live_expected_move
from mc.context import load_context, build_context

st.set_page_config(page_title="Monte Christo", page_icon="🥇", layout="wide")
cfg = load_config()
policy = cfg["risk"]

st.title("🥇 Monte Christo — Gold desk")
tab_rep, tab_acc, tab_calc, tab_mkt, tab_jr, tab_perf = st.tabs(
    ["Market report", "Accounts", "Lot calculator", "News & volatility", "Signals & journal",
     "Performance / 80-20"])

# ── Market report (the rating) ───────────────────────────────────────────
with tab_rep:
    if st.button("Refresh now"):
        build_context()
    try:
        ctx = load_context()
    except Exception as e:
        ctx = None
        st.error(f"Context unavailable: {e}")
    if ctx:
        mods = ctx["modules"]
        k = st.columns(4)
        k[0].metric("Composite bias", f"{ctx['bias']:+.2f}")
        k[1].metric("Rating", ctx["bias_rating"])
        gm = mods.get("Dealer gamma (GLD est.)", {})
        k[2].metric("Gamma regime", gm.get("regime", "—"))
        vol = mods.get("Volatility (GVZ)", {})
        k[3].metric("Expected move", f"±${vol.get('em_usd', 0):,.0f}" if vol else "—",
                    help=vol.get("detail"))
        st.caption(f"Updated {ctx['ts']} UTC")

        st.subheader("Direction votes")
        st.dataframe(pd.DataFrame([{"Module": m["name"], "Score": m["score"], "Weight": m["weight"],
                                    "Why": m["detail"]} for m in mods.values() if m["kind"] == "direction"]),
                     hide_index=True, width="stretch",
                     column_config={"Score": st.column_config.ProgressColumn(min_value=-1, max_value=1,
                                                                             format="%+.2f")})
        st.subheader("Regime & stress")
        for m in mods.values():
            if m["kind"] != "direction":
                st.write(f"**{m['name']}** — {m['detail']}")
        if gm.get("levels"):
            st.write(f"**Gamma levels (gold futures):** put wall {gm['levels']['put_wall']:,.0f} · "
                     f"flip {gm['levels']['gamma_flip']} · call wall {gm['levels']['call_wall']:,.0f}")
            st.caption(gm.get("note", ""))

        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Who leads gold? (hourly)")
            ll = mods.get("Lead-lag", {}).get("table")
            if ll:
                st.dataframe(pd.DataFrame(ll), hide_index=True, width="stretch")
            st.caption("same_hour_corr = move together · lead_corr = asset moves first, gold follows N hours later")
        with c2:
            st.subheader("Volume spikes by session")
            ss = mods.get("Session volume", {}).get("spike_stats")
            if ss:
                st.dataframe(pd.DataFrame(ss).T, width="stretch")
            st.caption("continuation_rate = share of volume-spike sessions followed by a same-direction next session")

        q = mods.get("Seasonality", {}).get("quarter_by_year")
        if q:
            st.subheader("This quarter, year by year (% return)")
            st.bar_chart(pd.Series(q, name="Quarter return %"))
        if ctx.get("errors"):
            st.warning("Unavailable modules: " + ", ".join(ctx["errors"]))

# ── Accounts ─────────────────────────────────────────────────────────────
with tab_acc:
    rows = []
    for a in cfg["accounts"]:
        s = risk.account_status(a, policy)
        rows.append({"Account": s.id, "Size": s.size, "Balance": s.balance,
                     "P&L %": (s.balance / s.size - 1) * 100, "Breach level": s.max_loss_floor,
                     "Room left $": s.buffer, "Today's room $": s.daily_room,
                     "Health": s.health, "Role": a.get("role", ""),
                     "Risk/trade": f"{a.get('risk_pct', 0.5)}%" + (" → half (3% below peak)" if s.braked else ""),
                     "Min grade": a.get("min_grade", "BBB")})
    df = pd.DataFrame(rows)
    st.dataframe(df, hide_index=True, width="stretch", column_config={
        "Health": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.0f%%"),
        "P&L %": st.column_config.NumberColumn(format="%.2f%%"),
        **{c: st.column_config.NumberColumn(format="$%,.0f") for c in
           ["Size", "Balance", "Breach level", "Room left $", "Today's room $"]}})

    st.subheader("Update balances")
    with st.form("balances"):
        new = {}
        cols = st.columns(len(cfg["accounts"]))
        for col, a in zip(cols, cfg["accounts"]):
            with col:
                st.markdown(f"**{a['id']}**")
                new[a["id"]] = (st.number_input("Balance", value=float(a["balance"]), key=a["id"] + "b"),
                                st.number_input("Start of day", value=float(a.get("day_start", a["balance"])),
                                                key=a["id"] + "d"))
        if st.form_submit_button("Save"):
            for a in cfg["accounts"]:
                a["balance"], a["day_start"] = new[a["id"]]
                a["peak"] = max(a.get("peak", a["balance"]), a["balance"])
            with open(CONFIG_PATH, "w") as f:
                yaml.safe_dump(cfg, f, sort_keys=False, allow_unicode=True)
            st.success("Saved")
            st.rerun()

# ── Lot calculator ───────────────────────────────────────────────────────
with tab_calc:
    c1, c2, c3 = st.columns(3)
    grade = c1.selectbox("Signal grade", ["AAA", "AA", "A", "BBB"], index=2)
    entry = c2.number_input("Entry", value=0.0, step=0.1, format="%.2f")
    sl = c3.number_input("Stop loss", value=0.0, step=0.1, format="%.2f")
    stop = abs(entry - sl) if entry and sl else c1.number_input("…or stop distance ($)", value=10.0)
    if stop > 0:
        res = risk.allocate_all(cfg["accounts"], grade, stop, policy)
        st.dataframe(pd.DataFrame([{
            "Account": r.account_id, "Mode": r.mode, "Take": "✅" if r.take else "—",
            "Lots": r.lots, "Risk $": round(r.risk_usd), "Risk % size": round(r.risk_pct_of_size, 2),
            "Why": r.reason} for r in res]), hide_index=True, width="stretch")

# ── Market ───────────────────────────────────────────────────────────────
with tab_mkt:
    try:
        em = live_expected_move()
        m1, m2, m3 = st.columns(3)
        m1.metric("GVZ", f"{em.gvz:.2f}")
        m2.metric("Expected daily move", f"±{em.pct:.2f}%")
        m3.metric("In dollars", f"±${em.usd:,.0f}", help=f"Gold futures {em.gold_price:,.2f}")
        st.caption("Rule of 16: GVZ ÷ 16 ≈ the 1-day move options imply (about 68% of days stay inside).")
    except Exception as e:
        st.warning(f"GVZ unavailable: {e}")

    st.subheader("High-impact USD news this week")
    try:
        ev = news.high_impact(news.fetch_calendar())
        st.dataframe(pd.DataFrame([{"Time (UTC)": e["dt"].strftime("%a %d %H:%M"), "Event": e["title"],
                                    "Forecast": e.get("forecast"), "Previous": e.get("previous")}
                                   for e in ev]), hide_index=True, width="stretch")
    except Exception as e:
        st.warning(f"Calendar unavailable: {e}")

    st.subheader("Score a release")
    n1, n2, n3 = st.columns(3)
    title = n1.text_input("Release", "CPI m/m")
    act = n2.number_input("Actual", value=0.3, format="%.2f")
    fc = n3.number_input("Forecast", value=0.3, format="%.2f")
    sc = news.score_release(title, act, fc)
    st.write({1: "🟢 +1 bullish gold", -1: "🔴 −1 bearish gold", 0: "⚪ 0 neutral"}[sc["score"]],
             f"(weight {sc['weight']})")
    if sc["weight"] and st.button("Save this score into the macro module"):
        from datetime import datetime, timezone
        journal.add_news_score(datetime.now(timezone.utc).isoformat(timespec="seconds"), title,
                               sc["score"], sc["weight"], "actual_vs_forecast", act, fc)
        build_context()
        st.success("Saved — composite bias updated")

# ── Signals & journal ────────────────────────────────────────────────────
with tab_jr:
    c = journal.conn()
    sig = pd.read_sql("SELECT * FROM signals ORDER BY id DESC LIMIT 200", c)
    st.subheader("Signals")
    st.dataframe(sig, hide_index=True, width="stretch")

    st.subheader("Trades — tick what you took and log the result")
    tr = pd.read_sql("SELECT * FROM trades ORDER BY id DESC LIMIT 500", c)
    edited = st.data_editor(
        tr, hide_index=True, width="stretch",
        disabled=["id", "signal_id", "account_id", "lots", "risk_usd"],
        column_config={"taken": st.column_config.CheckboxColumn(),
                       "status": st.column_config.SelectboxColumn(
                           options=["suggested", "open", "be", "tp", "sl", "manual", "skipped"])})
    if st.button("Save journal"):
        for _, r in edited.iterrows():
            rr = r["result_r"]
            if pd.isna(rr) and pd.notna(r["pnl_usd"]) and r["risk_usd"]:
                rr = r["pnl_usd"] / r["risk_usd"]
            c.execute("UPDATE trades SET taken=?, fill=?, exit=?, pnl_usd=?, result_r=?, status=?, notes=?"
                      " WHERE id=?", (int(bool(r["taken"])), r["fill"], r["exit"], r["pnl_usd"],
                                      None if pd.isna(rr) else float(rr), r["status"], r["notes"], int(r["id"])))
        c.commit()
        st.success("Saved")

# ── Performance / 80-20 ──────────────────────────────────────────────────
with tab_perf:
    c = journal.conn()
    done = pd.read_sql("""SELECT t.*, s.ts, s.strategy, s.session, s.grade, s.vwap_z, s.rvol
                          FROM trades t JOIN signals s ON s.id = t.signal_id
                          WHERE t.taken = 1 AND t.result_r IS NOT NULL ORDER BY s.ts""", c)
    if done.empty:
        st.info("No closed trades logged yet. Results show here once you log trades in the journal.")
    else:
        # one row per signal, so the same trade copied on 4 accounts isn't counted 4 times
        per_sig = done.groupby("signal_id").agg(r=("result_r", "mean"), strategy=("strategy", "first"),
                                                session=("session", "first"), ts=("ts", "first")).sort_values("ts")
        s_all = validation.stats(per_sig["r"])
        k = st.columns(4)
        k[0].metric("Signals", s_all["n"])
        k[1].metric("Win rate", f"{s_all['win_rate']:.0%}")
        k[2].metric("Expectancy", f"{s_all['expectancy_r']:+.2f} R")
        k[3].metric("Profit factor", f"{s_all['profit_factor']:.2f}")
        st.line_chart(per_sig["r"].cumsum().reset_index(drop=True), y_label="Cumulative R")

        st.subheader("By strategy & session")
        st.dataframe(per_sig.groupby(["strategy", "session"])["r"].agg(["count", "mean", "sum"])
                     .rename(columns={"mean": "avg R", "sum": "total R"}), width="stretch")

        st.subheader("80 / 20 test")
        rep = validation.out_of_sample_report(per_sig["r"].tolist())
        st.dataframe(pd.DataFrame({"First 80% (build)": rep["train_80"], "Last 20% (test)": rep["test_20"]}))
        st.write("✅ Holds up out of sample" if rep["passed"] else
                 "⏳ Not proven yet (needs ≥20 test trades with positive expectancy and a similar win rate)")

        st.subheader("Monte Carlo vs prop-firm limits")
        a = st.selectbox("Account", [x["id"] for x in cfg["accounts"]])
        acc = next(x for x in cfg["accounts"] if x["id"] == a)
        rp = st.slider("Risk per trade (% of size)", 0.1, 2.0, 0.5, 0.05)
        mc = validation.monte_carlo(per_sig["r"].tolist(), rp, acc["max_loss_pct"],
                                    start_dd_pct=max(0, (1 - acc["balance"] / acc["size"]) * 100),
                                    target_pct=8)
        m = st.columns(3)
        m[0].metric("Chance of max-loss breach (100 trades)", f"{mc['p_breach']:.0%}")
        m[1].metric("Chance +8% before breach", f"{mc['p_target_before_breach']:.0%}")
        m[2].metric("Median result", f"{mc['median_final_pct']:+.1f}%")

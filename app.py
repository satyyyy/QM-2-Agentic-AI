"""Streamlit entry point for the contribution dashboard."""

from hashlib import sha256

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from analytics import DIMENSIONS, REQUIRED, Baseline, Levers, filter_orders, load_orders, seek_target, segments


CREAM, BLUE, INK, GOLD = "#F5EEDC", "#27548A", "#183B4E", "#DDA853"
CHART_COLORS = [BLUE, "#996218", INK, "#667B97"]
KPI_STYLES = """
<style>
.st-key-kpi_gross { --card-fill: #EEF4FB; --card-accent: #27548A; }
.st-key-kpi_revenue { --card-fill: #F5F1E7; --card-accent: #927447; }
.st-key-kpi_profit { --card-fill: #FBF0D9; --card-accent: #DDA853; }
.st-key-kpi_margin { --card-fill: #E7EFF0; --card-accent: #183B4E; }
.st-key-kpi_return_rate { --card-fill: #FCF5E7; --card-accent: #DDA853; }
.st-key-kpi_delivery { --card-fill: #ECF1F8; --card-accent: #27548A; }
.st-key-kpi_rating { --card-fill: #EDF3F3; --card-accent: #183B4E; }
.st-key-kpi_orders { --card-fill: #FAF7EF; --card-accent: #927447; }
.st-key-kpi_scenario { --card-fill: #FBF0D9; --card-accent: #DDA853; }
[class*="st-key-kpi_"] [data-testid="stMetric"] {
    background: var(--card-fill);
    border: 1px solid #C6BDA8;
    border-inline-start: 4px solid var(--card-accent);
    border-radius: 0.65rem;
    padding: 0.8rem 1rem;
}
[class*="st-key-kpi_"] [data-testid="stMetricValue"] {
    font-size: clamp(1.15rem, 2.05vw, 1.8rem);
    font-weight: 700;
    font-variant-numeric: tabular-nums;
}
</style>
"""


def metric_card(parent, key, label, value, **kwargs):
    parent.container(key=f"kpi_{key}").metric(label, value, border=True, **kwargs)


LEVERS = {
    "discount": ("Recover discounts", "Share of the historical discount reclaimed through tighter promotions."),
    "returns": ("Prevent returns", "Share of historical returns prevented, with the same mix as observed returns."),
    "product": ("Reduce product cost", "Percentage saving on product cost across all orders."),
    "delivery": ("Reduce delivery cost", "Percentage saving on outbound delivery cost across all orders."),
}
PILOT_ACTIONS = {
    "discount": "Test a smaller discount or tighter offer eligibility; monitor conversion and realized contribution.",
    "returns": "Investigate return reasons, then pilot a product-page, sizing or quality fix; monitor refunds and satisfaction.",
    "product": "Test supplier or assortment changes; monitor landed cost, defects and returns.",
    "delivery": "Pilot a route or carrier change; monitor cost, on-time delivery and ratings.",
}


def money(value):
    return f"-₹{abs(value):,.2f}" if value < 0 else f"₹{value:,.2f}"


def percent(value):
    return "—" if value is None or pd.isna(value) else f"{value:.1%}"


def compare(actual, scenario):
    rows = [
        ("Gross sales", actual.gross, scenario.gross),
        ("Booked sales", actual.booked, scenario.booked),
        ("Refunds", actual.refunds, scenario.refunds),
        ("Realized revenue", actual.revenue, scenario.revenue),
        ("Product cost", actual.product, scenario.product),
        ("Delivery cost", actual.delivery, scenario.delivery),
        ("Return handling", actual.handling, scenario.handling),
        ("Contribution profit", actual.profit, scenario.profit),
    ]
    report = [(label, money(before), money(after), money(after - before)) for label, before, after in rows]
    for label, before, after in [
        ("Contribution margin", actual.margin, scenario.margin),
        ("Return rate", actual.return_rate, scenario.return_rate),
    ]:
        change = "—" if before is None or after is None else f"{(after - before) * 100:+.2f} pp"
        report.append((label, percent(before), percent(after), change))
    st.dataframe(pd.DataFrame(report, columns=["Measure", "Historical", "Hypothetical", "Change"]),
                 hide_index=True, width="stretch")


def management_insights(orders, baseline, dimensions):
    st.subheader("Management Insights")
    actual = baseline.scenario()
    returned = orders.loc[orders["Returned"]]
    if not returned.empty:
        st.write(f"**Returns:** {len(returned):,} orders ({actual.return_rate:.1%}) reversed "
                 f"{money(actual.refunds)} of booked sales and recorded "
                 f"{money(baseline.returned_handling)} in handling. Their combined contribution was "
                 f"{money(returned['Profit'].sum())}.")
        if "Return_Reason" in returned:
            reasons = returned.loc[returned["Return_Reason"].ne(""), "Return_Reason"].value_counts()
            if not reasons.empty:
                st.write(f"**Return reasons:** {reasons.index[0]} was the most common recorded reason "
                         f"({reasons.iloc[0]:,} of {reasons.sum():,} returns with a reason).")
    else:
        st.write("**Returns:** None in this selection.")
    for dimension in dimensions:
        report = segments(orders, dimension)
        if len(report) < 2:
            continue
        report = report.sort_values("Revenue", ascending=False)
        leader = report.iloc[0]
        weakest = report.sort_values("Profit").iloc[0]
        status = "largest contribution loss" if weakest["Profit"] < 0 else "smallest contribution"
        st.write(f"**{DIMENSIONS[dimension]}:** {leader[dimension]} led realized revenue "
                 f"({money(leader['Revenue'])}, {percent(leader['Margin'])} margin); "
                 f"{weakest[dimension]} had the {status} ({money(weakest['Profit'])}, "
                 f"{int(weakest['Orders']):,} orders).")
        meaningful = report.loc[report["Orders"].ge(max(1, len(orders) * 0.01)) & report["Margin"].notna()]
        if len(meaningful) >= 2:
            low_margin = meaningful.sort_values("Margin").iloc[0]
            st.caption(f"Lowest margin among {DIMENSIONS[dimension].lower()} segments with at least 1% of orders: "
                       f"{low_margin[dimension]} ({percent(low_margin['Margin'])}; "
                       f"{percent(low_margin['Return_rate'])} returns; "
                       f"{percent(low_margin['Effective_discount'])} effective discount).")
    rated = orders.dropna(subset=["Rating", "On time"])
    scores = rated.groupby("On time")["Rating"].agg(["mean", "size"])
    if {0.0, 1.0} <= set(scores.index):
        late, on_time = scores.loc[0.0], scores.loc[1.0]
        st.write(f"**Delivery and satisfaction:** Rated late orders averaged {late['mean']:.2f}/5 "
                 f"(n={late['size']:,.0f}), vs {on_time['mean']:.2f}/5 on time "
                 f"(n={on_time['size']:,.0f}). This comparison does not isolate causation.")
    st.markdown("#### Which interventions are worth testing?")
    st.caption("Ranked by modeled contribution uplift from a 10% relative change in each lever independently. "
               "This is a screening comparison, not a forecast or a ranking by cost to implement. Do not add the uplifts.")
    impacts = sorted(
        ((baseline.scenario(Levers(**{key: 0.1})).profit - actual.profit, key) for key in LEVERS),
        reverse=True,
    )
    for gain, key in impacts:
        if gain > 0.005:
            st.write(f"**{LEVERS[key][0]} · {money(gain)} modeled uplift.** {PILOT_ACTIONS[key]}")
    if not any(gain > 0.005 for gain, _ in impacts):
        st.write("None of these four interventions produces material uplift in this selection.")


def historical(orders, baseline, dimensions):
    actual = baseline.scenario()
    kpis = st.columns(4)
    metric_card(kpis[0], "gross", "Gross sales", money(actual.gross), help="Before discounts and refunds.")
    metric_card(kpis[1], "revenue", "Realized revenue", money(actual.revenue), help="Booked sales after full return refunds.")
    metric_card(kpis[2], "profit", "Contribution profit", money(actual.profit))
    metric_card(kpis[3], "margin", "Contribution margin", percent(actual.margin))
    ops = st.columns(4)
    metric_card(ops[0], "return_rate", "Order return rate", percent(actual.return_rate))
    metric_card(ops[1], "delivery", "On-time delivery", percent(orders["On time"].mean()))
    rating = orders["Rating"].mean()
    metric_card(ops[2], "rating", "Average rating", "—" if pd.isna(rating) else f"{rating:.2f} / 5")
    metric_card(ops[3], "orders", "Orders", f"{len(orders):,}")
    st.caption(f"Rating coverage: {orders['Rating'].count():,} orders · "
               f"delivery timing coverage: {orders['On time'].count():,} orders.")

    chart_a, chart_b = st.columns(2)
    with chart_a, st.container(border=True):
        st.markdown("#### Sales to contribution")
        waterfall = go.Figure(go.Waterfall(
            measure=["absolute", "relative", "relative", "total", "relative", "relative", "relative", "total"],
            x=["Gross", "Discounts", "Refunds", "Revenue", "Product", "Delivery", "Handling", "Contribution"],
            y=[actual.gross, actual.booked - actual.gross, -actual.refunds, 0,
               -actual.product, -actual.delivery, -actual.handling, 0],
            decreasing={"marker": {"color": GOLD}},
            totals={"marker": {"color": INK}},
            increasing={"marker": {"color": BLUE}},
        ))
        waterfall.update_layout(height=340, margin=dict(l=0, r=0, t=15, b=0), yaxis_tickprefix="₹")
        st.plotly_chart(waterfall)
    with chart_b, st.container(border=True):
        st.markdown("#### Daily revenue and contribution")
        daily = orders.groupby("Order_Date", as_index=False)[["Revenue", "Profit"]].sum()
        daily = daily.rename(columns={"Revenue": "Realized revenue", "Profit": "Contribution"})
        chart = px.line(daily, x="Order_Date", y=["Realized revenue", "Contribution"],
                        labels={"Order_Date": "Order date", "value": "INR", "variable": ""},
                        color_discrete_sequence=[BLUE, INK], markers=len(daily) < 4)
        chart.update_traces(line_dash="dash", selector={"name": "Contribution"})
        chart.update_layout(height=340, margin=dict(l=0, r=0, t=15, b=0), yaxis_tickprefix="₹",
                            legend=dict(orientation="h", yanchor="bottom", y=1))
        st.plotly_chart(chart)

    if dimensions:
        st.subheader("Segment performance")
        dimension = st.selectbox("Compare by", dimensions, format_func=DIMENSIONS.get, key="data_dimension")
        report = segments(orders, dimension).sort_values("Revenue", ascending=False)
        visible = report.head(40)
        chart = px.scatter(
            visible.dropna(subset=["Margin"]), x="Effective_discount", y="Margin",
            size="Orders", color="Return_rate", hover_name=dimension,
            hover_data={"Revenue": ":,.2f", "Profit": ":,.2f", "Return_rate": ":.1%"},
            labels={"Margin": "Contribution margin", "Effective_discount": "Effective discount",
                    "Return_rate": "Return rate"},
            color_continuous_scale=[CREAM, GOLD, BLUE],
        )
        chart.update_traces(marker_line_color=INK, marker_line_width=1)
        chart.update_layout(height=360, margin=dict(l=0, r=0, t=15, b=0),
                            xaxis_tickformat=".0%", yaxis_tickformat=".0%")
        chart.add_hline(y=0, line_dash="dot", line_color=INK)
        if report["Margin"].notna().any():
            st.container(border=True).plotly_chart(chart)
        st.caption("Each bubble is a segment; size represents order count. Chart shows up to 40 highest-revenue segments "
                   "with defined margin. Associations are descriptive and can reflect differences in mix.")
        table = report.rename(columns={dimension: DIMENSIONS[dimension], "Return_rate": "Return rate",
                                        "Effective_discount": "Effective discount", "On_time": "On time"})
        for column in ("Margin", "Return rate", "Effective discount", "On time"):
            table[column] *= 100
        config = {column: st.column_config.NumberColumn(format="%.1f%%")
                  for column in ("Margin", "Return rate", "Effective discount", "On time")}
        config.update({column: st.column_config.NumberColumn(format="₹%.2f")
                       for column in ("Gross", "Revenue", "Profit", "Discount", "Delivery")})
        st.dataframe(table, column_config=config, hide_index=True, width="stretch")
    management_insights(orders, baseline, dimensions)


def controls(prefix, defaults):
    columns = st.columns(4)
    return Levers(**{
        key: column.slider(label, 0, 100, value=default, format="%d%%",
                           help=help_text, key=f"data_{prefix}_{key}") / 100
        for (key, (label, help_text)), column, default in zip(LEVERS.items(), columns, defaults)
    })


def scenarios(baseline):
    st.subheader("What-if analysis")
    st.caption("Apply changes to the current selection at fixed order volume and mix. "
               "These estimates do not include demand response or the cost to implement an intervention.")
    actual = baseline.scenario()
    selected = controls("scenario", (0, 0, 0, 0))
    hypothetical = baseline.scenario(selected)
    metric_card(st, "scenario", "Hypothetical contribution profit", money(hypothetical.profit),
                delta=money(hypothetical.profit - actual.profit))
    compare(actual, hypothetical)
    st.markdown("#### Sensitivity at the selected assumptions")
    st.caption("One lever varies at a time; the others stay at their selected values. "
               "Each line includes the selected setting and increments from 0% to 100%.")
    points = []
    for index, (key, (label, _)) in enumerate(LEVERS.items()):
        for setting in sorted(set([value / 10 for value in range(11)] + [selected.values()[index]])):
            values = dict(zip(LEVERS, selected.values()))
            values[key] = setting
            result = baseline.scenario(Levers(**values))
            points.append({"Intervention": label, "Setting": setting, "Contribution": result.profit})
    chart = px.line(pd.DataFrame(points), x="Setting", y="Contribution", color="Intervention",
                    line_dash="Intervention", color_discrete_sequence=CHART_COLORS)
    chart.update_layout(height=330, xaxis_tickformat=".0%", yaxis_tickprefix="₹", margin=dict(t=15),
                        legend=dict(orientation="h"))
    st.container(border=True).plotly_chart(chart)


def goal_seeking(baseline):
    st.subheader("Find a path to target")
    st.write("Set the largest changes management considers plausible. The solver tests feasibility "
             "within those limits and finds a package using a shared fraction of each limit.")
    actual = baseline.scenario()
    target_type = st.radio("Target measure", ["Contribution profit", "Contribution margin"], horizontal=True,
                           key="data_target_measure")
    margin_target = target_type == "Contribution margin"
    if margin_target:
        target = st.number_input("Target margin (%)", max_value=100.0, value=20.0, step=0.1,
                                 key="data_target_margin") / 100
    else:
        target = st.number_input("Target profit (INR)", value=0.0, step=1000.0, key="data_target_profit")
    st.caption("Intervention limits — use 0% to exclude a lever.")
    limits = controls("limits", (10, 15, 5, 10))
    status, solution, maximum = seek_target(baseline, "margin" if margin_target else "profit", target, limits)
    if status == "undefined":
        st.warning("Margin is undefined: realized revenue remains zero even at the intervention limits.")
    elif status == "unattainable":
        value = percent(maximum) if margin_target else money(maximum)
        st.warning(f"Target is unattainable within these limits under this model. Maximum: {value}.")
    elif status == "not found":
        st.warning("The search did not find a package that meets the target. This is not proof of infeasibility.")
    else:
        if status == "already met":
            st.success("The historical result already meets this target.")
        else:
            st.success("This hypothetical package meets the target under the stated assumptions.")
        st.dataframe(pd.DataFrame({
            "Intervention": [value[0] for value in LEVERS.values()],
            "Required change": [f"{value:.8g}%" for value in (n * 100 for n in solution.values())],
            "Limit": [percent(value) for value in limits.values()],
        }), hide_index=True, width="stretch")
        compare(actual, baseline.scenario(solution))
    st.caption("More intervention never reduces realized revenue or increases modeled costs. Hence the full-limit "
               "corner is the global maximum for profit and for margin wherever defined. The solution is "
               "the smallest common fraction along the selected path, not a least-cost plan.")


def methodology(notes):
    st.subheader("Definitions and assumptions")
    st.markdown("""
- **Gross sales** are the reported pre-discount amounts. **Booked sales** are reported net sales
  after discounts but before refunds. The discount is the arithmetic difference, not a second charge.
- **Realized revenue** = booked sales − full booked amount for each returned order.
- **Contribution profit** = realized revenue − units × unit cost − outbound delivery − return handling.
  No product-cost recovery, partial return, overhead, tax, or separate campaign spend is inferred.
- **Contribution margin** = total contribution ÷ total realized revenue; undefined when realized revenue is zero.
- **Order return rate** = returned orders ÷ all orders. **On-time rate** compares actual to promised hours only
  for records with both values. Ratings are averaged only across valid responses.
- **Scenario logic:** Recovering discounts raises booked revenue, but only kept orders retain the increase.
  Avoided returns convert a representative share of returned orders into kept orders, avoiding the matching
  refund and handling cost. The refund is calculated at the scenario price so combined benefits are not
  double-counted. Product and delivery savings apply to all original orders. Demand, mix, ratings,
  delivery timing, and uncaptured expenses are not predicted.
""")
    st.markdown("#### Upload checks")
    st.caption("Checks use the entire uploaded file. The report tabs use the current selection.")
    if notes:
        for note in notes:
            st.write(note)
    else:
        st.write("No optional-field audit findings. Financial inputs passed validation.")


def main():
    st.set_page_config(page_title="Contribution Monitor", page_icon="📊", layout="wide")
    st.html(KPI_STYLES)
    st.title("Contribution Monitor")
    st.caption("Sales, profitability and operational decisions")
    upload = st.file_uploader("Upload an order CSV", type=["csv"], key="order_upload",
                              help="Any filename · UTF-8 CSV · up to 20 MB")
    st.caption("Classroom application: do not upload confidential or personal data. "
               "Uploads are processed in memory for this session.")
    content = upload.getvalue() if upload is not None else None
    upload_id = (upload.file_id, sha256(content).digest()) if content is not None else None
    if st.session_state.get("active_upload") != upload_id:
        for key in list(st.session_state):
            if key.startswith("data_"):
                del st.session_state[key]
        if upload_id is None:
            st.session_state.pop("active_upload", None)
        else:
            st.session_state["active_upload"] = upload_id
    if content is None:
        st.info("Upload an order CSV to see the dashboard, run scenarios, and evaluate a profit target.")
        with st.expander("Required CSV columns"):
            st.code(", ".join(REQUIRED), language=None)
        return
    try:
        orders, notes = load_orders(content)
    except ValueError as error:
        st.error(str(error))
        return
    dimensions = [column for column in DIMENSIONS if column in orders]
    st.sidebar.header("Filters")
    start, end = (orders["Order_Date"].min().date(), orders["Order_Date"].max().date())
    dates = st.sidebar.date_input("Order dates", value=(start, end), min_value=start, max_value=end,
                                  key="data_dates")
    choices = {
        column: st.sidebar.multiselect(DIMENSIONS[column], sorted(orders[column].unique()),
                                       placeholder="All", key=f"data_filter_{column}")
        for column in dimensions
    }
    selected = filter_orders(orders, dates, choices)
    st.sidebar.caption(f"{len(selected):,} of {len(orders):,} orders selected.")
    if selected.empty:
        st.warning("No orders match this selection. Choose a complete date range or broaden the filters.")
        return
    baseline = Baseline.from_orders(selected)
    overview, scenario, target, methods = st.tabs(["Historical performance", "What-if", "Goal seeking", "Methodology"])
    with overview:
        historical(selected, baseline, dimensions)
    with scenario:
        scenarios(baseline)
    with target:
        goal_seeking(baseline)
    with methods:
        methodology(notes)


if __name__ == "__main__":
    main()

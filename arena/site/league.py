"""The official league (home page) and the archives page.

Home: only the live derivatives portfolios, on one chart, one scale (% return), every curve counted from ONE common
start (`OFFICIAL_START_TS`). The rebasing is display only: the journal, the equity figures and the portfolio pages
keep their own base (capital of each portfolio). Archives: each retired portfolio (or group) has its own chart and
its own scale, plus the history of today's portfolios before the official start and the spot league.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from arena.site import pauses as site_pauses
from arena.site import perp as P
from arena.site import render as R
from arena.site import render_perp as RP
from arena.site.render import e, json_inline, layout, pct, short_date, tone, when

# The current lineup date: Trend Council 1x, its engine-only shadow and the carry open here; the other live
# portfolios are counted from this instant. Defined once, here.
OFFICIAL_START_TS = int(datetime(2026, 11, 28, 10, 19, tzinfo=UTC).timestamp())

SHORT = {
    P.COUNCIL_TREND_1X: "Trend Council 1x",
    P.TREND_ENGINE_1X: "Engine only 1x",
    P.CARRY: "Carry",
    "llm-perp:claude-haiku-5-5": "Haiku 5.5",
    "llm-perp:claude-sonnet-5-5": "Sonnet 5.5",
    "llm-perp:claude-opus-5-5": "Opus 5.5",
    P.BASKET: "Basket 1x",
    P.TREND: "Trend 20-day",
    P.RANDOM: "Random",
}
# Spot benchmarks get the same fixed hues as their derivatives cousins (solid lines everywhere).
SPOT_COLORS = {"benchmark:basket": "--bench-ref", "benchmark:6040": "--b-trend", "benchmark:e0065": "--b-carry", "benchmark:random": "--b-random"}


def official_start_label() -> str:
    return when(OFFICIAL_START_TS)


# ---------------------------------------------------------------------------
# Series helpers
# ---------------------------------------------------------------------------


def _sources(perp: dict[str, Any]) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """id -> (chart, series), from the derivatives chart then the councils chart."""
    out: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for league in (perp, perp.get("councils")):
        if league and league.get("chart"):
            for s in league["chart"]["series"]:
                out.setdefault(s["id"], (league["chart"], s))
    return out


def _portfolios(perp: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for league in (perp, perp.get("councils")):
        for p in (league or {}).get("portfolios", []):
            out.setdefault(p["id"], p)
    return out


def _live_ids(perp: dict[str, Any]) -> list[str]:
    pfs = _portfolios(perp)
    live = [i for i, p in pfs.items() if not p.get("archive")]
    return sorted(live, key=lambda i: (P.ORDER.index(i) if i in P.ORDER else 99, i))


def _value_at(xs: list[int], values: list[float | None], t: int) -> float | None:
    """Last known value at or before t (None before the curve exists or after it stops)."""
    last_i = max((i for i, v in enumerate(values) if v is not None), default=None)
    if last_i is None or t > xs[last_i]:
        return None
    j = None
    for i, x in enumerate(xs):
        if x > t:
            break
        if values[i] is not None:
            j = i
    return None if j is None else values[j]


def official_chart(perp: dict[str, Any]) -> dict[str, Any]:
    """The live portfolios, every curve rebased to 100 (= 0%) at OFFICIAL_START_TS. A portfolio that opened at the
    start with no snapshot yet stands at 100 (its capital) until its first reading: no curve begins mid-way."""
    src, pfs = _sources(perp), _portfolios(perp)
    ids = [i for i in _live_ids(perp) if i in src]
    grid = {OFFICIAL_START_TS}
    for chart in {id(c): c for c, _s in src.values()}.values():
        grid.update(x for x in chart["x"] if x > OFFICIAL_START_TS)
    xs = sorted(grid)
    series = []
    for pid in ids:
        chart, s = src[pid]
        base = _value_at(chart["x"], s["values"], OFFICIAL_START_TS) or 100.0
        vals: list[float | None] = []
        for x in xs:
            v = _value_at(chart["x"], s["values"], x) if x > OFFICIAL_START_TS else base
            vals.append(round((v if v is not None else base) / base * 100, 4))
        p = pfs[pid]
        series.append({"id": pid, "slug": s.get("slug"), "name": SHORT.get(pid, R.short_name(p["name"])), "kind": s["kind"], "values": vals})
    kinds = ["inception"] + ["watch"] * (len(xs) - 1)
    # Pauses of the perp leagues (same confirmations, same start): the AIs stood still while the rules traded.
    pauses = next((c["pauses"] for c, _s in src.values() if c.get("pauses")), [])
    return {"x": xs, "kinds": kinds, "series": series, "pauses": site_pauses.clip(pauses, xs)}


def _styles(chart: dict[str, Any]) -> list[dict[str, Any]]:
    """Same colours as everywhere else, solid lines."""
    sts = R._styles(chart, None, dotted_archive=False)
    for s, st in zip(chart["series"], sts, strict=True):
        st["dash"] = None
        if s["id"] in SPOT_COLORS:
            st["color"] = SPOT_COLORS[s["id"]]
        if st.get("halo"):  # the engine-only ribbon keeps its own hue (never grey: Random and Basket are)
            st["color"] = "--engine"
    return sts


# ---------------------------------------------------------------------------
# Chart component (shared by the home and the archives)
# ---------------------------------------------------------------------------


def chart_block(chart: dict[str, Any], uid: str, label: str, *, legend: bool) -> str:
    """The same figure everywhere: chart area + data block; `legend=False` keeps only the "latest" line."""
    sts = _styles(chart)
    if legend:
        keep = {**chart, "styles": sts}
        legend_html = R._legend(keep, None, uid).replace(">Live: ", ">Latest snapshot: ", 1)
    else:
        legend_html = ""  # the footer already says when the site was updated
    return (
        f'<figure class="chart-panel"><div id="chart-{uid}" class="chart-area" role="img" aria-label="{e(label)}">'
        '<noscript><p class="empty">Chart: JavaScript required. Values are in the table.</p></noscript></div>'
        f"{legend_html}</figure>"
    )


def chart_data(chart: dict[str, Any], uid: str) -> str:
    payload = {
        "x": chart["x"], "kinds": chart.get("kinds") or [], "series": chart["series"], "styles": _styles(chart),
        "short": [s["name"] if "name" in s else s["id"] for s in chart["series"]], "pauses": chart.get("pauses") or [],
        "last": "Latest snapshot", "endLabels": False, "emphasizeAi": bool(chart.get("emphasize_ai")),
    }
    return f'<script id="equity-data-{uid}" type="application/json">{json_inline(payload)}</script>'


def chart_scripts(root: str, *datas: str) -> str:
    return "\n".join(datas) + f'\n<script src="{root}vendor/uPlot.iife.min.js"></script>\n<script src="{root}assets/chart.js"></script>'


def _label(chart: dict[str, Any], what: str) -> str:
    last = "; ".join(f"{s['name']} {pct((R.last_value(s['values']) - 100) / 100) if R.last_value(s['values']) is not None else '—'}" for s in chart["series"])
    return f"Cumulative net return, {what}, from {when(chart['x'][0])} to {when(chart['x'][-1])}. Latest: {last}."


# ---------------------------------------------------------------------------
# Home
# ---------------------------------------------------------------------------


def _swatch(st: dict[str, Any]) -> str:
    return f'<span class="rk-sw c{e(st["color"])}" aria-hidden="true"></span>'


def ranking(chart: dict[str, Any], perp: dict[str, Any]) -> str:
    sts = _styles(chart)
    pfs = _portfolios(perp)
    rows = []
    for s, st in zip(chart["series"], sts, strict=True):
        p = pfs[s["id"]]
        v = R.last_value(s["values"])
        rows.append((None if v is None else v / 100 - 1, s, st, p))
    rows.sort(key=lambda r: -(r[0] if r[0] is not None else -9.0))
    vals = [None if r[0] is None else round(r[0] * 10_000) for r in rows]
    ranks = [next(j for j, w in enumerate(vals, 1) if w == v) for v in vals]  # ties share the best rank
    items = []
    for i, (ret, s, st, p) in enumerate(rows):
        rank = f"T{ranks[i]}" if vals.count(vals[i]) > 1 else str(ranks[i])
        ai = p["kind"] in ("llm", "council")
        tags = '<span class="tag tag-ai">AI</span>' if ai else '<span class="tag" title="A fixed rule, no AI: what the AIs have to beat">no AI</span>'
        items.append(
            f'<li class="rk"><span class="rk-rank">{rank}</span>{_swatch(st)}'
            f'<span class="rk-name"><a href="{RP._folder(p)}/{e(p["slug"])}.html">{e(s["name"])}</a><span class="rk-tags">{tags}</span></span>'
            f'<span class="rk-val {tone(ret)}">{pct(ret)}</span></li>'
        )
    # grid: rank, swatch, name+tags, value
    return f'<ol class="ranking" aria-label="Ranking since the official start">{"".join(items)}</ol>'


HOW = """<details class="how"><summary>How it works</summary>
<dl>
<dt>Play money, real prices</dt><dd>Orders are simulated on Kraken's public futures prices, fees included. No real euro is involved.</dd>
<dt>AI or no AI</dt><dd>The AIs (Claude Haiku, Sonnet, Opus, and the Trend Council) decide and explain each decision. The portfolios marked "no AI" are benchmarks: they follow a fixed rule (a basket held as is, a 20-day trend, random orders, a carry that earns funding, the trend engine alone). A useful AI must beat them, fees included.</dd>
<dt>Leverage</dt><dd>The Trend Council and its engine-only twin run the trend engine at scale 1: about 0.7x leverage on average, with peaks of 2 to 3x, capped at 10x by their policy. The solo AIs go up to 2x, the basket and the carry are at 1x.</dd>
<dt>One start, one scale</dt><dd>Every curve is counted from the same instant and starts at 0%. The figures in the journal and on each portfolio page keep their own base: only this display is rebased.</dd>
<dt>Everything is published</dt><dd>Decisions, reasons, guardrail refusals and a verifiable journal: see <a href="method.html">Method</a>.</dd>
</dl></details>"""


def home_page(data: dict[str, Any]) -> str:
    perp = data["perp"]
    chart = official_chart(perp)
    uid = "league"
    label = _label(chart, "of the official league")
    body = f"""
<section class="league-head" aria-labelledby="title-page">
<h1 id="title-page" class="title-page">The official league</h1>
<p class="lead-page">Do AIs beat simple rules? Play money, real Kraken prices.</p>
</section>
<section class="league-chart" aria-label="Chart of the official league">
{chart_block(chart, uid, label, legend=False)}
{R.pause_note(chart, futures=True)}
<p class="start-note">All curves start at 0% on <time datetime="{R.iso(OFFICIAL_START_TS)}">{e(official_start_label())}</time>.</p>
</section>
{ranking(chart, perp)}
<p class="league-links"><a href="archives.html">Archives</a>: retired portfolios and earlier history.</p>
{HOW}
"""
    return layout(
        title="League", body=body, root="", active="index", data=data, path="", scripts=chart_scripts("", chart_data({**chart, "emphasize_ai": True}, uid)),
        complete_title="The Arena: the official league", desc=R.DESCRIPTION_SITE,
    )  # fmt: skip


# ---------------------------------------------------------------------------
# Archives
# ---------------------------------------------------------------------------


def _clip(chart: dict[str, Any], series: list[dict[str, Any]], lo: int | None = None, hi: int | None = None, *, rebase: bool = False) -> dict[str, Any]:
    """Own chart of a group: x limited to where its curves exist, values of each curve at those instants.
    `rebase`: the group is counted from the LATEST first reading of its curves (all at 0% there), so no curve starts
    mid-chart; display only. Pauses of the league that fall inside the range are kept (drawn as a band)."""
    ends = []
    for s in series:
        idx = [i for i, v in enumerate(s["values"]) if v is not None]
        if idx:
            ends.append((chart["x"][idx[0]], chart["x"][idx[-1]]))
    if not ends:
        return {"x": [], "kinds": [], "series": [], "pauses": []}
    t0, t1 = (max if rebase else min)(a for a, _ in ends), max(b for _, b in ends)
    if lo is not None:
        t0 = max(t0, lo)
    if hi is not None:
        t1 = min(t1, hi)
    xs = [x for x in chart["x"] if t0 <= x <= t1]
    out = []
    for s in series:
        vals = [_value_at(chart["x"], s["values"], x) for x in xs]
        if rebase and xs:
            base = _value_at(chart["x"], s["values"], xs[0]) or 100.0
            vals = [None if v is None else round(v / base * 100, 4) for v in vals]
        out.append({k: v for k, v in s.items() if k not in ("values", "archive_ts")} | {"values": vals})
    pauses = [[max(a, xs[0]), min(b, xs[-1])] for a, b in chart.get("pauses") or [] if xs and b > xs[0] and a < xs[-1]]
    return {"x": xs, "kinds": ["inception"] + ["watch"] * (len(xs) - 1), "series": out, "pauses": pauses}


def _date_year(ts: int) -> str:
    return f"{short_date(ts)}, {datetime.fromtimestamp(ts, UTC).year}"


def _pct_of(p: dict[str, Any]) -> str:
    return pct(p["net_return"])


def _group_html(uid: str, title: str, meta: str, chart: dict[str, Any], more: str, what: str, tag: str = "archive") -> tuple[str, str]:
    """(section, data block) of one archive group, with its own chart and scale."""
    if len(chart["x"]) < 2 or not chart["series"]:
        return "", ""
    section = (
        f'<section class="archive-group" aria-labelledby="h-{uid}"><h2 id="h-{uid}">{e(title)} <span class="tag-archive">{e(tag)}</span></h2>'
        f'<p class="archive-meta">{meta}</p>'
        f"{chart_block(chart, uid, _label(chart, what), legend=len(chart['series']) > 1)}"
        f'<details class="more"><summary>More about this archive</summary>{more}</details></section>'
    )
    return section, chart_data(chart, uid)


def _empty_group(uid: str, title: str, meta: str, note: str, more: str) -> tuple[str, str]:
    """An archived group that never did anything: a stated empty state, no flat chart."""
    section = (
        f'<section class="archive-group" aria-labelledby="h-{uid}"><h2 id="h-{uid}">{e(title)} <span class="tag-archive">archive</span></h2>'
        f'<p class="archive-meta">{meta}</p><p class="archive-empty">{e(note)}</p>'
        f'<details class="more"><summary>More about this archive</summary>{more}</details></section>'
    )
    return section, ""


def _links(pfs: list[dict[str, Any]]) -> str:
    return " · ".join(f'<a href="{RP._folder(p)}/{e(p["slug"])}.html">{e(p["name"])}</a>' for p in pfs)


RETIRED_GROUPS: list[tuple[str, str, str, tuple[str, ...], str]] = [
    ("councils", "Haiku and Opus councils", "Overhauled into the Trend Council. The Opus council opened later: both are counted from its opening.", (P.COUNCIL, P.COUNCIL_OPUS),
     "Ten Haiku advise and a president decides, Haiku for one council, Opus for the other."),
    ("trend2x", "Trend Council 2x and its engine-only shadow", "At 2x the frozen engine lost 71.6% on 2020-2025: replaced by the 1x version.",
     (P.COUNCIL_TREND, P.TREND_ENGINE),
     "The trend engine at 2x decides, three Haiku and an Opus president can only brake; the shadow is the same engine without AI."),
    ("hunter", "Wick Hunter and its 5-minute twin", "The frozen rule was positive in 0 of 6 years on 2020-2025.", P.ROBOTS,
     "A robot without AI that plays the reversal after a wick, read every 5 seconds; its twin decides once per 5-minute slot."),
    ("fable", "Claude Fable 5.2", "Withdrawn from the solo AI league.", ("llm-perp:claude-fable-5-2",),
     "A solo AI that decided alone, betting on a rise or a decline."),
]


def archives_page(data: dict[str, Any]) -> str:
    perp = data["perp"]
    src, pfs = _sources(perp), _portfolios(perp)
    sections: list[tuple[str, str]] = []
    for uid, title, reason, ids, what in RETIRED_GROUPS:
        members = [pfs[i] for i in ids if i in pfs and i in src and pfs[i].get("archive")]
        if not members:
            continue
        ended = max(p["archive"]["ts"] for p in members)
        chart = _clip(src[members[0]["id"]][0], [src[p["id"]][1] for p in members], rebase=True)
        for s in chart["series"]:
            s["name"] = pfs[s["id"]]["name"]
        results = ", ".join(f"{p['name']} {_pct_of(p)}" for p in members)
        meta = f"Retired {e(_date_year(ended))}. {e(reason)}"
        more = f"<p>{e(what)}</p><p>Final results: {e(results)}.</p><p>{_links(members)}</p>"
        if all(not p.get("n_operations") for p in members):  # never traded: a stated empty state, not a flat line
            sections.append(_empty_group(uid, title, meta, "No result: 0 trades.", more))
            continue
        sections.append(_group_html(uid, title, meta, chart, more, title))
    # Today's solo AIs before the official start, from their common opening (the benchmarks, on a +/-20% scale that
    # would flatten them, stay in the text)
    live = [i for i in _live_ids(perp) if i in src]
    if live:
        base = src[live[0]][0]
        early = [src[i][1] for i in live if src[i][0] is base and any(x < OFFICIAL_START_TS and v is not None for x, v in zip(base["x"], src[i][1]["values"], strict=True))]
        ais = [s for s in early if s["kind"] == "llm"]
        bench = [s for s in early if s["kind"] != "llm"]
        sub = _clip(base, ais, hi=OFFICIAL_START_TS, rebase=True)
        if sub["x"] and sub["x"][-1] < OFFICIAL_START_TS:  # the history ends exactly at the official start
            sub["x"].append(OFFICIAL_START_TS)
            sub["kinds"].append("watch")
            for s in sub["series"]:
                s["values"].append(s["values"][-1])
        for s in sub["series"]:
            s["name"] = SHORT.get(s["id"], s["name"])
        meta = f"Until {e(official_start_label())}, counted from {e(when(sub['x'][0])) if sub['x'] else ''}. They continue in the official league."
        lines = []
        for s in bench:
            v = R.last_value(_clip(base, [s], hi=OFFICIAL_START_TS)["series"][0]["values"])
            if v is not None:
                lines.append(f"{SHORT.get(s['id'], s['name'])} {pct(v / 100 - 1)}")
        more = (
            "<p>Before the official start they ran with an earlier lineup. Nothing here is the journal's figure: the curves are only "
            "counted from the same instant.</p>"
            + (f"<p>Benchmarks over their own, longer period (not drawn: their scale would flatten the AIs): {e(', '.join(lines))}.</p>" if lines else "")
        )
        sections.append(_group_html("before", "Solo AIs before the official start", meta, sub, more, "of the solo AIs before the official start"))
    # Spot league
    sc = data.get("chart")
    if data.get("portfolios") and sc and sc.get("x"):
        names = {p["id"]: p["name"] for p in data["portfolios"]}
        series = [{**s, "name": names.get(s["id"], s["id"])} for s in sc["series"]]
        chart = {"x": sc["x"], "kinds": ["inception"] + ["watch"] * (len(sc["x"]) - 1), "series": series, "pauses": sc.get("pauses") or []}
        last = data.get("last_cycle_ts")
        meta = "A separate league, still running. " + (f"Last cycle {e(_date_year(last))}. " if last else "") + "Spot only, no leverage, one decision every 4 hours."
        more = (
            "<p>The same AIs buy and sell crypto with no bet on a decline, against simple rules without AI. "
            'Its decisions and their reasons stay on <a href="spot.html">the spot page</a>.</p>'
        )
        sections.append(_group_html("spot", "Spot league", meta, chart, more, "of the spot league", tag="still running"))
    sections = [x for x in sections if x[0]]
    older = " · Full league pages: " + " · ".join(
        f'<a href="{h}">{n}</a>' for h, n, ok in (("councils.html", "Councils", perp.get("councils")), ("derivatives.html", "Solo AIs", True), ("spot.html", "Spot", True)) if ok
    )
    body = (
        '<section class="league-head" aria-labelledby="title-page"><h1 id="title-page" class="title-page">Archives</h1>'
        '<p class="lead-page">Retired portfolios and earlier history. Each chart has its own scale: curves are not comparable from one chart to another.</p></section>'
        + "".join(s for s, _d in sections)
        + f'<p class="league-links"><a href="index.html">Back to the official league</a>{older}</p>'
    )
    return layout(
        title="Archives", body=body, root="", active="archives", data=data, path="archives.html",
        scripts=chart_scripts("", *(d for _s, d in sections)), complete_title="The Arena: archives", desc=R.DESCRIPTION_SITE,
    )  # fmt: skip

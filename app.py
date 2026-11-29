import html

import pandas as pd
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Tickr Ratio", page_icon="📊", layout="wide")

# ---------- Tommelfingerregler: (øvre grænse, label, tolkning) ----------
GROWTH = [(0, "Faldende", "Negativ vækst."), (.05, "Lav", "Under 5 % vækst."),
          (.15, "Middel", "5-15 % vækst."), (1e9, "Høj", "Over 15 % vækst. Tjek, om den kan holde.")]
BANDS = {
    "P/E": [(10, "Lav", "Markedet betaler under 10 gange årets overskud. Billigt, eller forventes faldende indtjening."),
            (20, "Middel", "10-20 gange årets overskud, typisk for stabile selskaber."),
            (1e9, "Høj", "Over 20 gange årets overskud. Markedet forventer typisk vækst.")],
    "P/S": [(2, "Lav", "Markedsværdien er under 2 gange omsætningen."),
            (6, "Middel", "2-6 gange omsætningen."),
            (1e9, "Høj", "Over 6 gange omsætningen. Markedet forventer høj vækst eller høje marginer.")],
    "EV/EBITDA": [(8, "Lav", "Hele virksomheden prissættes under 8x EBITDA."),
                  (14, "Middel", "8-14x EBITDA."),
                  (1e9, "Høj", "Over 14x EBITDA. Markedet forventer vækst.")],
    "Bruttomargin": [(.3, "Lav", "Under 30 % er tilbage efter varernes pris, typisk for detail og lavmargin-brancher."),
                     (.6, "Middel", "30-60 % er tilbage efter varernes pris."),
                     (1e9, "Høj", "Over 60 %, typisk for software og stærke brands.")],
    "Nettomargin": [(.05, "Lav", "Under 5 % af omsætningen bliver til overskud."),
                    (.15, "Middel", "5-15 % af omsætningen bliver til overskud."),
                    (1e9, "Høj", "Over 15 % af omsætningen bliver til overskud.")],
    "EBITDA-margin": [(.10, "Lav", "Under 10 % af omsætningen bliver til EBITDA."),
                      (.25, "Middel", "10-25 % af omsætningen bliver til EBITDA."),
                      (1e9, "Høj", "Over 25 %: stærk prisfastsættelse eller skalerbar forretning.")],
    "ROE": [(.08, "Svagt", "Under 8 % afkast på ejernes penge."),
            (.15, "Middel", "Rimeligt afkast på egenkapitalen."),
            (1e9, "Stærkt", "Over 15 %. Tjek, om det skyldes høj gæld.")],
    "NIBD/EBITDA": [(0, "Nettokasse", "Flere likvider end rentebærende gæld."),
                    (1.5, "Lav gæld", "Nettogælden kan betales på under 1,5 års EBITDA."),
                    (3, "Moderat gæld", "1,5-3 års EBITDA, typisk håndterbart."),
                    (1e9, "Høj gæld", "Over 3 års EBITDA. Sårbart over for renter og dårlige år.")],
    "Soliditetsgrad": [(.2, "Lav", "Under 20 % af aktiverne er finansieret af ejerne."),
                       (.4, "Middel", "Ejerne har finansieret 20-40 % af aktiverne."),
                       (1e9, "Høj", "Over 40 %: solid buffer.")],
}
BANDS["Forward P/E"] = BANDS["P/E"]
GROUPS = {
    "Værdiansættelse": ["P/E", "Forward P/E", "P/S", "EV/EBITDA"],
    "Vækst": ["Omsætningsvækst (seneste år)", "Forventet omsætningsvækst (i år)", "Forventet omsætningsvækst (næste år)",
              "Overskudsvækst (seneste år)", "Forventet EPS-vækst (i år)", "Forventet EPS-vækst (næste år)"],
    "Lønsomhed": ["Bruttomargin", "Nettomargin", "EBITDA-margin", "ROE"],
    "Gæld og styrke": ["NIBD/EBITDA", "Soliditetsgrad"],
}
for n in GROUPS["Vækst"]:
    BANDS[n] = GROWTH
PCT = set(GROUPS["Vækst"]) | {"ROE", "Bruttomargin", "Nettomargin", "EBITDA-margin", "Soliditetsgrad"}


def band(name, x):
    for lim, label, text in BANDS[name]:
        if x < lim:
            return label, text
    return BANDS[name][-1][1:]


def fmt(name, x):
    s = f"{x * 100:,.1f} %" if name in PCT else f"{x:,.1f}x"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def rule_text(name):
    b = BANDS[name]
    f = (lambda x: f"{x * 100:g} %") if name in PCT else (lambda x: f"{x:g}x")
    out = []
    for i, (lim, label, _) in enumerate(b):
        if i == 0:
            out.append(f"{label} <{f(lim)}")
        elif i == len(b) - 1:
            out.append(f"{label} >{f(b[i - 1][0])}")
        else:
            out.append(f"{label} {f(b[i - 1][0])}-{f(lim)}")
    return " · ".join(out)


def tone(name, label):
    if name in GROUPS["Vækst"]:
        return {"Faldende": "bad", "Lav": "wa", "Middel": "n", "Høj": "ok"}[label]
    if name in GROUPS["Værdiansættelse"]:
        return {"Lav": "n", "Middel": "n", "Høj": "wa"}[label]
    if name == "NIBD/EBITDA":
        return {"Nettokasse": "ok", "Lav gæld": "ok", "Moderat gæld": "wa", "Høj gæld": "bad"}[label]
    if name == "Soliditetsgrad" and label == "Lav":
        return "bad"
    return {"Lav": "wa", "Svagt": "bad", "Middel": "n", "Høj": "ok", "Stærkt": "ok"}[label]


def band_idx(name, x):
    return next((i for i, b in enumerate(BANDS[name]) if x < b[0]), len(BANDS[name]) - 1)


# ---------- Data ----------
def _val(df, names):
    """Første tal i rækken (nyeste år først), springer NaN over."""
    if df is None:
        return None
    for n in names:
        if n in df.index:
            for x in df.loc[n].tolist():
                if x is not None and x == x:
                    return float(x)
    return None


def _frame(t, attr):
    try:
        df = getattr(t, attr)
        return df if df is not None and not df.empty else None
    except Exception:
        return None


def _est(t, attr, row, col):
    try:
        v = float(getattr(t, attr).loc[row, col])
        return v if v == v else None
    except Exception:
        return None


def annual(inc):
    if inc is None:
        return pd.DataFrame()
    rows = {"Omsætning": ["Total Revenue", "Operating Revenue"], "Bruttoresultat": ["Gross Profit"],
            "EBITDA": ["EBITDA", "Normalized EBITDA"],
            "Nettoresultat": ["Net Income Common Stockholders", "Net Income"]}
    d = {}
    for k, names in rows.items():
        for n in names:
            if n in inc.index:
                d[k] = inc.loc[n]
                break
    df = pd.DataFrame(d)
    df.index = [str(i.year) if hasattr(i, "year") else str(i) for i in df.index]
    return df.sort_index().astype(float)


def _growth(a, col):
    if col not in a:
        return None
    s = a[col].dropna()
    return s.iloc[-1] / s.iloc[-2] - 1 if len(s) >= 2 and s.iloc[-2] > 0 else None


def _margin(a, num, den):
    if num in a and den in a:
        s = (a[num] / a[den]).replace([float("inf"), float("-inf")], float("nan")).dropna()
        if len(s):
            return float(s.iloc[-1])
    return None


@st.cache_data(ttl=3600)
def search(q):
    try:
        return [(r["symbol"], r.get("longname") or r.get("shortname") or "", r.get("exchDisp", ""))
                for r in yf.Search(q, max_results=5).quotes if r.get("quoteType") == "EQUITY"]
    except Exception:
        return []


@st.cache_data(ttl=300)
def load(sym):
    t = yf.Ticker(sym)
    try:
        info = t.info or {}
    except Exception:
        info = {}
    inc, bs = _frame(t, "income_stmt"), _frame(t, "balance_sheet")
    a = annual(inc)
    try:
        h = t.history(period="max")["Close"].dropna()
        h.index = h.index.tz_localize(None)
    except Exception:
        h = pd.Series(dtype=float)

    def fast(key):
        try:
            return t.fast_info[key]
        except Exception:
            return None

    mc = info.get("marketCap") or fast("marketCap")
    cur = info.get("currency") or fast("currency") or ""
    fin_cur = info.get("financialCurrency")
    mismatch = bool(fin_cur and cur and fin_cur != cur)
    price = float(h.iloc[-1]) if len(h) else fast("lastPrice")

    ni = _val(inc, ["Net Income Common Stockholders", "Net Income"])
    rev = _val(inc, ["Total Revenue", "Operating Revenue"])
    ebitda = _val(inc, ["EBITDA", "Normalized EBITDA"]) or info.get("ebitda")
    eq = _val(bs, ["Stockholders Equity", "Common Stock Equity"])
    ta = _val(bs, ["Total Assets"])
    nd = _val(bs, ["Net Debt"])
    if nd is None:
        debt = _val(bs, ["Total Debt"]) or info.get("totalDebt")
        cash = _val(bs, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"]) or info.get("totalCash")
        nd = debt - cash if debt is not None and cash is not None else None

    m = {}
    m["P/E"] = mc / ni if not mismatch and mc and ni and ni > 0 else info.get("trailingPE")
    fpe = info.get("forwardPE")
    if fpe is None and not mismatch and price:
        e = _est(t, "earnings_estimate", "0y", "avg")
        fpe = price / e if e and e > 0 else None
    m["Forward P/E"] = fpe
    m["P/S"] = mc / rev if not mismatch and mc and rev and rev > 0 else info.get("priceToSalesTrailing12Months")
    m["EV/EBITDA"] = (mc + nd) / ebitda if not mismatch and mc and nd is not None and ebitda and ebitda > 0 \
        else info.get("enterpriseToEbitda")
    m["Omsætningsvækst (seneste år)"] = _growth(a, "Omsætning")
    m["Forventet omsætningsvækst (i år)"] = _est(t, "revenue_estimate", "0y", "growth")
    m["Forventet omsætningsvækst (næste år)"] = _est(t, "revenue_estimate", "+1y", "growth")
    m["Overskudsvækst (seneste år)"] = _growth(a, "Nettoresultat")
    m["Forventet EPS-vækst (i år)"] = _est(t, "earnings_estimate", "0y", "growth")
    m["Forventet EPS-vækst (næste år)"] = _est(t, "earnings_estimate", "+1y", "growth")
    m["Bruttomargin"] = _margin(a, "Bruttoresultat", "Omsætning")
    m["Nettomargin"] = _margin(a, "Nettoresultat", "Omsætning")
    m["EBITDA-margin"] = ebitda / rev if ebitda is not None and rev and rev > 0 else info.get("ebitdaMargins")
    m["ROE"] = ni / eq if ni is not None and eq and eq > 0 else info.get("returnOnEquity")
    m["NIBD/EBITDA"] = nd / ebitda if nd is not None and ebitda and ebitda > 0 else None
    m["Soliditetsgrad"] = eq / ta if eq is not None and ta and ta > 0 else None

    notes = []
    if not info:
        notes.append("Yahoo gav ikke selskabsoplysninger, så nøgletal er beregnet ud fra regnskaberne. Forventninger kan mangle.")
    if not fin_cur and mc:
        notes.append("Børsvaluta og regnskabsvaluta kunne ikke sammenlignes. Tjek P/E, P/S og EV/EBITDA, hvis selskabet regner i en anden valuta end aktiekursen.")
    return {"name": info.get("longName") or info.get("shortName") or sym, "cur": cur, "m": m,
            "annual": a, "price": h, "notes": notes}


# ---------- Design ----------
COLORS = ["#0E7C86", "#E07A1F", "#6D4AC4"]  # én farve pr. selskab
CSS = """
<style>
footer{visibility:hidden}
.block-container{max-width:1100px;padding-top:1.5rem}
.hero{background:linear-gradient(120deg,#12263A 0%,#0E7C86 100%);border-radius:16px;padding:26px 30px;margin-bottom:22px}
.hero .t{color:#fff;font-size:2rem;font-weight:700;line-height:1.1;margin:0}
.hero .s{color:#CFE6EA;margin:6px 0 0;font-size:1rem}
.lbl{font-weight:600;font-size:.9rem;padding-left:8px;margin-bottom:4px;border-left:4px solid}
.wrap{overflow-x:auto;margin-bottom:18px}
.tbl{width:100%;border-collapse:separate;border-spacing:0;background:#fff;border:1px solid #DCE4EB;border-radius:12px;overflow:hidden;color:#12263A;font-size:.92rem}
.tbl th{background:#EEF3F7;text-align:left;padding:10px 12px;font-weight:700;white-space:nowrap}
.tbl td{padding:9px 12px;border-top:1px solid #E6EDF2;vertical-align:middle}
.tbl tr.g td{background:#12263A;color:#fff;font-weight:700;border-top:0;padding:8px 12px}
.tbl td.m{font-weight:600}
.tbl td.r{color:#5B6B7A;font-size:.8rem}
.v{font-weight:700;margin-right:6px;white-space:nowrap}
.pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:.75rem;font-weight:700;white-space:nowrap}
.pill.ok{background:#DDF3E8;color:#14623F}.pill.wa{background:#FBEBCB;color:#7A5206}
.pill.bad{background:#F8DADD;color:#9B2C38}.pill.n{background:#E1ECF5;color:#2C5878}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;margin-bottom:12px}
.card{background:#fff;border:1px solid #DCE4EB;border-radius:12px;padding:14px 16px;color:#12263A}
.card .n{font-weight:600;color:#5B6B7A;font-size:.85rem}
.card .big{font-size:1.7rem;font-weight:700;margin:2px 0 6px}
.card p{margin:8px 0 0;font-size:.88rem}
.seg{display:flex;gap:4px;margin-top:8px}
.seg i{flex:1;height:6px;border-radius:3px;background:#DCE4EB}
.seg i.ok{background:#1E8E5A}.seg i.wa{background:#D9961A}.seg i.bad{background:#C8434F}.seg i.n{background:#4F86AE}
.note{color:#5B6B7A;font-size:.82rem;margin-top:8px}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)
esc = html.escape


def pill(name, v):
    label = band(name, v)[0]
    return f'<span class="pill {tone(name, label)}">{esc(label)}</span>'


def table_html(data):
    n = len(data)
    h = "<tr><th></th>" + "".join(
        f'<th style="border-bottom:3px solid {COLORS[i]}">{esc(s)}</th>' for i, s in enumerate(data)) + "<th>Tommelfingerregel</th></tr>"
    rows = ""
    for g, names in GROUPS.items():
        rows += f'<tr class="g"><td colspan="{n + 2}">{g}</td></tr>'
        for k in names:
            cells = ""
            for d in data.values():
                v = d["m"].get(k)
                cells += "<td>–</td>" if v is None else f'<td><span class="v">{fmt(k, v)}</span>{pill(k, v)}</td>'
            rows += f'<tr><td class="m">{k}</td>{cells}<td class="r">{esc(rule_text(k))}</td></tr>'
    return f'<div class="wrap"><table class="tbl">{h}{rows}</table></div>'


def cards_html(m):
    out = ""
    for k, v in m.items():
        if v is None:
            continue
        label, text = band(k, v)
        t, idx = tone(k, label), band_idx(k, v)
        seg = "".join(f'<i class="{t if i == idx else ""}"></i>' for i in range(len(BANDS[k])))
        out += (f'<div class="card"><div class="n">{k}</div><div class="big">{fmt(k, v)}</div>'
                f'{pill(k, v)}<div class="seg">{seg}</div><p>{esc(text)}</p></div>')
    return f'<div class="cards">{out}</div>'


# ---------- Brugerflade ----------
st.markdown('<div class="hero"><p class="t">Tickr Ratio</p>'
            '<p class="s">Sammenlign selskaber og få nøgletallene forklaret på almindeligt sprog.</p></div>',
            unsafe_allow_html=True)

cols = st.columns(3)
syms = []
for i, c in enumerate(cols):
    with c:
        st.markdown(f'<div class="lbl" style="border-color:{COLORS[i]}">Selskab {i + 1}'
                    f'{"" if i == 0 else " (valgfri)"}</div>', unsafe_allow_html=True)
        q = st.text_input(f"Selskab {i + 1}", key=f"q{i}", label_visibility="collapsed",
                          placeholder=["fx Novo Nordisk", "fx DSV", "fx NOVO-B.CO"][i])
        if q:
            hits = search(q) or [(q.upper(), "Direkte ticker", "")]
            s = st.radio("Vælg", hits, key=f"s{i}", label_visibility="collapsed",
                         format_func=lambda h: f"{h[0]}  {h[1]} {h[2]}".strip())[0]
            if s not in syms:
                syms.append(s)
if not syms:
    st.info("Skriv et selskab ovenfor for at komme i gang.")
    st.stop()

data = {}
for s in syms:
    try:
        data[s] = load(s)
    except Exception as e:
        st.error(f"Kunne ikke hente data for {s}: {e}")
if not data:
    st.stop()
cmap = {s: COLORS[i] for i, s in enumerate(data)}
for s, d in data.items():
    for n in d["notes"]:
        st.info(f"{s}: {n}")

tab1, tab2 = st.tabs(["Nøgletal", "Grafer"])

with tab1:
    st.markdown(table_html(data), unsafe_allow_html=True)
    st.markdown("#### Tolkning")
    pick = st.pills("Selskab", list(data), selection_mode="single", default=list(data)[0],
                    key="pick", label_visibility="collapsed") or list(data)[0]
    st.markdown(f"**{esc(data[pick]['name'])}**")
    st.markdown(cards_html(data[pick]["m"]), unsafe_allow_html=True)
    st.markdown('<div class="note">Data fra Yahoo Finance via yfinance. Gæld inkluderer typisk leasing. Forventninger er '
                'analytikerestimater og kan mangle for mindre selskaber. Tolkningerne er generelle tommelfingerregler, '
                'og branchen betyder meget. Tjek altid mod årsrapporten. Ikke investeringsrådgivning.</div>',
                unsafe_allow_html=True)

with tab2:
    st.markdown("#### Kursudvikling (indekseret til 100)")
    per = st.pills("Periode", ["1 år", "5 år", "Maks"], selection_mode="single", default="1 år",
                   key="per", label_visibility="collapsed") or "1 år"
    px = pd.concat({s: d["price"] for s, d in data.items() if len(d["price"])}, axis=1).sort_index().ffill()
    if not px.empty:
        days = {"1 år": 365, "5 år": 5 * 365}.get(per)
        if days:
            px = px[px.index >= px.index.max() - pd.Timedelta(days=days)]
        px = px.apply(lambda c: c / c.dropna().iloc[0] * 100)
        st.line_chart(px, color=[cmap[c] for c in px.columns])
    else:
        st.caption("Ingen kursdata fundet.")

    st.markdown("#### Udvikling pr. år")
    what = st.pills("Vis", ["Omsætning", "Nettoresultat", "EBITDA", "Bruttomargin", "Nettomargin", "EBITDA-margin"],
                    selection_mode="single", default="Omsætning", key="what", label_visibility="collapsed") or "Omsætning"
    ratio = {"Bruttomargin": ("Bruttoresultat", "Omsætning"), "Nettomargin": ("Nettoresultat", "Omsætning"),
             "EBITDA-margin": ("EBITDA", "Omsætning")}
    ser = {}
    for s, d in data.items():
        a = d["annual"]
        if what in ratio:
            n_, d_ = ratio[what]
            if n_ in a and d_ in a:
                ser[s] = a[n_] / a[d_] * 100
        elif what in a:
            ser[s] = a[what] / 1e6
    if ser:
        chart = pd.DataFrame(ser).sort_index()
        (st.line_chart if what in ratio else st.bar_chart)(chart, color=[cmap[c] for c in chart.columns])
        st.caption("Procent." if what in ratio else "Mio. i selskabets regnskabsvaluta, så tal er ikke direkte sammenlignelige på tværs af valutaer.")
    else:
        st.caption("Ingen regnskabsdata fundet.")

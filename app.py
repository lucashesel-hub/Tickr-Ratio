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
                for r in yf.Search(q, max_results=8).quotes if r.get("quoteType") == "EQUITY"]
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


# ---------- Brugerflade ----------
st.title("Tickr Ratio")
st.caption("Skriv op til tre selskaber (navn eller ticker) og sammenlign deres nøgletal og udvikling.")

cols = st.columns(3)
syms = []
for i, c in enumerate(cols):
    with c:
        q = st.text_input(f"Selskab {i + 1}" + ("" if i == 0 else " (valgfri)"), key=f"q{i}",
                          placeholder=["fx Novo Nordisk", "fx DSV", "fx NOVO-B.CO"][i])
        if q:
            hits = search(q) or [(q.upper(), "Direkte ticker", "")]
            s = st.selectbox("Vælg", hits, key=f"s{i}", label_visibility="collapsed",
                             format_func=lambda h: f"{h[0]}  {h[1]} {h[2]}")[0]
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
for s, d in data.items():
    for n in d["notes"]:
        st.info(f"{s}: {n}")

tab1, tab2 = st.tabs(["Nøgletal", "Grafer"])

with tab1:
    for g, names in GROUPS.items():
        st.markdown(f"**{g}**")
        df = pd.DataFrame({s: [f"{fmt(k, d['m'][k])} ({band(k, d['m'][k])[0]})" if d["m"].get(k) is not None else "–"
                               for k in names] for s, d in data.items()}, index=names)
        df["Tommelfingerregel"] = [rule_text(k) for k in names]
        st.table(df)
    st.markdown("**Tolkning**")
    pick = st.selectbox("Se tolkning for", list(data), format_func=lambda s: f"{data[s]['name']} ({s})")
    shown = {k: v for k, v in data[pick]["m"].items() if v is not None}
    c2 = st.columns(2)
    for i, (k, v) in enumerate(shown.items()):
        label, text = band(k, v)
        with c2[i % 2].container(border=True):
            st.metric(k, fmt(k, v))
            st.markdown(f"**{label}**. {text}")
    st.caption("Data fra Yahoo Finance via yfinance. Gæld inkluderer typisk leasing. Forventninger er analytikerestimater og kan mangle "
               "for mindre selskaber. Tolkningerne er generelle tommelfingerregler, og branchen betyder meget. "
               "Tjek altid mod årsrapporten. Ikke investeringsrådgivning.")

with tab2:
    st.markdown("**Kursudvikling (indekseret til 100)**")
    per = st.radio("Periode", ["1 år", "5 år", "Maks"], horizontal=True)
    px = pd.concat({s: d["price"] for s, d in data.items() if len(d["price"])}, axis=1).sort_index().ffill()
    if not px.empty:
        days = {"1 år": 365, "5 år": 5 * 365}.get(per)
        if days:
            px = px[px.index >= px.index.max() - pd.Timedelta(days=days)]
        st.line_chart(px.apply(lambda c: c / c.dropna().iloc[0] * 100))
    else:
        st.caption("Ingen kursdata fundet.")

    st.markdown("**Udvikling pr. år**")
    what = st.selectbox("Vis", ["Omsætning", "Nettoresultat", "EBITDA", "Bruttomargin", "Nettomargin", "EBITDA-margin"])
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
        (st.line_chart if what in ratio else st.bar_chart)(chart)
        st.caption("Procent." if what in ratio else "Mio. i selskabets regnskabsvaluta, så tal er ikke direkte sammenlignelige på tværs af valutaer.")
    else:
        st.caption("Ingen regnskabsdata fundet.")

import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Nøgletal på almindeligt dansk", page_icon="📊")

# (øvre grænse, label, tolkning). Generelle tommelfingerregler, brancheforskelle ignoreres.
BANDS = {
    "P/E": [(10, "Lav", "Markedet betaler under 10 gange årets overskud. Billigt, eller forventes faldende indtjening."),
            (20, "Middel", "10-20 gange årets overskud, typisk for stabile selskaber."),
            (1e9, "Høj", "Over 20 gange årets overskud. Markedet forventer typisk vækst.")],
    "ROE": [(.08, "Svagt", "Under 8 % afkast på ejernes penge."),
            (.15, "Middel", "Rimeligt afkast på egenkapitalen."),
            (1e9, "Stærkt", "Over 15 %. Tjek, om det skyldes høj gæld.")],
    "EBITDA-margin": [(.10, "Lav", "Under 10 % af omsætningen bliver til EBITDA."),
                      (.25, "Middel", "10-25 % af omsætningen bliver til EBITDA."),
                      (1e9, "Høj", "Over 25 %: stærk prisfastsættelse eller skalerbar forretning.")],
    "NIBD/EBITDA": [(0, "Nettokasse", "Flere likvider end rentebærende gæld."),
                    (1.5, "Lav gæld", "Nettogælden kan betales på under 1,5 års EBITDA."),
                    (3, "Moderat gæld", "1,5-3 års EBITDA, typisk håndterbart."),
                    (1e9, "Høj gæld", "Over 3 års EBITDA. Sårbart over for renter og dårlige år.")],
    "Soliditetsgrad": [(.2, "Lav", "Under 20 % af aktiverne er finansieret af ejerne."),
                       (.4, "Middel", "Ejerne har finansieret 20-40 % af aktiverne."),
                       (1e9, "Høj", "Over 40 %: solid buffer.")],
    "EV/EBITDA": [(8, "Lav", "Hele virksomheden prissættes under 8x EBITDA."),
                  (14, "Middel", "8-14x EBITDA."),
                  (1e9, "Høj", "Over 14x EBITDA. Markedet forventer vækst.")],
}
PCT = {"ROE", "EBITDA-margin", "Soliditetsgrad"}


def band(name, x):
    for lim, label, text in BANDS[name]:
        if x < lim:
            return label, text
    return BANDS[name][-1][1:]


def fmt(name, x):
    s = f"{x * 100:,.1f} %" if name in PCT else f"{x:,.1f}x"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


@st.cache_data(ttl=3600)
def search(q):
    try:
        return [(r["symbol"], r.get("longname") or r.get("shortname") or "", r.get("exchDisp", ""))
                for r in yf.Search(q, max_results=8).quotes if r.get("quoteType") == "EQUITY"]
    except Exception:
        return []


@st.cache_data(ttl=3600)
def load(sym):
    t = yf.Ticker(sym)
    info = t.info
    ebitda, debt, cash = info.get("ebitda"), info.get("totalDebt"), info.get("totalCash")
    out = {"P/E": info.get("trailingPE"), "ROE": info.get("returnOnEquity"),
           "EBITDA-margin": info.get("ebitdaMargins"), "EV/EBITDA": info.get("enterpriseToEbitda")}
    out["NIBD/EBITDA"] = (debt - cash) / ebitda if None not in (ebitda, debt, cash) and ebitda > 0 else None
    try:
        bs = t.balance_sheet
        out["Soliditetsgrad"] = bs.loc["Stockholders Equity"].iloc[0] / bs.loc["Total Assets"].iloc[0]
    except Exception:
        out["Soliditetsgrad"] = None
    return info.get("longName", sym), info.get("currency", ""), out


st.title("Nøgletal på almindeligt dansk")
q = st.text_input("Virksomhed eller ticker", placeholder="fx Novo Nordisk, DSV eller NOVO-B.CO")
if q:
    hits = search(q) or [(q.upper(), "Direkte ticker", "")]
    sym = st.selectbox("Vælg selskab", hits, format_func=lambda h: f"{h[0]}  {h[1]} {h[2]}")[0]
    try:
        name, cur, m = load(sym)
    except Exception as e:
        st.error(f"Kunne ikke hente data for {sym}: {e}")
        st.stop()
    st.subheader(f"{name} ({sym})")
    shown = {k: v for k, v in m.items() if v is not None}
    if not shown:
        st.warning("Ingen nøgletal fundet. Prøv en anden ticker.")
    cols = st.columns(2)
    for i, (k, v) in enumerate(shown.items()):
        label, text = band(k, v)
        with cols[i % 2].container(border=True):
            st.metric(k, fmt(k, v))
            st.markdown(f"**{label}**. {text}")
    missing = [k for k in m if k not in shown]
    if missing:
        st.caption("Ikke tilgængelig fra datakilden: " + ", ".join(missing))
    st.caption("Data fra Yahoo Finance via yfinance, nøgletal baseret på seneste 12 måneder/årsregnskab. "
               "Gæld inkluderer typisk leasingforpligtelser, så NIBD kan afvige fra selskabets egne tal. "
               "Tjek altid mod årsrapporten. Tolkningerne er generelle tommelfingerregler. Ikke investeringsrådgivning.")

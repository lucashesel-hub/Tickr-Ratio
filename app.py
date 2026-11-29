import html

import pandas as pd
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Tickr Ratio", layout="wide")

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
COLORS = ["#5EC4FF", "#FFB86B", "#D0A9FF"]  # én farve pr. selskab
EXPL = {
    "P/E": "Markedsværdi / nettoresultat: hvor mange års overskud du betaler for aktien.",
    "Forward P/E": "Kurs / forventet overskud pr. aktie de næste 12 måneder.",
    "P/S": "Markedsværdi / omsætning.",
    "EV/EBITDA": "Virksomhedsværdi (markedsværdi + nettogæld) / EBITDA.",
    "Omsætningsvækst (seneste år)": "Ændring i omsætning fra forrige til seneste regnskabsår.",
    "Forventet omsætningsvækst (i år)": "Analytikernes forventede omsætningsvækst i indeværende år.",
    "Forventet omsætningsvækst (næste år)": "Analytikernes forventede omsætningsvækst næste år.",
    "Overskudsvækst (seneste år)": "Ændring i nettoresultat fra forrige til seneste regnskabsår.",
    "Forventet EPS-vækst (i år)": "Analytikernes forventede vækst i overskud pr. aktie i indeværende år.",
    "Forventet EPS-vækst (næste år)": "Analytikernes forventede vækst i overskud pr. aktie næste år.",
    "Bruttomargin": "Bruttoresultat / omsætning.",
    "Nettomargin": "Nettoresultat / omsætning.",
    "EBITDA-margin": "EBITDA / omsætning.",
    "ROE": "Nettoresultat / egenkapital: afkast på ejernes penge.",
    "NIBD/EBITDA": "Nettorentebærende gæld / EBITDA: hvor mange år indtjeningen skal bruges på gælden.",
    "Soliditetsgrad": "Egenkapital / samlede aktiver.",
}
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&display=swap');
:root{--bg:#0A1A2F;--sf:#10253F;--sf2:#15304F;--ln:#1E3A5C;--h:#F5F8FC;--tx:#A9B6C6;--mu:#7F90A3;--pr:#3B82F6}
.stApp{background:var(--bg)}
header[data-testid="stHeader"]{background:transparent}
footer{visibility:hidden}
.stApp,.stApp p,.stApp label,.stApp li,.stApp td,.stApp th,.stApp button,.stApp input,.stApp h1,.stApp h2,.stApp h3,.stApp h4{font-family:Inter,system-ui,sans-serif}
.stApp p,.stApp li,.stApp label{color:var(--tx)}
.block-container{max-width:1100px;padding-top:2.2rem}
.hero{margin:0 0 28px}
.hero .t{color:var(--h);font-size:2.8rem;font-weight:600;letter-spacing:-.02em;line-height:1.1}
.hero .s{color:var(--tx);font-size:1.05rem;margin-top:8px}
.h2{color:var(--h);font-size:1.6rem;font-weight:600;letter-spacing:-.01em;margin:34px 0 14px}
.lbl{color:var(--h);font-weight:600;font-size:.95rem;padding-left:10px;margin-bottom:6px;border-left:3px solid}
div[data-testid="stTextInputRootElement"]{background:var(--sf);border:1px solid var(--ln);border-radius:8px}
div[data-testid="stTextInputRootElement"] input{color:var(--h);padding:.7rem .8rem}
button[data-testid="stBaseButton-pills"],button[data-testid="stBaseButton-pillsActive"]{border:0;border-radius:8px;padding:.6rem 1.2rem;min-height:0;font-weight:500;box-shadow:none}
button[data-testid="stBaseButton-pills"]{background:var(--sf2);color:var(--tx)}
button[data-testid="stBaseButton-pills"]:hover{background:#1B3B60;color:var(--h)}
button[data-testid="stBaseButton-pillsActive"]{background:var(--pr);color:#fff;font-weight:600}
button[data-testid^="stBaseButton-pills"] *{color:inherit}
.wrap{overflow-x:auto}
.tbl{width:100%;border-collapse:collapse;min-width:640px}
.tbl th,.tbl td{padding:13px 14px;text-align:left;vertical-align:middle}
.tbl td{border-bottom:1px solid var(--ln)}
.tbl th{padding-bottom:6px}
.tbl th.rt{color:var(--mu);font-weight:500;font-size:.8rem}
.chip{display:inline-block;padding:9px 20px;border-radius:8px;color:var(--bg);font-weight:600;font-size:.95rem}
.tbl tr.g td{border:0;padding:34px 14px 8px;color:var(--h);font-size:1.2rem;font-weight:600;letter-spacing:-.01em}
.tbl td.m{width:27%;color:#D5DEE8;font-size:.95rem}
.q{display:inline-block;margin-left:8px;width:16px;height:16px;line-height:16px;text-align:center;border-radius:50%;background:var(--sf2);color:var(--mu);font-size:.65rem;cursor:help}
.num{font-size:1.12rem;font-weight:600}
.tag{display:block;margin-top:3px;font-size:.75rem;color:var(--mu)}
.tag::before{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:6px;vertical-align:middle;background:currentColor}
.tag.ok{color:#4ADE80}.tag.wa{color:#FBBF24}.tag.bad{color:#F87171}.tag.n{color:#7DA7D9}
.tbl td.r{color:var(--mu);font-size:.8rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}
.card{background:var(--sf);border:1px solid var(--ln);border-radius:12px;padding:18px 20px}
.card .n{color:var(--mu);font-size:.85rem}
.card .big{color:var(--h);font-size:1.8rem;font-weight:600;letter-spacing:-.02em;margin:4px 0 2px}
.card p{margin:10px 0 0;font-size:.9rem;line-height:1.5;color:var(--tx)}
.seg{display:flex;gap:4px;margin-top:10px}
.seg i{flex:1;height:5px;border-radius:3px;background:var(--ln)}
.seg i.ok{background:#4ADE80}.seg i.wa{background:#FBBF24}.seg i.bad{background:#F87171}.seg i.n{background:#7DA7D9}
.note{color:var(--mu);font-size:.82rem;margin-top:22px;max-width:80ch}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)
esc = html.escape


def tag(name, v):
    label = band(name, v)[0]
    return f'<span class="tag {tone(name, label)}">{esc(label)}</span>'


def table_html(data):
    n = len(data)
    h = "<tr><th></th>" + "".join(f'<th><span class="chip" style="background:{COLORS[i]}">{esc(s)}</span></th>'
                                   for i, s in enumerate(data)) + '<th class="rt">Typisk niveau</th></tr>'
    rows = ""
    for g, names in GROUPS.items():
        rows += f'<tr class="g"><td colspan="{n + 2}">{g}</td></tr>'
        for k in names:
            cells = ""
            for i, d in enumerate(data.values()):
                v = d["m"].get(k)
                cells += ('<td><span class="num" style="color:var(--mu)">–</span></td>' if v is None else
                          f'<td><span class="num" style="color:{COLORS[i]}">{fmt(k, v)}</span>{tag(k, v)}</td>')
            rows += (f'<tr><td class="m">{k}<span class="q" title="{esc(EXPL[k])}">?</span></td>{cells}'
                     f'<td class="r">{esc(rule_text(k))}</td></tr>')
    return f'<div class="wrap"><table class="tbl">{h}{rows}</table></div>'


def cards_html(m):
    out = ""
    for k, v in m.items():
        if v is None:
            continue
        label, text = band(k, v)
        t, idx = tone(k, label), band_idx(k, v)
        seg = "".join(f'<i class="{t if i == idx else ""}"></i>' for i in range(len(BANDS[k])))
        out += (f'<div class="card"><div class="n">{k}</div><div class="big">{fmt(k, v)}</div>{tag(k, v)}'
                f'<div class="seg">{seg}</div><p>{esc(text)}</p></div>')
    return f'<div class="cards">{out}</div>'


# ---------- Brugerflade ----------
st.markdown('<div class="hero"><div class="t">Tickr Ratio</div>'
            '<div class="s">Sammenlign selskaber og få nøgletallene forklaret på almindeligt sprog.</div></div>',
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
            opts = [h[0] for h in hits]
            lab = {h[0]: f"{h[0]}  {h[1]}".strip() for h in hits}
            s = st.pills("Vælg", opts, selection_mode="single", default=opts[0], key=f"s{i}",
                         format_func=lambda x, lab=lab: lab[x], label_visibility="collapsed") or opts[0]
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
    st.markdown('<div class="h2">Tolkning</div>', unsafe_allow_html=True)
    pick = st.pills("Selskab", list(data), selection_mode="single", default=list(data)[0],
                    key="pick", label_visibility="collapsed") or list(data)[0]
    st.markdown(f'<div class="lbl" style="border-color:{cmap[pick]};margin-top:16px">{esc(data[pick]["name"])}</div>'
                f'{cards_html(data[pick]["m"])}', unsafe_allow_html=True)
    st.markdown('<div class="note">Data fra Yahoo Finance via yfinance. Gæld inkluderer typisk leasing. Forventninger er '
                'analytikerestimater og kan mangle for mindre selskaber. Tolkningerne er generelle tommelfingerregler, '
                'og branchen betyder meget. Tjek altid mod årsrapporten. Ikke investeringsrådgivning.</div>',
                unsafe_allow_html=True)

with tab2:
    st.markdown('<div class="h2">Kursudvikling</div>', unsafe_allow_html=True)
    per = st.pills("Periode", ["1 år", "5 år", "10 år", "Maks"], selection_mode="single", default="10 år",
                   key="per", label_visibility="collapsed") or "10 år"
    px = pd.concat({s: d["price"] for s, d in data.items() if len(d["price"])}, axis=1).sort_index().ffill()
    if not px.empty:
        days = {"1 år": 365, "5 år": 5 * 365, "10 år": 10 * 365}.get(per)
        if days:
            px = px[px.index >= px.index.max() - pd.Timedelta(days=days)]
        px = px.apply(lambda c: c / c.dropna().iloc[0] * 100)
        st.line_chart(px, color=[cmap[c] for c in px.columns])
        st.caption("Indekseret til 100 ved periodens start.")
    else:
        st.caption("Ingen kursdata fundet.")

    st.markdown('<div class="h2">Udvikling pr. år</div>', unsafe_allow_html=True)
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
        st.caption(("Procent." if what in ratio else "Mio. i selskabets regnskabsvaluta, så tal er ikke direkte sammenlignelige på tværs af valutaer.")
                   + " Yahoo Finance leverer typisk kun de seneste 4 regnskabsår.")
    else:
        st.caption("Ingen regnskabsdata fundet.")

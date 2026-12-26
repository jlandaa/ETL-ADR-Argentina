import logging
import os
import tempfile
from datetime import UTC, datetime

import matplotlib.pyplot as plt
import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from fpdf import FPDF
from matplotlib.ticker import StrMethodFormatter
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

import analytics
import ETL_ADR_Argentina as etl

st.set_page_config(
    page_title="Análisis de ADRs Argentinos",
    page_icon="📊",
    layout="wide",
)

logging.basicConfig(
    filename="etl_process.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)

st.markdown(
    """
    <style>
        .block-container {
            padding-top: 2rem;
            padding-bottom: 2rem;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

# 1. Configuración de Base de Datos
DB_FILE = "adr_argentina.db"
DB_URL = f"sqlite:///{DB_FILE}"
DATA_TTL_HOURS = 24
engine = create_engine(DB_URL)


def _has_existing_market_table() -> bool:
    if not os.path.exists(DB_FILE):
        return False
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='market_data'")
            )
            return result.fetchone() is not None
    except SQLAlchemyError:
        return False


# 2. Funciones cacheadas
@st.cache_data(ttl=3600)
def load_data() -> pd.DataFrame:
    query = "SELECT * FROM market_data"
    with engine.connect() as conn:
        return pd.read_sql(query, conn)


@st.cache_data
def convert_df(df_in: pd.DataFrame) -> bytes:
    return df_in.to_csv(index=False).encode("utf-8")


@st.cache_data(ttl=3600)
def calcular_markowitz_cached(returns_pivot: pd.DataFrame, risk_free_rate: float) -> dict:
    return analytics.optimizar_portafolio_markowitz(
        returns_pivot=returns_pivot,
        risk_free_rate=risk_free_rate,
        num_portfolios=5000,
        seed=42,
    )


@st.cache_data
def generar_tear_sheet(
    weights_pct: dict[str, float],
    capital: float,
    valor_final: float,
    rentabilidad: float,
    df_plot: pd.DataFrame,
    moneda: str,
) -> bytes:
    pdf = FPDF()
    pdf.add_page()

    pdf.set_font("helvetica", "B", 16)
    pdf.cell(
        0,
        10,
        "Tear Sheet - Portafolio ADRs Argentinos",
        new_x="LMARGIN",
        new_y="NEXT",
        align="C",
    )
    pdf.ln(4)

    fecha_inicio = df_plot["Date"].min().strftime("%Y-%m-%d")
    fecha_fin = df_plot["Date"].max().strftime("%Y-%m-%d")
    asignacion_str = " | ".join(f"{t}: {w:.1f}%" for t, w in weights_pct.items())

    pdf.set_font("helvetica", "", 11)
    resumen_lineas = [
        f"Período analizado: {fecha_inicio} al {fecha_fin}",
        f"Composición normalizada: {asignacion_str}",
        f"Moneda de análisis: {moneda}",
        f"Capital Inicial Simulado: ${capital:,.2f}",
        f"Valor Final del Portafolio: ${valor_final:,.2f}",
        f"Rentabilidad Acumulada: {rentabilidad:+.2f}%",
    ]
    for linea in resumen_lineas:
        pdf.multi_cell(0, 7, linea, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)

    col_capital = f"Capital ({moneda})"
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot(df_plot["Date"], df_plot[col_capital], color="#00b4d8", linewidth=2)
    ax.fill_between(df_plot["Date"], df_plot[col_capital], color="#00b4d8", alpha=0.25)
    ax.axhline(
        capital,
        color="#64748b",
        linestyle="--",
        linewidth=1.2,
        label=f"Capital inicial (${capital:,.0f})",
    )
    ax.set_title(f"Evolución del Capital en {moneda}", fontsize=10, loc="left")
    ax.set_ylim(bottom=0)
    ax.yaxis.set_major_formatter(StrMethodFormatter("${x:,.0f}"))
    ax.legend(frameon=False, loc="upper left", fontsize=8)
    ax.grid(True, linestyle="--", alpha=0.5)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.autofmt_xdate()

    with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmpfile:
        tmp_path = tmpfile.name

    try:
        fig.savefig(tmp_path, format="png", dpi=200, bbox_inches="tight")
        pdf.image(tmp_path, x=15, w=180)
    finally:
        plt.close(fig)
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    pdf.ln(6)
    pdf.set_font("helvetica", "I", 9)
    pdf.set_text_color(100, 116, 139)
    emitido_utc = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    pdf.cell(
        0,
        6,
        f"Generado automáticamente por ETL-ADR-Argentina el {emitido_utc}",
        new_x="LMARGIN",
        new_y="NEXT",
        align="R",
    )

    return bytes(pdf.output())


# 3. Lógica de Control de Datos (Auto-ETL y Refresco por Antigüedad)
def run_etl_update(force: bool = False) -> None:
    has_table = _has_existing_market_table()
    needs_refresh = force or etl.necesita_actualizacion(DB_URL, max_age_hours=DATA_TTL_HOURS)

    if not needs_refresh:
        logging.info("Base de datos vigente (< %dh). Inicializando Dashboard.", DATA_TTL_HOURS)
        return

    msg = (
        "🔄 Actualizando cotizaciones desde Yahoo Finance..."
        if has_table
        else "📊 Generando base de datos financiera por primera vez..."
    )
    with st.spinner(msg):
        logging.info("Ejecutando pipeline ETL (force=%s, has_table=%s).", force, has_table)
        raw = etl.extract()
        if raw is None:
            logging.error("Fallo en extracción desde Yahoo Finance.")
            if has_table:
                st.warning(
                    "⚠️ No se pudo contactar a Yahoo Finance. "
                    "Se muestran los últimos datos persistidos en SQLite."
                )
                return
            st.error("No se pudieron obtener datos de la API de Yahoo Finance.")
            st.stop()

        try:
            transformed = etl.transform(raw)
        except ValueError as exc:
            logging.error("Error de transformación ETL: %s", exc)
            if has_table:
                st.warning(f"⚠️ Error al transformar nuevos datos ({exc}). Se conserva la base.")
                return
            st.error(f"Error al procesar los datos descargados: {exc}")
            st.stop()

        es_valido, errores = etl.validar_datos_etl(transformed)
        if not es_valido:
            logging.error("Data Quality Gate fallido: %s", errores)
            if has_table:
                st.warning(
                    f"⚠️ Validación de calidad rechazada ({'; '.join(errores)}). "
                    "Se conserva la última base válida."
                )
                return
            st.error(f"Error de calidad de datos: {'; '.join(errores)}")
            st.stop()

        etl.load(transformed, db_url=DB_URL)
        load_data.clear()
        calcular_markowitz_cached.clear()
        logging.info("Proceso ETL finalizado con éxito. Datos cargados en SQLite.")


run_etl_update()

# --- INTERFAZ DEL DASHBOARD ---
st.title("📊 Análisis de ADRs Argentinos")

df = load_data()
df["Date"] = pd.to_datetime(df["Date"])

# --- CONTROLES EN EL SIDEBAR ---
st.sidebar.header("⚙️ Filtros del Dashboard")

if "processed_at" in df.columns and not df["processed_at"].dropna().empty:
    last_sync = pd.to_datetime(df["processed_at"], utc=True, errors="coerce").max()
    if pd.notna(last_sync):
        st.sidebar.caption(f"🕒 Última actualización: {last_sync.strftime('%Y-%m-%d %H:%M UTC')}")

if st.sidebar.button("🔄 Actualizar datos ahora"):
    run_etl_update(force=True)
    st.rerun()

st.sidebar.subheader("📅 Período de Análisis")

time_filter = st.sidebar.radio(
    "Selecciona el rango de tiempo:",
    options=["1 Mes", "3 Meses", "6 Meses", "YTD", "1 Año", "Máximo"],
    index=4,
)

df = analytics.filtrar_por_periodo(df, time_filter)

st.sidebar.markdown("---")
st.sidebar.subheader("🏢 Activos")

opciones_tickers = sorted(df["Ticker"].unique().tolist())
valores_deseados = ["GGAL", "YPF"]
defaults_validos = [ticker for ticker in valores_deseados if ticker in opciones_tickers]

tickers = st.sidebar.multiselect(
    "Selecciona los ADRs a comparar:",
    options=opciones_tickers,
    default=defaults_validos,
)

if tickers:
    df_subset = df[df["Ticker"].isin(tickers)].copy()

    st.sidebar.markdown("---")
    st.sidebar.subheader("🇦🇷 Contexto Macroeconómico")
    show_in_ars = st.sidebar.toggle("💸 Ver precios en Pesos (Efecto CCL)", value=False)

    df_filtered, currency = analytics.aplicar_moneda_y_retornos(df_subset, show_in_ars)
    rf_series = df_filtered["Risk_Free_Rate"].dropna()
    current_rf = float(rf_series.iloc[-1]) if not rf_series.empty else 0.0
    risk_free_usd = current_rf / 100

    # --- EXPORTACIÓN CSV ---
    st.sidebar.markdown("---")
    st.sidebar.subheader("📥 Exportar Datos")
    st.sidebar.download_button(
        label="Descargar datos en CSV",
        data=convert_df(df_filtered),
        file_name="adrs_argentinos_filtrados.csv",
        mime="text/csv",
    )

    # --- SISTEMA DE ALERTAS (WEBHOOK) ---
    st.sidebar.markdown("---")
    st.sidebar.subheader("🔔 Alertas de Volatilidad")

    umbral_volatilidad = st.sidebar.number_input(
        "Umbral de Alerta Diaria (%)", min_value=1.0, value=5.0, step=0.5
    )
    webhook_url = st.sidebar.text_input(
        "URL del Webhook (Discord/Slack)",
        type="password",
        help="Pega aquí una URL HTTPS oficial de hooks.slack.com o discord.com.",
    )

    if st.sidebar.button("🚀 Simular y Enviar Alertas"):
        url_valida, error_url = analytics.validar_webhook_url(webhook_url)
        if not url_valida:
            st.sidebar.error(f"⚠️ {error_url}")
        else:
            alertas = analytics.construir_alertas_volatilidad(
                df_filtered, umbral_volatilidad, currency
            )
            if not alertas:
                st.sidebar.info(
                    "Tranquilidad en el mercado hoy. Ningún activo superó el umbral de estrés."
                )
            else:
                alertas_enviadas = 0
                for alerta in alertas:
                    try:
                        response = requests.post(
                            webhook_url.strip(),
                            json=alerta["payload"],
                            timeout=10,
                        )
                        if response.status_code in (200, 204):
                            alertas_enviadas += 1
                        else:
                            st.sidebar.error(
                                f"Fallo al enviar {alerta['ticker']}. Código HTTP: "
                                f"{response.status_code}"
                            )
                    except requests.exceptions.RequestException as exc:
                        st.sidebar.error(f"Error de conexión al enviar {alerta['ticker']}: {exc}")

                if alertas_enviadas > 0:
                    st.sidebar.success(
                        f"✅ {alertas_enviadas} alerta(s) disparada(s) exitosamente."
                    )

    # --- MÉTRICAS DE RENDIMIENTO ---
    st.markdown("### 📈 Métricas de Rendimiento")
    if show_in_ars:
        st.caption(
            "Ratio de Sharpe en ARS calculado con tasa libre de riesgo 0% "
            "(para evitar distorsiones con la tasa US Treasury en USD)."
        )
    else:
        st.caption(f"Ratio de Sharpe anualizado usando US Treasury 10Y actual ({current_rf:.2f}%).")

    sharpe_rf = 0.0 if show_in_ars else risk_free_usd
    cols = st.columns(len(tickers))

    for i, ticker in enumerate(tickers):
        t_data = df_filtered[df_filtered["Ticker"] == ticker].sort_values("Date")
        metricas = analytics.calcular_metricas_activo(
            t_data["Price_Active"],
            t_data["Active_Return"],
            risk_free_rate=sharpe_rf,
        )
        sharpe = metricas["sharpe_ratio"]
        sharpe_str = f"{sharpe:.4f}" if abs(sharpe) < 0.01 and sharpe != 0 else f"{sharpe:.2f}"
        total_ret = metricas["total_return_pct"]

        with cols[i]:
            st.metric(
                label=f"{ticker} (Sharpe: {sharpe_str})",
                value=f"{total_ret:.1f}%",
                delta="- Retorno Total" if total_ret < 0 else "Retorno Total",
            )
            risk_metrics_html = f"""
            <div style="font-size: 0.75em; color: #808495; line-height: 1.4;">
                <span style="white-space: nowrap;">
                    🔻 VaR (95%): {metricas["var_95_pct"]:.2f}%
                </span><br>
                <span style="white-space: nowrap;">
                    📉 Max Drawdown: {metricas["max_drawdown_pct"]:.2f}%
                </span>
            </div>
            """
            st.markdown(risk_metrics_html, unsafe_allow_html=True)

    # --- GRÁFICO DE PRECIOS ---
    fig_price = px.line(
        df_filtered,
        x="Date",
        y="Price_Active",
        color="Ticker",
        title=f"Evolución de Precios en {currency}",
        labels={"Date": "Fecha", "Price_Active": f"Precio ({currency})"},
    )
    st.plotly_chart(fig_price, use_container_width=True)

    # --- DISTRIBUCIÓN DE RETORNOS ---
    retornos_validos = df_filtered["Active_Return"].dropna()
    if not retornos_validos.empty:
        min_val = retornos_validos.quantile(0.01)
        max_val = retornos_validos.quantile(0.99)

        fig_ret = px.histogram(
            df_filtered,
            x="Active_Return",
            color="Ticker",
            marginal="box",
            title=f"Distribución de Retornos Diarios en {currency} (Zoom 98%)",
            nbins=100,
            range_x=[min_val, max_val],
            labels={"Active_Return": "Retorno Diario"},
        )
        fig_ret.update_layout(barmode="overlay")
        fig_ret.update_traces(opacity=0.75)
        st.plotly_chart(fig_ret, use_container_width=True)

    # --- MATRIZ DE CORRELACIÓN ---
    st.markdown("---")
    st.subheader(f"🔗 Matriz de Correlación de Retornos ({currency})")
    df_pivot = df_filtered.pivot_table(
        index="Date",
        columns="Ticker",
        values="Active_Return",
        aggfunc="last",
    )
    corr_matrix = df_pivot.corr()
    fig_corr = px.imshow(
        corr_matrix,
        text_auto=".2f",
        aspect="auto",
        color_continuous_scale="RdBu_r",
        zmin=-1,
        zmax=1,
    )
    st.plotly_chart(fig_corr, use_container_width=True)

    # --- OPTIMIZADOR DE MARKOWITZ (SIEMPRE EN USD POR CONSISTENCIA CON TREASURY 10Y) ---
    st.markdown("---")
    st.subheader("🧠 Optimizador de Portafolios (Markowitz)")

    if len(tickers) > 1:
        st.caption(
            f"🏦 Tasa Libre de Riesgo utilizada (US Treasury 10Y actual): **{current_rf:.2f}%** "
            "(optimización calculada en USD para homogeneidad financiera)."
        )

        df_usd_opt, _ = analytics.aplicar_moneda_y_retornos(df_subset, show_in_ars=False)
        df_pivot_usd = df_usd_opt.pivot_table(
            index="Date",
            columns="Ticker",
            values="Active_Return",
            aggfunc="last",
        )

        try:
            opt = calcular_markowitz_cached(
                returns_pivot=df_pivot_usd,
                risk_free_rate=risk_free_usd,
            )
        except ValueError as exc:
            st.warning(f"⚠️ No se pudo ejecutar la optimización de Markowitz: {exc}")
        else:
            results = opt["results"]
            fig_ef = px.scatter(
                x=results[1, :],
                y=results[0, :],
                color=results[2, :],
                labels={
                    "x": "Riesgo (Volatilidad)",
                    "y": "Retorno Esperado (USD)",
                    "color": "Sharpe Ratio",
                },
                title="Frontera Eficiente en USD (5000 Simulaciones)",
                color_continuous_scale="Viridis",
            )
            fig_ef.add_scatter(
                x=[opt["opt_vol"]],
                y=[opt["opt_ret"]],
                mode="markers",
                marker={"color": "red", "size": 14, "symbol": "star"},
                name="Máximo Sharpe",
                hoverinfo="skip",
            )
            st.plotly_chart(fig_ef, use_container_width=True)

            st.write("**Distribución Sugerida de Capital (Para Maximizar el Ratio de Sharpe):**")
            weights_df = pd.DataFrame(
                {
                    "Activo": opt["tickers"],
                    "Asignación Sugerida": [f"{w * 100:.1f}%" for w in opt["opt_weights"]],
                }
            )
            st.dataframe(weights_df, hide_index=True)
    else:
        st.info(
            "💡 Selecciona al menos dos activos en el menú lateral "
            "para habilitar el simulador de portafolios."
        )

    # --- BRECHA CAMBIARIA ---
    st.markdown("---")
    st.subheader("🔥 Riesgo Macro: Evolución de la Brecha Cambiaria")
    st.write(
        "La brecha entre el Dólar CCL y el Dólar Oficial funciona como un termómetro directo "
        "del riesgo y estrés financiero en Argentina."
    )

    df_macro = (
        df_filtered[["Date", "Brecha_Cambiaria", "Dolar_CCL", "Dolar_Oficial"]]
        .drop_duplicates()
        .dropna()
    )

    if not df_macro.empty:
        fig_brecha = px.area(
            df_macro,
            x="Date",
            y="Brecha_Cambiaria",
            title="Brecha Cambiaria (CCL vs Oficial)",
            labels={"Date": "Fecha", "Brecha_Cambiaria": "Brecha (%)"},
            color_discrete_sequence=["#ff4b4b"],
        )
        fig_brecha.update_traces(fillcolor="rgba(255, 75, 75, 0.2)")
        st.plotly_chart(fig_brecha, use_container_width=True)

        brecha_actual = float(df_macro["Brecha_Cambiaria"].iloc[-1])
        st.metric(label="Brecha Cambiaria Actual", value=f"{brecha_actual:.1f}%")

    # --- ANÁLISIS WHAT-IF ---
    st.markdown("---")
    st.subheader("🎛️ Análisis 'What-If': Construye tu propio Portafolio")
    st.write(
        "¿Qué hubiera pasado si invertías tu propio capital con una distribución personalizada?"
    )

    col1, col2 = st.columns([1, 2])

    with col1:
        st.markdown("#### 1. Configura tu Inversión")
        initial_capital = st.number_input(
            f"Capital Inicial ({currency}):",
            min_value=100.0,
            value=10000.0,
            step=1000.0,
        )

        st.markdown("**Asigna el peso a cada activo:**")
        custom_weights: dict[str, float] = {}
        for ticker in tickers:
            custom_weights[ticker] = st.slider(f"{ticker} (%)", 0, 100, int(100 / len(tickers)))

        total_weight = sum(custom_weights.values())
        if total_weight == 0:
            st.error("⚠️ La suma de los pesos no puede ser 0%.")
            valid_portfolio = False
        else:
            if total_weight != 100:
                st.warning(f"Suma: {total_weight}%. Se normalizará matemáticamente al 100%.")
            valid_portfolio = True

    with col2:
        st.markdown("#### 2. Evolución de tu Capital")
        if valid_portfolio:
            try:
                df_portfolio, final_value, total_ret_whatif = analytics.simular_portafolio_whatif(
                    returns_pivot=df_pivot,
                    weights_dict=custom_weights,
                    initial_capital=initial_capital,
                    currency=currency,
                )
            except ValueError as exc:
                st.warning(f"⚠️ No se pudo simular el portafolio en esta ventana: {exc}")
            else:
                col_capital = f"Capital ({currency})"
                fig_whatif = px.line(
                    df_portfolio,
                    x="Date",
                    y=col_capital,
                    title=f"Proyección de un portafolio de ${initial_capital:,.2f} {currency}",
                    labels={"Date": "Fecha"},
                )
                fig_whatif.update_traces(fill="tozeroy", line_color="#00b4d8")
                st.plotly_chart(fig_whatif, use_container_width=True)

                st.metric(
                    label=f"Valor Final del Portafolio ({currency})",
                    value=f"${final_value:,.2f}",
                    delta=f"{total_ret_whatif:.2f}% de Rentabilidad Acumulada",
                )

                weights_pct = {t: (w / total_weight) * 100 for t, w in custom_weights.items()}
                pdf_bytes = generar_tear_sheet(
                    weights_pct=weights_pct,
                    capital=initial_capital,
                    valor_final=final_value,
                    rentabilidad=total_ret_whatif,
                    df_plot=df_portfolio,
                    moneda=currency,
                )

                with col1:
                    st.markdown("---")
                    st.markdown("**📄 Exportar Simulación**")
                    st.download_button(
                        label="📥 Descargar Reporte (PDF)",
                        data=pdf_bytes,
                        file_name="Reporte_WhatIf_ADRs.pdf",
                        mime="application/pdf",
                    )
else:
    st.warning("Selecciona al menos un ticker para visualizar los datos.")

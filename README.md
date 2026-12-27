# 📊 ADRs Argentinos: End-to-End Data Pipeline & Quantitative Dashboard

[![CI Quality](https://github.com/jlandaa/ETL-ADR-Argentina/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jlandaa/ETL-ADR-Argentina/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/jlandaa/ETL-ADR-Argentina?color=blue&label=Release)](https://github.com/jlandaa/ETL-ADR-Argentina/releases/latest)
[![Streamlit App](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://jml-dashboard-adr.streamlit.app/)

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Pandas](https://img.shields.io/badge/Pandas-150458?style=for-the-badge&logo=pandas&logoColor=white)](https://pandas.pydata.org/)
[![NumPy](https://img.shields.io/badge/NumPy-013243?style=for-the-badge&logo=numpy&logoColor=white)](https://numpy.org/)
[![SQLite](https://img.shields.io/badge/SQLite-07405E?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Plotly](https://img.shields.io/badge/Plotly-3F4F75?style=for-the-badge&logo=plotly&logoColor=white)](https://plotly.com/)
[![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://streamlit.io/)
[![Pytest](https://img.shields.io/badge/Pytest-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white)](https://docs.pytest.org/)
[![Ruff](https://img.shields.io/badge/Ruff-261230?style=for-the-badge&logo=ruff&logoColor=D7FF64)](https://docs.astral.sh/ruff/)

## 📌 Visión General del Proyecto

Este proyecto implementa un ciclo completo de **Data Engineering** y **Análisis Financiero Cuantitativo** para monitorear y evaluar los **ADRs (American Depositary Receipts)** de empresas argentinas que cotizan en el NYSE (`GGAL`, `YPF`, `BMA`, `PAM`, `CEPU`), integrando variables macroeconómicas clave (Dólar CCL implícito, Dólar Oficial y tasa **US Treasury 10Y**).

El sistema automatiza la recolección histórica de **5 años**, valida la integridad de los datos mediante un *Data Quality Gate* antes de persistir en **SQLite** (con control de frescura TTL de 24 horas y degradación segura) y expone un tablero interactivo en **Streamlit** respaldado por un motor cuantitativo desacoplado y testeado en CI.

🔗 **[Acceder al Dashboard Financiero (Streamlit)](https://jml-dashboard-adr.streamlit.app/)**

## 🛠️ Stack Tecnológico

* **Lenguaje:** Python 3.12 (**Pandas** y **NumPy** para estadística financiera y álgebra matricial).
* **Extracción:** API de Yahoo Finance (`yfinance`) con ingesta histórica consolidada de 5 años.
* **Almacenamiento:** SQLite con **SQLAlchemy** (`db_url` parametrizado y control de antigüedad TTL 24h).
* **Visualización:** **Streamlit** (`layout="wide"`, caché en RAM con TTL) y **Plotly** con etiquetas localizadas.
* **Reportes e Integraciones:** `fpdf2` y `Matplotlib` (*Tear Sheets* ejecutivos en PDF a `200 DPI`), `requests` (Webhooks HTTP POST con *timeout* y validación anti-SSRF).
* **Observabilidad:** Módulo `logging` nativo (`etl_process.log`) para auditoría de ejecuciones y fallos de red en backend.
* **Calidad & CI/CD:** GitHub Actions, **Ruff** (linter & formatter), **Pytest** (21 casos automatizados) y **Dependabot**.
* **Despliegue:** Streamlit Community Cloud y entorno reproducible en Dev Containers (Python 3.12).

## 🏗️ Arquitectura del Pipeline (ETL & Analytics)

```mermaid
flowchart TB
    subgraph ETL ["1. Pipeline ETL Defensivo (ETL_ADR_Argentina.py)"]
        direction LR
        EXT["Yahoo Finance<br/>5 años (ADRs + BYMA + Macro)"] --> TRF["Transformación<br/>CCL, Brecha, Feriados<br/>Timestamps UTC"] --> DQG{{"Data Quality Gate<br/>Sin duplicados, >0<br/>Macro y TNX OK"}}
        DQG -.->|"Rechazado"| KEEP["Conserva última<br/>base válida"]
    end

    subgraph STORE ["2. Persistencia y Frescura (SQLite)"]
        direction LR
        DB[("adr_argentina.db<br/>market_data")] --> TTL["Control TTL (24h)<br/>+ Refresco manual<br/>Fallback seguro"]
    end

    subgraph QUANT ["3. Motor Cuantitativo y Dashboard (analytics.py + dashboard_adr.py)"]
        direction LR
        MET["Riesgo & Estadística<br/>Sharpe, VaR 95%, Drawdown<br/>Correlación & Distribución"] --> OPT["Markowitz Vectorizado<br/>5.000 sims en USD<br/>Seed fija + Caché"]
        MET --> OUT["What-If + PDF Tear Sheet<br/>+ Webhooks Anti-SSRF"]
    end

    ETL -->|"Aprobado"| STORE
    STORE -->|"Datos vigentes"| QUANT

    classDef etlStyle fill:#dbeafe,stroke:#1f6feb,stroke-width:2px,color:#111827
    classDef gateStyle fill:#fef3c7,stroke:#d97706,stroke-width:2px,color:#111827
    classDef stopStyle fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#111827
    classDef storeStyle fill:#ffedd5,stroke:#ea580c,stroke-width:2px,color:#111827
    classDef quantStyle fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#111827

    class EXT,TRF etlStyle
    class DQG gateStyle
    class KEEP stopStyle
    class DB,TTL storeStyle
    class MET,OPT,OUT quantStyle
```

El sistema separa responsabilidades en cuatro etapas respaldadas por observabilidad continua:

1. **Extract (`ETL_ADR_Argentina.py`):** Descarga automatizada de 5 años (`DEFAULT_PERIOD = "5y"`) de precios de cierre ajustados para los ADRs (`GGAL`, `YPF`, `BMA`, `PAM`, `CEPU`), la acción local en BYMA (`GGAL.BA`) y referencias macro (`ARS=X`, `^TNX`), con manejo defensivo de errores de red.
2. **Transform & Data Quality Gate (`ETL_ADR_Argentina.py`):** Normalización de fechas sin *timezone*, consolidación de duplicados intradiarios, cálculo del **Dólar CCL implícito** (`GGAL.BA / GGAL * 10`) y **Brecha Cambiaria**, tratamiento de feriados entre mercados (`ffill`/`bfill`), cálculo de **Retornos Diarios** y timestamps `processed_at` en **UTC**. Antes de persistir valida esquema, duplicados, precios positivos y variables macro incluyendo `Risk_Free_Rate`.
3. **Load & Control de Frescura (`ETL_ADR_Argentina.py`):** Persistencia parametrizada (`db_url`) en SQLite (`.db`) para velocidad de consulta y pruebas aisladas en CI, junto a `necesita_actualizacion()` (TTL de **24 horas**) y degradación segura: si Yahoo Finance falla o el Quality Gate rechaza una descarga, la app conserva la última base válida en disco.
4. **Motor Cuantitativo Desacoplado (`analytics.py`):** Aísla la matemática financiera (Sharpe, VaR 95%, Maximum Drawdown exacto, Markowitz vectorizado, simulaciones *What-If*, conversión CCL y validación anti-SSRF) en funciones puras cubiertas por pruebas unitarias.

* **Observabilidad (Capa Transversal):** Registro silencioso de eventos en `etl_process.log` para auditar ejecuciones, refreshes por antigüedad y fallos de red sin interrumpir la experiencia del usuario.

## 🎯 Decisiones Técnicas y Trade-offs

* **Histórico de 5 años en ingesta vs. ventana inicial de 1 año en UI:** Descargar 5 años en una única petición (`~6.300` filas, `<1 MB` en SQLite) le da sentido real al filtro `Máximo` para estudiar ciclos cambiarios completos, mientras la vista por defecto de `1 Año` alinea las métricas al régimen macro reciente.
* **Markowitz siempre en USD y Sharpe homogéneo por moneda:** Al activar la vista en Pesos (efecto CCL), las métricas individuales en ARS utilizan $R_f = 0$ y la optimización de Markowitz se calcula siempre en **USD** contra la tasa **US Treasury 10Y**, evitando mezclar retornos nominales en pesos con una tasa libre de riesgo en dólares.
* **Monte Carlo vectorizado (`NumPy`) + `seed=42` + `@st.cache_data`:** Sustituir bucles Python por álgebra matricial (`@` y `np.einsum`) con semilla determinista reduce el cálculo de 5.000 portafolios a milisegundos y evita que los pesos óptimos fluctúen al interactuar con los *sliders* del dashboard.
* **Protección anti-SSRF en Webhooks:** Antes de ejecutar `requests.post(..., timeout=10)`, `validar_webhook_url()` exige esquema `https://`, bloquea credenciales o puertos embebidos y restringe el destino a hosts oficiales (`hooks.slack.com/services/`, `discord.com/api/webhooks/`, `discordapp.com/api/webhooks/`).

## ✨ Análisis Cuantitativo y Funcionalidades

* **Auto-Healing ETL & Refresco TTL 24h:** Detecta automáticamente si falta la tabla `market_data` o si supera las 24 horas de antigüedad, regenerándola en segundo plano. Incluye marca de tiempo UTC visible en el sidebar y botón manual **🔄 Actualizar datos ahora** con invalidación de caché.
* **Métricas Institucionales de Riesgo:** Cálculo en tiempo real de retorno acumulado, **Ratio de Sharpe anualizado**, **VaR (Value at Risk al 95%)** y **Maximum Drawdown** exacto calculado directamente sobre la serie de precios desde el día 1.
* **Optimizador de Portafolios (Markowitz):** Motor de simulación Monte Carlo vectorizado (5.000 escenarios) con ordenamiento consistente de tickers que grafica la **Frontera Eficiente en USD**, destaca la cartera de Máximo Sharpe y sugiere la asignación óptima de capital.
* **Análisis Cuantitativo "What-If":** Simulador interactivo con etiqueta de capital dinámica según moneda y *sliders* de pesos porcentuales normalizados automáticamente al 100%, proyectando la curva histórica de *equity* con vectorización en Pandas.
* **📄 Generación de Reportes PDF (*Tear Sheets*):** Exportación ejecutiva de la simulación *What-If* con `fpdf2` y `Matplotlib` a `200 DPI`. Incluye período analizado, composición normalizada, capital inicial, valor final, rentabilidad acumulada, línea de referencia del capital inicial, eje Y con formato monetario, sello de emisión en UTC y liberación garantizada de memoria (`plt.close()`) y archivos temporales en bloque `try/finally`.
* **🔔 Sistema de Alertas de Volatilidad (Discord / Slack):** Monitorea umbrales diarios configurables por el usuario. Si un activo supera el límite de estrés, dispara un *payload* dual (`content` y `text`) vía Webhook HTTPS validado contra SSRF y con *timeout* explícito.
* **Integración Macroeconómica Sintética (BYMA vs. NYSE):** Cruce de activos locales (`GGAL.BA`) e internacionales (`GGAL`) para calcular el **Dólar CCL implícito** y la evolución de la **Brecha Cambiaria**, con *toggle* para alternar precios y retornos entre USD y ARS.
* **Análisis de Riesgo y Volatilidad:** Histogramas y *box-plots* marginales superpuestos con recorte estadístico de percentiles 1% y 99% (*Outlier Mitigation*).
* **Matriz de Correlación:** Mapa de calor (*Heatmap*) interactivo para evaluar movimientos conjuntos y diversificación sectorial.
* **UI/UX Corporativa y Performance Optimizada:** Interfaz en modo ancho (`layout="wide"`), etiquetas de gráficos en español, exportación de datos filtrados a CSV, gestión segura de conexiones SQLite y caché en RAM (`@st.cache_data(ttl=3600)`) para consultas y optimizaciones instantáneas.

## 📂 Estructura del Proyecto

```text
📦 ETL-ADR-Argentina
 ┣ 📂 .devcontainer
 ┃ ┗ 📜 devcontainer.json    # Configuración reproducible para Dev Containers (Python 3.12)
 ┣ 📂 .github
 ┃ ┣ 📂 workflows
 ┃ ┃ ┗ 📜 ci.yml             # Pipeline de CI (Ruff check/format + Pytest en Python 3.12)
 ┃ ┗ 📜 dependabot.yml       # Actualización mensual agrupada de GitHub Actions
 ┣ 📂 .streamlit
 ┃ ┗ 📜 config.toml          # Configuración de tema Streamlit
 ┣ 📂 tests
 ┃ ┗ 📜 test_etl_adr.py      # Suite de pruebas (13 funciones / 21 casos en Pytest)
 ┣ 📜 ETL_ADR_Argentina.py   # Pipeline ETL (5y), Data Quality Gate y control TTL 24h
 ┣ 📜 analytics.py           # Motor cuantitativo puro (Markowitz NumPy, VaR, Drawdown, anti-SSRF)
 ┣ 📜 dashboard_adr.py       # Dashboard Streamlit (wide), alertas Discord/Slack y PDF Tear Sheets
 ┣ 📜 pyproject.toml         # Configuración de Ruff (py312) y Pytest
 ┣ 📜 requirements.txt       # Dependencias mínimas del proyecto
 ┣ 📜 .gitignore             # Exclusión de cachés, SQLite local, logs y secretos
 ┣ 📜 LICENSE                # Licencia MIT
 ┗ 📜 README.md              # Documentación técnica
```

## 🚀 Despliegue y Ejecución

### Opción A: Entorno de Producción (Cloud)

El dashboard analítico está desplegado y accesible públicamente, consumiendo el pipeline ETL con actualización automática en el backend:

👉 **[Acceder al Dashboard Financiero (Streamlit)](https://jml-dashboard-adr.streamlit.app/)**

### Opción B: Ejecución Local (Desarrollo)

1. **Clonar el repositorio e ingresar a la carpeta:**

```bash
git clone https://github.com/jlandaa/ETL-ADR-Argentina.git
cd ETL-ADR-Argentina
```

2. **Crear y activar un entorno virtual (Python 3.12 recomendado):**

```bash
python -m venv venv
source venv/bin/activate  # En Windows: venv\Scripts\activate
```

3. **Instalar dependencias:**

```bash
pip install -r requirements.txt
```

4. **Ejecutar la aplicación (el pipeline ETL genera `adr_argentina.db` automáticamente):**

```bash
streamlit run dashboard_adr.py
```

## 🧪 Calidad de Código y Testing Automatizado (CI/CD)

Cada *push* y *pull request* hacia `main` dispara `.github/workflows/ci.yml` en **Python 3.12**, ejecutando linting (`E`, `F`, `I`, `UP`, `B`), verificación de formato con **Ruff** y **21 casos automatizados en Pytest** sobre `tests/test_etl_adr.py` (transformación macro y CCL, fechas duplicadas por *timezone*, Data Quality Gate incluyendo `Risk_Free_Rate`, resiliencia ante caídas de red, TTL de 24 horas en SQLite, Max Drawdown exacto, determinismo de Markowitz vectorizado y 9 casos parametrizados anti-SSRF). Para correr las mismas validaciones en local:

```bash
ruff check .
ruff format --check .
pytest -v
```

---

👨‍💻 **Juan Manuel Landa** — *Computer Engineer | Data & Analytics Engineer (BI & AI)*  
🔗 [LinkedIn](https://www.linkedin.com/in/juan-manuel-landa/) • 🌐 [Portfolio](https://juan-manuel-landa.netlify.app/) • ✉️ [Contacto](mailto:juanmanuel93@duck.com)

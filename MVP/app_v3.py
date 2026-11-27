"""IPEM-SP — MVP acadêmico v2.
Consulta 800 agrupamentos RLD_ID; planejamento limitado a visitas geolocalizadas.
Base 2018. Não interpreta HORARIO_INICIO/FIM como duração de atendimento.
"""
from pathlib import Path
import sys

# Garante que o módulo auxiliar seja localizado quando o app é iniciado
# pelo Streamlit Community Cloud a partir de MVP/app_v3.py.
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from cadastro_estabelecimentos import painel_cadastro
from html import escape
import io
import numpy as np
import pandas as pd
import requests
import folium
import streamlit as st
import streamlit.components.v1 as components
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

st.set_page_config(page_title="IPEM-SP | Rotas e Fiscalizações", page_icon="🗺️", layout="wide")

# O repositório publicado mantém dados_ipem na raiz, enquanto o app fica em MVP/.
# Também aceita a estrutura alternativa em que dados_ipem esteja dentro de MVP/.
CANDIDATOS_BASE = [APP_DIR / "dados_ipem", APP_DIR.parent / "dados_ipem"]
BASE = next(
    (pasta for pasta in CANDIDATOS_BASE if (pasta / "rotas_historicas.csv").is_file()),
    CANDIDATOS_BASE[0],
)
POLO = (-23.179828551507942, -45.88085325270693)
COLS_COORD = ["RLD_ID", "COD_PROPR", "LATITUDE", "LONGITUDE", "STATUS_GEO", "FONTE_GEO"]

@st.cache_data

def ler_historico():
    p = BASE / "rotas_historicas.csv"
    df = pd.read_csv(p, encoding="utf-8-sig", low_memory=False)
    obrig = {"RLD_ID", "COD_PROPR", "ORDEM_HISTORICA", "ESTABELECIMENTO", "ENDERECO"}
    if not obrig.issubset(df.columns):
        raise ValueError(f"Colunas históricas ausentes: {sorted(obrig-set(df.columns))}")
    for c in ("RLD_ID", "COD_PROPR", "ORDEM_HISTORICA"):
        df[c] = pd.to_numeric(df[c], errors="raise").astype(int)
    return df.sort_values(["RLD_ID", "ORDEM_HISTORICA"]).reset_index(drop=True)

@st.cache_data

def ler_piloto():
    p = BASE / "fiscalizacoes.csv"
    if not p.exists():
        return pd.DataFrame(columns=["RLD_ID", "COD_PROPR", "ENDERECO", "LATITUDE", "LONGITUDE"])
    df = pd.read_csv(p, encoding="utf-8-sig", low_memory=False)
    for c in ["RLD_ID", "COD_PROPR", "LATITUDE", "LONGITUDE"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def ler_manuais():
    p = BASE / "coordenadas_historicas.csv"
    if not p.exists() or p.stat().st_size == 0:
        return pd.DataFrame(columns=COLS_COORD)
    df = pd.read_csv(p, encoding="utf-8-sig")
    for c in COLS_COORD:
        if c not in df.columns:
            df[c] = None
    for c in ["RLD_ID", "COD_PROPR", "LATITUDE", "LONGITUDE"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["RLD_ID", "COD_PROPR"])
    if df.empty:
        return df[COLS_COORD]
    df["RLD_ID"] = df["RLD_ID"].astype(int)
    df["COD_PROPR"] = df["COD_PROPR"].astype(int)
    return df[COLS_COORD].drop_duplicates(["RLD_ID", "COD_PROPR"], keep="last")


def completar_geografia(historico, piloto, manuais):
    base = historico.copy()
    # Apenas registros do mesmo empreendimento com o MESMO endereço cadastral.
    campos = ["COD_PROPR", "ENDERECO", "LATITUDE", "LONGITUDE"]
    if set(campos).issubset(piloto.columns):
        p = piloto[campos].dropna().copy()
        p = p[p["LATITUDE"].between(-90, 90) & p["LONGITUDE"].between(-180, 180)]
        # Impede associar endereço+estabelecimento a múltiplas coordenadas conflitantes.
        p = p.groupby(["COD_PROPR", "ENDERECO"], dropna=False).filter(
            lambda x: len(x[["LATITUDE", "LONGITUDE"]].drop_duplicates()) == 1
        ).drop_duplicates(["COD_PROPR", "ENDERECO"])
        base = base.merge(p, on=["COD_PROPR", "ENDERECO"], how="left", validate="many_to_one")
    else:
        base["LATITUDE"] = np.nan
        base["LONGITUDE"] = np.nan
    base["STATUS_GEO"] = np.where(base["LATITUDE"].notna(), "PILOTO_A_CONFERIR", "PENDENTE")
    base["FONTE_GEO"] = np.where(base["LATITUDE"].notna(), "Base piloto 1863587", "")
    if len(manuais):
        base = base.merge(manuais, on=["RLD_ID", "COD_PROPR"], how="left",
                          validate="one_to_one", suffixes=("", "_MANUAL"))
        manual_ok = base["LATITUDE_MANUAL"].between(-90, 90) & base["LONGITUDE_MANUAL"].between(-180, 180)
        for c in ["LATITUDE", "LONGITUDE", "STATUS_GEO", "FONTE_GEO"]:
            base.loc[manual_ok, c] = base.loc[manual_ok, f"{c}_MANUAL"]
            base.drop(columns=[f"{c}_MANUAL"], inplace=True)
    valida = base["LATITUDE"].between(-90, 90) & base["LONGITUDE"].between(-180, 180)
    base.loc[~valida, ["LATITUDE", "LONGITUDE"]] = np.nan
    base["LOCALIZADA"] = valida
    return base


def posicoes_unicas(registros):
    return (registros[registros["LOCALIZADA"]]
            .sort_values(["RLD_ID", "ORDEM_HISTORICA"])
            .drop_duplicates(["LATITUDE", "LONGITUDE"])
            .reset_index(drop=True))

@st.cache_data(ttl=86400, show_spinner=False)
def consultar_matriz(coords):
    # coords: tupla de (latitude,longitude), polo incluído.
    if len(coords) > 26:
        raise ValueError("Limite de 25 posições físicas por simulação para proteger o serviço público OSRM.")
    texto = ";".join(f"{lon:.9f},{lat:.9f}" for lat, lon in coords)
    resposta = requests.get(
        f"https://router.project-osrm.org/table/v1/driving/{texto}",
        params={"annotations":"distance,duration"}, timeout=45)
    resposta.raise_for_status()
    dados = resposta.json()
    if dados.get("code") != "Ok":
        raise RuntimeError(f"OSRM: {dados.get('code', 'erro desconhecido')}")
    dist = np.asarray(dados["distances"], dtype=float)
    dur = np.asarray(dados["durations"], dtype=float)
    if dist.shape != (len(coords),len(coords)) or not np.isfinite(dist).all() or not np.isfinite(dur).all():
        raise RuntimeError("Serviço de rotas retornou distâncias ou tempos incompletos.")
    return dist, dur

@st.cache_data(ttl=86400, show_spinner=False)
def consultar_geometria(coords):
    texto = ";".join(f"{lon:.9f},{lat:.9f}" for lat,lon in coords)
    resposta = requests.get(f"https://router.project-osrm.org/route/v1/driving/{texto}",
         params={"overview":"full", "geometries":"geojson", "steps":"false"}, timeout=45)
    resposta.raise_for_status()
    dados = resposta.json()
    if dados.get("code") != "Ok" or not dados.get("routes"):
        raise RuntimeError(f"OSRM: {dados.get('code','sem trajeto')}")
    return dados["routes"][0]["geometry"]


def otimizar_matriz(dist_m, modalidade, destino_idx=None):
    # Polo = índice 0; demais índices 1..N, preservados.
    n = len(dist_m)
    custos = np.rint(dist_m).astype(np.int64)
    if modalidade == "Circuito fechado":
        fim = 0
    elif modalidade == "Destino específico":
        if destino_idx is None or not 1 <= destino_idx < n:
            raise ValueError("Escolha um destino entre as posições de fiscalização.")
        fim = int(destino_idx)
    else:
        # Nó virtual absorve o término sem custo adicional.
        nova = np.zeros((n + 1, n + 1), dtype=np.int64)
        nova[:n, :n] = custos
        custos = nova
        fim = n
    manager = pywrapcp.RoutingIndexManager(len(custos), 1, [0], [fim])
    routing = pywrapcp.RoutingModel(manager)
    def custo(i, j):
        return int(custos[manager.IndexToNode(i),manager.IndexToNode(j)])
    transit = routing.RegisterTransitCallback(custo)
    routing.SetArcCostEvaluatorOfAllVehicles(transit)
    pars = pywrapcp.DefaultRoutingSearchParameters()
    pars.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    pars.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    pars.time_limit.seconds = 4
    sol = routing.SolveWithParameters(pars)
    if not sol:
        raise RuntimeError("Nenhuma solução foi encontrada.")
    seq = []
    idx = routing.Start(0)
    while not routing.IsEnd(idx):
        seq.append(manager.IndexToNode(idx))
        idx = sol.Value(routing.NextVar(idx))
    if modalidade != "Rota aberta":
        seq.append(manager.IndexToNode(idx))
    visitados = [i for i in seq if i != 0]
    if len(visitados) != n-1 or set(visitados) != set(range(1,n)):
        raise RuntimeError("A validação de atendimento dos destinos falhou.")
    return seq


def total_percurso(matriz, sequencia):
    return sum(float(matriz[a,b]) for a,b in zip(sequencia[:-1],sequencia[1:]))


def mapa_numerado(coords, titulos, sequencia, desenho_viario=True):
    pts = [coords[i] for i in sequencia]
    mapa = folium.Map(location=list(POLO), zoom_start=10, tiles=None)
    folium.TileLayer(tiles="https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
        attr="Map data: OpenStreetMap contributors | Map style: OpenTopoMap").add_to(mapa)
    teve_vias = False
    if desenho_viario and len(pts) > 1:
        try:
            geo = consultar_geometria(tuple(pts))
            folium.GeoJson(geo, style_function=lambda _: {"color":"#2563eb","weight":4,"opacity":0.8}).add_to(mapa)
            teve_vias = True
        except (requests.RequestException, RuntimeError, ValueError, KeyError) as exc:
            st.warning(f"Traçado viário indisponível: {exc}. Exibindo apenas paradas, sem inventar trajeto.")
    grupos = {}
    contador = 0
    for ordem, idx in enumerate(sequencia):
        lat,lon = coords[idx]
        if idx == 0:
            numero = "P"
        else:
            contador += 1
            numero = str(contador)
        grupos.setdefault((lat,lon), []).append((numero, titulos[idx]))
    for (lat,lon), dados in grupos.items():
        numeros = [num for num,_ in dados if num != "P"]
        rotulo = ", ".join(numeros) if numeros else "P"
        texto = "<hr>".join(f"{escape(a)} — {escape(str(b))}" for a,b in dados)
        tamanho = min(175, max(32, 14+len(rotulo)*8))
        cor = "#1d4ed8" if numeros else "#b91c1c"
        html = (f'<div style="width:{tamanho}px;min-height:29px;line-height:29px;'
                f'border-radius:16px;border:2px solid white;background:{cor};color:white;'
                f'font-size:12px;font-weight:700;text-align:center;white-space:nowrap">{escape(rotulo)}</div>')
        folium.Marker([lat,lon],tooltip=f"Parada(s): {rotulo}",
                      popup=folium.Popup(texto,max_width=420),
                      icon=folium.DivIcon(html=html,icon_size=(tamanho,32),icon_anchor=(tamanho//2,16))).add_to(mapa)
    mapa.fit_bounds(pts)
    return mapa, teve_vias


def exibir_mapa(mapa):
    components.html(mapa._repr_html_(),height=540,scrolling=False)


def detalhar_comparacao(base, coords, posicoes, modalidade, termino):
    with st.spinner("Consultando distâncias viárias e calculando o percurso..."):
        dist_m, tempo_s = consultar_matriz(tuple(coords))
        seq = otimizar_matriz(dist_m, modalidade, termino)
    km = total_percurso(dist_m,seq)/1000
    mins = total_percurso(tempo_s,seq)/60
    titulos = ["Polo Regional IPEM-SP"] + [str(r.ESTABELECIMENTO)+" | "+str(r.ENDERECO) for r in posicoes.itertuples()]
    c1,c2,c3 = st.columns(3)
    c1.metric("Posições atendidas", len(posicoes))
    c2.metric("Distância viária estimada", f"{km:.2f} km")
    c3.metric("Tempo de viagem estimado", f"{mins:.1f} min")
    tabela = pd.DataFrame({"ETAPA":range(len(seq)),"LOCAL":[titulos[i] for i in seq]})
    st.dataframe(tabela,hide_index=True,use_container_width=True)
    st.download_button("Baixar sequência otimizada (CSV)",
        tabela.to_csv(index=False).encode("utf-8-sig"),"sequencia_otimizada_v2.csv",mime="text/csv")
    mapa, vias = mapa_numerado(coords,titulos,seq)
    exibir_mapa(mapa)
    st.caption("Paradas numeradas; números agrupados indicam posições coincidentes. " +
               ("Linha pelas vias obtida do OSRM." if vias else "Sem traçado viário disponível."))
    return km, mins, seq, dist_m, tempo_s


def painel_geo(rota, manuais):
    st.subheader("Cadastrar ou corrigir coordenadas")
    st.caption("Somente coordenadas verificadas. Salva em CSV no computador; não faça cadastros em hospedagem pública sem persistência de dados.")
    opcoes = rota["COD_PROPR"].astype(int).tolist()
    if not opcoes:
        return
    nomes = dict(zip(rota["COD_PROPR"], rota["ESTABELECIMENTO"]))
    cod = st.selectbox("Registro", opcoes,format_func=lambda x: f"{x} | {nomes[x]}")
    atual = rota.loc[rota["COD_PROPR"]==cod].iloc[0]
    with st.form("form_geo_v2"):
        lat = st.number_input("Latitude",value=float(atual.LATITUDE) if pd.notna(atual.LATITUDE) else -23.0, min_value=-90.0,max_value=90.0,format="%.9f")
        lon = st.number_input("Longitude",value=float(atual.LONGITUDE) if pd.notna(atual.LONGITUDE) else -45.0,min_value=-180.0,max_value=180.0,format="%.9f")
        qualidade = st.selectbox("Qualidade",["CONFIRMADA","APROXIMADA"])
        fonte = st.text_input("Fonte / evidência da coordenada")
        salvar = st.form_submit_button("Salvar no cadastro local")
    if salvar:
        if not fonte.strip():
            st.error("Informe a fonte antes de salvar.")
        else:
            novo = pd.DataFrame([{"RLD_ID":int(atual.RLD_ID),"COD_PROPR":int(cod),
                "LATITUDE":lat,"LONGITUDE":lon,"STATUS_GEO":qualidade,"FONTE_GEO":fonte.strip()}])
            anterior = manuais.loc[~((manuais["RLD_ID"]==int(atual.RLD_ID)) &
                (manuais["COD_PROPR"]==int(cod)))].copy()
            final = pd.concat([anterior,novo],ignore_index=True)
            try:
                BASE.mkdir(exist_ok=True)
                final.to_csv(BASE/"coordenadas_historicas.csv",index=False,encoding="utf-8-sig")
                st.success("Coordenada salva localmente. Atualize a página para refletir a alteração.")
            except OSError as exc:
                st.error(f"Não foi possível salvar: {exc}")


st.title("IPEM-SP | Gestão e Planejamento de Fiscalizações")
st.caption("MVP acadêmico — dados históricos de 2018; roteirização simulada, não reconstrução comprovada de trajetos")
try:
    hist = ler_historico()
    piloto = ler_piloto()
    manuais = ler_manuais()
    base = completar_geografia(hist,piloto,manuais)
except (OSError, ValueError, KeyError) as exc:
    st.error(f"Falha ao carregar os dados: {exc}")
    st.stop()

# Evidência visível da base efetivamente carregada (valores calculados do CSV).
st.caption(
    f"Base histórica carregada: {len(hist):,} registros | "
    f"{hist['RLD_ID'].nunique():,} rotas | "
    f"{hist['FISCAL'].nunique():,} fiscais | Fonte: {BASE.name}/rotas_historicas.csv"
    .replace(",", ".")
)

# Dados complementares derivados dos registros brutos de 2018.
# Cada aparelho é identificado pelo número INMETRO por rota e estabelecimento
# (número de série como alternativa quando não há número INMETRO).
# A contagem é de aparelhos identificados, não de linhas verificadas.
@st.cache_data
def ler_indicadores_aparelhos():
    caminho = BASE / "indicadores_aparelhos.csv"
    if not caminho.exists():
        return None
    extra = pd.read_csv(caminho, encoding="utf-8-sig", low_memory=False)
    obrigatorias = {"RLD_ID", "COD_PROPR", "APARELHOS_IDENTIFICADOS",
                    "REGISTROS_VERIFICACAO", "APROVADOS", "REPROVADOS",
                    "INTERDITADOS", "CONCLUSIVOS", "MOTORISTA"}
    if not obrigatorias.issubset(extra.columns):
        st.warning("indicadores_aparelhos.csv não contém as colunas esperadas. Ranking continua disponível sem contagem de aparelhos.")
        return None
    for chave in ("RLD_ID", "COD_PROPR"):
        extra[chave] = pd.to_numeric(extra[chave], errors="raise").astype(int)
    if extra.duplicated(["RLD_ID", "COD_PROPR"]).any():
        st.warning("Há chaves duplicadas em indicadores_aparelhos.csv. Indicadores adicionais desativados.")
        return None
    return extra

indicadores_aparelhos = ler_indicadores_aparelhos()
if indicadores_aparelhos is not None:
    base = base.merge(indicadores_aparelhos, on=["RLD_ID", "COD_PROPR"],
                      how="left", validate="one_to_one")

resumo = base.groupby("RLD_ID",as_index=False).agg(
    DATA=("DATA","first"),FISCAL=("FISCAL","first"),
    FISCALIZACOES=("COD_PROPR","size"), LOCALIZADAS=("LOCALIZADA","sum"),
    ENDERECOS=("ENDERECO","nunique"))
resumo["PENDENTES"] = resumo["FISCALIZACOES"]-resumo["LOCALIZADAS"]
resumo["COBERTURA_%"] = (100*resumo["LOCALIZADAS"]/resumo["FISCALIZACOES"]).round(1)

aba_geral, aba_historicas, aba_planejar, aba_cadastro, aba_resultados = st.tabs([
    "Visão geral",
    "Rotas históricas e otimização",
    "Planejar nova rota",
    "Cadastrar novo estabelecimento",
    "Resultados e qualidade"
])
with aba_geral:
    st.subheader("Visão geral das fiscalizações")
    st.caption("Filtros aplicados aos registros consolidados de 2018. Os totais e as tabelas se atualizam juntos.")

    # O filtro deve operar sobre os registros, e não somente sobre o resumo por RLD_ID.
    dados_gerais = base.copy()
    dados_gerais["DATA_FILTRO"] = pd.to_datetime(
        dados_gerais["DATA"], format="%d/%m/%y", errors="coerce"
    )
    dados_gerais["MES_FILTRO"] = dados_gerais["DATA_FILTRO"].dt.month
    datas_validas = dados_gerais["DATA_FILTRO"].dropna()

    meses_nome = {
        1: "Janeiro", 2: "Fevereiro", 3: "Março", 4: "Abril",
        5: "Maio", 6: "Junho", 7: "Julho", 8: "Agosto",
        9: "Setembro", 10: "Outubro", 11: "Novembro", 12: "Dezembro"
    }
    col_mes, col_data, col_fiscal, col_regional = st.columns(4)
    meses_disponiveis = sorted(dados_gerais["MES_FILTRO"].dropna().astype(int).unique().tolist())
    meses_escolhidos = col_mes.multiselect(
        "Mês", meses_disponiveis, format_func=lambda m: meses_nome.get(m, str(m)),
        placeholder="Todos os meses", key="v3_meses"
    )
    if not datas_validas.empty:
        intervalo = col_data.date_input(
            "Período (um dia ou intervalo)",
            value=(datas_validas.min().date(), datas_validas.max().date()),
            min_value=datas_validas.min().date(), max_value=datas_validas.max().date(),
            format="DD/MM/YYYY", key="v3_datas"
        )
    else:
        intervalo = ()
    fiscais = sorted(dados_gerais["FISCAL"].dropna().astype(str).unique().tolist())
    fiscais_escolhidos = col_fiscal.multiselect(
        "Fiscal", fiscais, placeholder="Todos os fiscais", key="v3_fiscais"
    )
    regionais = sorted(dados_gerais["REGIONAL"].dropna().astype(str).unique().tolist())
    regionais_escolhidas = col_regional.multiselect(
        "Regional", regionais, placeholder="Todas as regionais", key="v3_regionais"
    )

    filtrada = dados_gerais.copy()
    if meses_escolhidos:
        filtrada = filtrada[filtrada["MES_FILTRO"].isin(meses_escolhidos)]
    if isinstance(intervalo, (tuple, list)):
        if len(intervalo) == 2:
            inicio, fim_periodo = intervalo
            filtrada = filtrada[
                filtrada["DATA_FILTRO"].dt.date.between(inicio, fim_periodo)
            ]
        elif len(intervalo) == 1:
            filtrada = filtrada[filtrada["DATA_FILTRO"].dt.date == intervalo[0]]
    elif intervalo:
        filtrada = filtrada[filtrada["DATA_FILTRO"].dt.date == intervalo]
    if fiscais_escolhidos:
        filtrada = filtrada[filtrada["FISCAL"].isin(fiscais_escolhidos)]
    if regionais_escolhidas:
        filtrada = filtrada[filtrada["REGIONAL"].isin(regionais_escolhidas)]

    rotas_filtradas = filtrada["RLD_ID"].nunique()
    fiscalizacoes_filtradas = len(filtrada)
    fiscais_ativos = filtrada["FISCAL"].nunique()
    media_fisc = fiscalizacoes_filtradas / rotas_filtradas if rotas_filtradas else 0.0
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Rotas", f"{rotas_filtradas:,}".replace(",", "."))
    k2.metric("Fiscalizações", f"{fiscalizacoes_filtradas:,}".replace(",", "."))
    k3.metric("Fiscais no período", fiscais_ativos)
    k4.metric("Fiscalizações por rota (média)", f"{media_fisc:.1f}".replace(".", ","))

    if indicadores_aparelhos is not None:
        total_aparelhos = int(filtrada["APARELHOS_IDENTIFICADOS"].sum())
        total_verificacoes = int(filtrada["REGISTROS_VERIFICACAO"].sum())
        aprovadas = float(filtrada["APROVADOS"].sum())
        conclusivas = float(filtrada["CONCLUSIVOS"].sum())
        taxa_aprovacao = 100.0 * aprovadas / conclusivas if conclusivas else None
        a1, a2, a3 = st.columns(3)
        a1.metric("Aparelhos identificados", f"{total_aparelhos:,}".replace(",", "."))
        a2.metric("Registros de verificação", f"{total_verificacoes:,}".replace(",", "."))
        a3.metric("Taxa de aprovação das verificações", (
            f"{taxa_aprovacao:.1f}%".replace(".", ",") if taxa_aprovacao is not None else "N/D"
        ))
        st.caption("Aparelhos são identificados dentro de cada rota e estabelecimento; "
                   "não representam necessariamente aparelhos distintos no ano inteiro. "
                   "A aprovação considera apenas resultados conclusivos.")

    st.subheader("Ranking de fiscais")
    st.caption("Classificação pela quantidade de fiscalizações consolidadas (visitas a estabelecimentos) no período filtrado.")
    ranking = (
        filtrada.groupby("FISCAL", dropna=False)
        .agg(FISCALIZACOES=("COD_PROPR", "size"), ROTAS=("RLD_ID", "nunique"))
        .reset_index()
    )
    ranking["FISCAL"] = ranking["FISCAL"].fillna("Não informado")
    if indicadores_aparelhos is not None:
        ranking_aparelhos = (
            filtrada.groupby("FISCAL", dropna=False)
            .agg(APARELHOS_IDENTIFICADOS=("APARELHOS_IDENTIFICADOS", "sum"),
                 VERIFICACOES=("REGISTROS_VERIFICACAO", "sum"),
                 APROVADOS=("APROVADOS", "sum"),
                 CONCLUSIVOS=("CONCLUSIVOS", "sum"))
            .reset_index()
        )
        ranking_aparelhos["FISCAL"] = ranking_aparelhos["FISCAL"].fillna("Não informado")
        ranking = ranking.merge(ranking_aparelhos, on="FISCAL", how="left")
        ranking["TAXA_APROVACAO_%"] = (
            100 * ranking["APROVADOS"] / ranking["CONCLUSIVOS"].replace(0, np.nan)
        ).round(1)
    ranking = ranking.sort_values(
        ["FISCALIZACOES", "FISCAL"], ascending=[False, True]
    ).reset_index(drop=True)
    ranking.insert(0, "POSICAO", range(1, len(ranking) + 1))
    if ranking.empty:
        st.info("Nenhum fiscal encontrado nos filtros selecionados.")
    else:
        st.bar_chart(
            ranking.head(10).set_index("FISCAL")["FISCALIZACOES"],
            horizontal=True, height=max(220, min(440, len(ranking) * 34))
        )
        nomes_ranking = {
            "POSICAO": "Posição", "FISCAL": "Fiscal",
            "FISCALIZACOES": "Fiscalizações", "ROTAS": "Rotas",
            "APARELHOS_IDENTIFICADOS": "Aparelhos identificados",
            "VERIFICACOES": "Registros de verificação",
            "TAXA_APROVACAO_%": "Aprovação de verificações (%)"
        }
        colunas = [c for c in nomes_ranking if c in ranking.columns]
        st.dataframe(ranking[colunas].rename(columns=nomes_ranking),
                     hide_index=True, use_container_width=True)
        st.download_button("Baixar ranking de fiscais (CSV)",
            ranking[colunas].rename(columns=nomes_ranking).to_csv(index=False).encode("utf-8-sig"),
            "ipem_ranking_fiscais.csv", mime="text/csv", key="v3_export_ranking")
        if indicadores_aparelhos is not None:
            st.caption("Aparelhos identificados: contagem distinta de número INMETRO por rota e estabelecimento; "
                       "na ausência dele, utiliza-se o número de série. Um aparelho pode ter várias verificações. "
                       "Taxa de aprovação = aprovados / (aprovados + reprovados + interditados); "
                       "registros excluídos ou sem verificação não entram no denominador.")
        else:
            st.info("Para ver aparelhos identificados e taxa de aprovação, adicione "
                    "indicadores_aparelhos.csv à pasta dados_ipem. A base histórica consolidada "
                    "sozinha não permite contar aparelhos distintos.")

    # =============================================
    # SPRINT 3 — DISTRIBUICAO HISTORICA DE CARGA
    # =============================================
    st.subheader("Distribuição da carga entre fiscais")
    st.caption(
        "Os indicadores representam volume registrado no período filtrado. "
        "Dias ativos são datas com pelo menos uma fiscalização registrada, "
        "não dias efetivamente trabalhados. Isso não mede horas de trabalho."
    )

    carga_base = filtrada.dropna(subset=["FISCAL", "DATA_FILTRO"]).copy()
    carga_base["FISCAL"] = carga_base["FISCAL"].astype(str).str.strip()
    carga_base = carga_base[
        carga_base["FISCAL"].ne("") &
        carga_base["FISCAL"].str.casefold().ne("nan")
    ].copy()

    if carga_base.empty:
        st.info("Não há fiscais com registros datados nos filtros selecionados.")
    else:
        # O número de fiscalizações se baseia nos registros consolidados
        # de visitas (rota + estabelecimento), não nas verificações brutas.
        carga = (
            carga_base.groupby("FISCAL", as_index=False)
            .agg(
                FISCALIZACOES=("COD_PROPR", "size"),
                ROTAS=("RLD_ID", "nunique"),
                DIAS_ATIVOS=("DATA_FILTRO", "nunique"),
            )
        )
        carga["FISCALIZACOES_DIA_ATIVO"] = (
            carga["FISCALIZACOES"] / carga["DIAS_ATIVOS"].replace(0, np.nan)
        ).round(2)

        if indicadores_aparelhos is not None and "APARELHOS_IDENTIFICADOS" in carga_base:
            por_fiscal = (
                carga_base.groupby("FISCAL")["APARELHOS_IDENTIFICADOS"]
                .sum(min_count=1)
                .fillna(0)
            )
            carga["APARELHOS_IDENTIFICADOS"] = (
                carga["FISCAL"].map(por_fiscal).fillna(0).astype(int)
            )

        carga = carga.sort_values(
            ["FISCALIZACOES_DIA_ATIVO", "FISCAL"],
            ascending=[False, True]
        ).reset_index(drop=True)

        media_por_fiscal = carga["FISCALIZACOES"].mean()
        amplitude = int(carga["FISCALIZACOES"].max() - carga["FISCALIZACOES"].min())
        coef_variacao = (
            100.0 * carga["FISCALIZACOES"].std(ddof=0) / media_por_fiscal
            if media_por_fiscal > 0 else 0.0
        )
        b1, b2, b3 = st.columns(3)
        b1.metric("Fiscalizações por fiscal (média)", f"{media_por_fiscal:.1f}".replace(".", ","))
        b2.metric("Diferença entre maior e menor volume", amplitude)
        b3.metric("Variação relativa entre fiscais", f"{coef_variacao:.1f}%".replace(".", ","))

        metrica = st.radio(
            "Comparar fiscais por",
            ["Fiscalizações totais", "Fiscalizações por dia ativo", "Aparelhos identificados"],
            horizontal=True,
            key="v3_metrica_carga",
            disabled=False,
        )
        coluna_metrica = {
            "Fiscalizações totais": "FISCALIZACOES",
            "Fiscalizações por dia ativo": "FISCALIZACOES_DIA_ATIVO",
            "Aparelhos identificados": "APARELHOS_IDENTIFICADOS",
        }[metrica]
        if coluna_metrica not in carga.columns:
            st.info("A contagem de aparelhos requer o arquivo indicadores_aparelhos.csv.")
        else:
            st.bar_chart(
                carga.set_index("FISCAL")[coluna_metrica].sort_values(),
                horizontal=True,
                height=max(240, min(600, 35 * len(carga))),
            )

        colunas_carga = ["FISCAL", "ROTAS", "DIAS_ATIVOS", "FISCALIZACOES",
                         "FISCALIZACOES_DIA_ATIVO"]
        if "APARELHOS_IDENTIFICADOS" in carga.columns:
            colunas_carga.append("APARELHOS_IDENTIFICADOS")
        nomes_carga = {
            "FISCAL": "Fiscal",
            "ROTAS": "Rotas",
            "DIAS_ATIVOS": "Dias com registro",
            "FISCALIZACOES": "Fiscalizações",
            "FISCALIZACOES_DIA_ATIVO": "Fiscalizações / dia com registro",
            "APARELHOS_IDENTIFICADOS": "Aparelhos identificados",
        }
        exibir_carga = carga[colunas_carga].rename(columns=nomes_carga)
        st.dataframe(exibir_carga, hide_index=True, use_container_width=True)
        st.download_button(
            "Baixar distribuição por fiscal (CSV)",
            exibir_carga.to_csv(index=False).encode("utf-8-sig"),
            "ipem_distribuicao_fiscais.csv",
            mime="text/csv",
            key="v3_export_carga",
        )
        st.caption(
            "A variação relativa é o coeficiente de variação da quantidade TOTAL "
            "de fiscalizações por fiscal no período. Diferenças podem refletir "
            "jornadas, áreas, tipos de aparelho e complexidade distintos. "
            "O indicador não prova desequilíbrio de horas ou produtividade individual."
        )

    st.subheader("Fiscalizações por mês")
    mensal = (filtrada.groupby("MES_FILTRO").size()
              .reindex(range(1, 13), fill_value=0)
              .rename_axis("MÊS").reset_index(name="FISCALIZAÇÕES"))
    mensal["MÊS"] = mensal["MÊS"].map(meses_nome)
    st.bar_chart(mensal.set_index("MÊS")["FISCALIZAÇÕES"], height=260)
    st.caption("Cada registro consolidado de rota e estabelecimento conta como uma fiscalização nesta análise.")

    st.subheader("Resumo por rota")
    if filtrada.empty:
        st.info("Nenhuma fiscalização corresponde aos filtros selecionados.")
    else:
        tabela = filtrada.groupby("RLD_ID", as_index=False).agg(
            DATA=("DATA_FILTRO", "min"),
            FISCAL=("FISCAL", lambda s: " / ".join(sorted(s.dropna().astype(str).unique()))),
            FISCALIZACOES=("COD_PROPR", "size")
        )
        # Não existem campos MOTORISTA ou distância percorrida na base histórica.
        if indicadores_aparelhos is not None and "MOTORISTA" in filtrada.columns:
            motoristas = filtrada.groupby("RLD_ID")["MOTORISTA"].agg(
                lambda x: " / ".join(sorted({str(v).strip() for v in x.dropna() if str(v).strip()}))
            )
            tabela["MOTORISTA"] = tabela["RLD_ID"].map(motoristas).replace("", "Não informado")
        else:
            tabela["MOTORISTA"] = "Não informado"
        tabela["DISTANCIA_ESTIMADA_KM"] = pd.Series(pd.NA, index=tabela.index, dtype="Float64")
        tabela = tabela[["RLD_ID", "DATA", "FISCAL", "MOTORISTA",
                         "FISCALIZACOES", "DISTANCIA_ESTIMADA_KM"]]
        st.dataframe(
            tabela, hide_index=True, use_container_width=True, height=390,
            column_config={
                "RLD_ID": st.column_config.NumberColumn("Rota", format="%d"),
                "DATA": st.column_config.DateColumn("Data", format="DD/MM/YYYY"),
                "FISCAL": "Fiscal", "MOTORISTA": "Motorista",
                "FISCALIZACOES": st.column_config.NumberColumn("Fiscalizações", format="%d"),
                "DISTANCIA_ESTIMADA_KM": st.column_config.NumberColumn(
                    "Distância viária estimada (km)", format="%.2f"
                ),
            },
        )
        csv_geral = tabela.copy()
        csv_geral["DATA"] = csv_geral["DATA"].dt.strftime("%d/%m/%Y")
        st.download_button(
            "Baixar resumo filtrado (CSV)", csv_geral.to_csv(index=False).encode("utf-8-sig"),
            "ipem_resumo_rotas_filtrado.csv", mime="text/csv", key="v3_export_geral"
        )

    with st.expander("Indicadores ainda não disponíveis na fonte"):
        st.info(
            "Aprovação e motorista vêm do arquivo complementar indicadores_aparelhos.csv quando disponível. "
            "Quilometragem efetivamente percorrida não consta no histórico. A coluna de distância permanece vazia "
            "até existir uma estimativa viária calculada para cada rota, com condições "
            "de partida e encerramento definidas. Não são apresentados valores inventados."
        )
    st.caption(
        "RLD_ID é um agrupamento cadastral. Os horários são referências cronológicas, "
        "e não comprovação da operação realizada."
    )

with aba_historicas:
    ids = resumo["RLD_ID"].astype(int).tolist()
    pidx = ids.index(1863587) if 1863587 in ids else 0
    escolha = st.selectbox("Selecionar RLD_ID",ids,index=pidx,
        format_func=lambda x: f"{x} | {int(resumo.loc[resumo.RLD_ID==x,'FISCALIZACOES'].iloc[0])} fiscalizações")
    rota = base[base.RLD_ID==escolha].sort_values("ORDEM_HISTORICA").copy()
    local = rota[rota.LOCALIZADA].copy()
    unico = posicoes_unicas(rota)
    c1, c2 = st.columns(2)
    c1.metric("Fiscalizações", len(rota))
    c2.metric("Posições distintas", len(unico))
    st.dataframe(
        rota[["ORDEM_HISTORICA", "ESTABELECIMENTO", "ENDERECO", "COD_PROPR"]],
        hide_index=True, use_container_width=True, height=310,
        column_config={"ORDEM_HISTORICA": "Sequência", "COD_PROPR": "Código do estabelecimento"}
    )
    st.download_button("Baixar registros da rota",rota.to_csv(index=False).encode("utf-8-sig"),
                       f"ipem_rota_{escolha}.csv",mime="text/csv")
    if len(local):
        st.subheader("Mapa histórico: ordem cronológica dos registros localizados")
        # Histórico numerado pelos números originais, inclusive lacunas. Mesmo local agrega rótulos.
        coords_hist=[POLO]+[(float(r.LATITUDE),float(r.LONGITUDE)) for r in local.itertuples()]
        tit_hist=["Polo IPEM"]+[f"{int(r.ORDEM_HISTORICA)} — {r.ESTABELECIMENTO}" for r in local.itertuples()]
        # Rótulo do histórico será a ordem original através de helper específico abaixo.
        m=folium.Map(location=[float(local.LATITUDE.mean()),float(local.LONGITUDE.mean())],zoom_start=13,tiles=None)
        folium.TileLayer(tiles="https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
                         attr="OpenStreetMap contributors | OpenTopoMap").add_to(m)
        pontos_grupo={}
        for r in local.itertuples():
            p=(float(r.LATITUDE),float(r.LONGITUDE))
            pontos_grupo.setdefault(p,[]).append((int(r.ORDEM_HISTORICA),f"{r.ESTABELECIMENTO} | {r.ENDERECO}"))
        for (lat,lon), registros in pontos_grupo.items():
            rotulo=",".join(str(n) for n,_ in registros)
            largura=min(180,max(32,20+len(rotulo)*8))
            texto="<hr>".join(f"{n}. {escape(v)}" for n,v in registros)
            html=f'<div style="border:2px solid white;border-radius:14px;color:white;background:#2563eb;text-align:center;font-weight:bold;padding:6px;white-space:nowrap">{escape(rotulo)}</div>'
            folium.Marker([lat,lon],tooltip=f"Fiscalizações: {rotulo}",popup=folium.Popup(texto,max_width=420),
               icon=folium.DivIcon(html=html,icon_size=(largura,34),icon_anchor=(largura//2,17))).add_to(m)
        folium.Marker(POLO,tooltip="Polo de partida",icon=folium.Icon(color="red",icon="home")).add_to(m)
        # Deliberadamente não conecta visitas incompletas como rota verdadeira.
        m.fit_bounds([POLO]+list(pontos_grupo))
        exibir_mapa(m)
        st.caption("Números = ordem cronológica original; ausência de número indica visita sem coordenadas. "
                   "Sem traçado de percurso completo quando há visitas não localizadas.")
    else:
        st.info("Esta rota está catalogada, mas ainda não possui visitas geolocalizadas.")
    st.subheader("Otimização para a rota selecionada")
    if len(local) != len(rota):
        st.warning("Rota geograficamente incompleta: a otimização possível será PARCIAL e não poderá demonstrar economia histórica integral.")
    if len(unico)>25:
        st.warning("Mais de 25 posições: selecione um subconjunto na aba Planejar nova rota.")
    elif len(unico):
        modalidades=["Circuito fechado","Rota aberta","Destino específico"]
        mod=st.radio("Condição de encerramento simulada",modalidades,horizontal=True,key="mod_hist")
        fim = None
        if mod=="Destino específico":
            fim=st.selectbox("Último estabelecimento",list(range(1,len(unico)+1)),
               format_func=lambda i: f"{unico.iloc[i-1]['ESTABELECIMENTO']} | {unico.iloc[i-1]['ENDERECO']}",key="fim_hist")
        if st.button("Otimizar esta rota",type="primary",key="otim_hist"):
            try:
                coords=[POLO]+[(float(r.LATITUDE),float(r.LONGITUDE)) for r in unico.itertuples()]
                km,mins,seq,dist_m,tempo_s=detalhar_comparacao(rota,coords,unico,mod,fim)
                if len(local)==len(rota):
                    # Comparação consolidada: mesmíssimas posições, ordem por primeira ocorrência.
                    indice_coord={p:i for i,p in enumerate(coords)}
                    seq_hist=[0]+[indice_coord[(float(r.LATITUDE),float(r.LONGITUDE))] for r in unico.itertuples()]
                    if mod=="Circuito fechado":
                        seq_hist += [0]
                    elif mod=="Destino específico":
                        # Não se pode fixar o último ponto sem modificar a ordem histórica observada.
                        seq_hist=[]
                    if seq_hist:
                        hist_km=total_percurso(dist_m,seq_hist)/1000
                        st.metric("Histórica consolidada (mesma hipótese de término)",f"{hist_km:.2f} km")
                        st.caption("Comparação ilustrativa: agrupamento por primeira visita, não reconstituição auditada. "
                                   "A rota aberta termina na última visita histórica, que pode diferir do ponto final otimizado.")
                else:
                    st.caption("Não há comparação total porque faltam posições geográficas.")
            except (requests.RequestException,RuntimeError,ValueError,AssertionError) as exc:
                st.error(f"Não foi possível otimizar: {exc}")
    with st.expander("Cadastrar coordenadas para esta rota"):
        painel_geo(rota,manuais)

with aba_planejar:
    st.subheader("Planejamento livre a partir das fiscalizações cadastradas")
    st.caption("Selecione locais de qualquer rota histórica com coordenadas disponíveis. "
               "Dois registros na mesma coordenada contam como duas fiscalizações, mas uma parada.")
    disponiveis=base[base.LOCALIZADA].copy().reset_index(drop=True)
    disponiveis["ID_SELECAO"]=disponiveis.index
    nomes={int(r.ID_SELECAO): f"Rota {r.RLD_ID} | {r.ESTABELECIMENTO} | {r.ENDERECO}" for r in disponiveis.itertuples()}
    ids_sel=st.multiselect("Fiscalizações a incluir",options=disponiveis.ID_SELECAO.tolist(),
                           format_func=lambda i:nomes[i], key="selecoes_v2")
    escolhidas=disponiveis[disponiveis.ID_SELECAO.isin(ids_sel)].copy()
    pontos=escolhidas.drop_duplicates(["LATITUDE","LONGITUDE"]).reset_index(drop=True)
    c1,c2=st.columns(2)
    c1.metric("Fiscalizações selecionadas",len(escolhidas))
    c2.metric("Paradas físicas distintas",len(pontos))
    if len(escolhidas):
        st.dataframe(escolhidas[["RLD_ID","ESTABELECIMENTO","ENDERECO"]],hide_index=True,use_container_width=True)
    modo=st.radio("Encerramento",["Circuito fechado","Rota aberta","Destino específico"],horizontal=True,key="mod_livre")
    fim=None
    if modo=="Destino específico" and len(pontos):
        fim=st.selectbox("Local de encerramento",list(range(1,len(pontos)+1)),
                         format_func=lambda i:f"{pontos.iloc[i-1]['ESTABELECIMENTO']} | {pontos.iloc[i-1]['ENDERECO']}")
    if len(pontos)>25:
        st.warning("Para evitar sobrecarregar a API de demonstração do OSRM, selecione até 25 posições físicas por planejamento.")
    if st.button("Calcular rota planejada",type="primary",disabled=not (1<=len(pontos)<=25)):
        try:
            coords=[POLO]+[(float(r.LATITUDE),float(r.LONGITUDE)) for r in pontos.itertuples()]
            detalhar_comparacao(escolhidas,coords,pontos,modo,fim)
        except (requests.RequestException,RuntimeError,ValueError,AssertionError) as exc:
            st.error(f"Não foi possível otimizar: {exc}")
    st.info("As localizações podem ser ampliadas pelo cadastro de coordenadas na aba Rotas históricas. "
            "Não há geocodificação automática em massa nesta versão; a API pública OSRM é usada apenas para pequenos conjuntos de destinos.")
with aba_cadastro:
    painel_cadastro(BASE)


# Módulo final: resultados previamente calculados e auditoria de qualidade.
# Não aceita coordenadas preliminares como confirmadas e não chama serviços externos.
with aba_resultados:
    st.subheader("Resultados demonstrativos e qualidade dos dados")
    st.caption("Comparações referem-se a hipóteses de roteirização, não a trajetos efetivamente percorridos em 2018.")
    caminho_piloto = BASE / "resultados_piloto.csv"
    if caminho_piloto.exists():
        rp = pd.read_csv(caminho_piloto, encoding="utf-8-sig").iloc[0]
        st.markdown("#### Rota piloto 1863587 — circuito fechado simulado")
        a, b, c, d = st.columns(4)
        a.metric("Sequência histórica (estimada)", f"{rp['DISTANCIA_HISTORICA_ESTIMADA_KM']:.2f} km")
        b.metric("Sequência otimizada", f"{rp['DISTANCIA_OTIMIZADA_KM']:.2f} km")
        c.metric("Redução potencial", f"{rp['REDUCAO_POTENCIAL_KM']:.2f} km")
        d.metric("Redução percentual potencial", f"{rp['REDUCAO_POTENCIAL_PCT']:.2f}%")
        st.write(f"Tempo viário estimado: {rp['TEMPO_HISTORICO_ESTIMADO_MIN']:.1f} min → {rp['TEMPO_OTIMIZADO_MIN']:.1f} min; redução potencial de {rp['REDUCAO_POTENCIAL_MIN']:.1f} min.")
        st.warning("Esta comparação contém apenas 21 posições físicas distintas, de 26 registros com coordenadas e 27 fiscalizações históricas. Trata-se de reconstrução simulada com origem e retorno no Polo Regional, não de comprovação de economia efetiva.")
    st.markdown("#### Qualidade dos endereços")
    arq = BASE / "auditoria_geocodificacao_ipem_4862.csv"
    if arq.exists():
        aq = pd.read_csv(arq, encoding="utf-8-sig", low_memory=False)
        t1,t2,t3=st.columns(3)
        t1.metric("Endereços geocodificados", len(aq))
        t2.metric("Candidatos sem alerta de rua", int(aq['CANDIDATO_SEM_ALERTA_RUA'].fillna(False).sum()))
        t3.metric("Validações finais confirmadas", int(aq['VALIDACAO_FINAL'].eq('VALIDADO').sum()))
        contagem=aq['TRIAGEM_GEO'].value_counts().rename_axis('Triagem').reset_index(name='Endereços')
        st.dataframe(contagem,hide_index=True,use_container_width=True)
        st.caption("Triagem automatizada não é validação humana. Coordenadas de cidade/bairro não devem alimentar diretamente a roteirização.")
    cobertura = BASE / "cobertura_rotas_ipem_4862.csv"
    if cobertura.exists():
        cr=pd.read_csv(cobertura,encoding="utf-8-sig")
        st.markdown("#### Rotas candidatas à conferência")
        st.metric("Rotas sem alerta de rua em todos os registros",int(cr['TODOS_SEM_ALERTA_RUA'].fillna(False).sum()))
        st.dataframe(cr.loc[cr['TODOS_SEM_ALERTA_RUA'].eq(True), ['RLD_ID','DATA','FISCAL','FISCALIZACOES','CANDIDATOS_SEM_ALERTA_RUA']].head(100),hide_index=True,use_container_width=True)
        st.caption("As rotas exibidas são candidatas à revisão, ainda não aprovadas para comparação de economia viária.")
    reg = BASE / "demanda_por_regional.csv"
    if reg.exists():
        st.markdown("#### Demanda histórica por regional")
        demanda=pd.read_csv(reg,encoding="utf-8-sig")
        st.bar_chart(demanda.set_index('REGIONAL')['FISCALIZACOES'])
        st.dataframe(demanda,hide_index=True,use_container_width=True)
        st.caption("A coluna REGIONAL identifica a unidade administrativa; não necessariamente o município de cada estabelecimento.")
    st.markdown("#### Documentação")
    st.info("Relatório técnico: RELATORIO_TECNICO_FINAL.md. A composição fiscal + motorista e o tipo de fiscalização não estão plenamente demonstrados nesta base.")

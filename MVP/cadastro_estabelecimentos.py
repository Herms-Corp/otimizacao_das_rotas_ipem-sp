"""Cadastro manual de novos estabelecimentos — IPEM-SP MVP v3.

Persistência local em dados_ipem/novos_estabelecimentos.csv.
A gravação local NÃO é persistente no Streamlit Community Cloud.
"""
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import os
import re
import tempfile
import unicodedata

import pandas as pd
import requests
import streamlit as st
import folium
import streamlit.components.v1 as components

COLUNAS = [
    "ID_NOVO", "ESTABELECIMENTO", "LOGRADOURO", "NUMERO", "BAIRRO",
    "MUNICIPIO", "UF", "CEP", "ENDERECO", "LATITUDE", "LONGITUDE",
    "STATUS_GEO", "FONTE_GEO", "CADASTRADO_EM_UTC"
]


def _normalizar(valor):
    t = unicodedata.normalize("NFKD", str(valor).strip().casefold())
    return re.sub(r"\s+", " ", "".join(c for c in t if not unicodedata.combining(c)))


def _arquivo(base):
    return Path(base) / "novos_estabelecimentos.csv"


def _ler(base):
    caminho = _arquivo(base)
    if not caminho.exists() or caminho.stat().st_size == 0:
        return pd.DataFrame(columns=COLUNAS)
    df = pd.read_csv(caminho, dtype={"CEP": "string", "NUMERO": "string", "ID_NOVO": "string"}, encoding="utf-8-sig")
    for coluna in COLUNAS:
        if coluna not in df.columns:
            df[coluna] = pd.NA
    df["LATITUDE"] = pd.to_numeric(df["LATITUDE"], errors="coerce")
    df["LONGITUDE"] = pd.to_numeric(df["LONGITUDE"], errors="coerce")
    return df[COLUNAS]


def _gravar(base, df):
    """Grava substituindo atomicamente o CSV; indicado apenas para uso local de um usuário."""
    diretorio = Path(base)
    diretorio.mkdir(parents=True, exist_ok=True)
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", newline="", suffix=".csv",
            prefix="cadastro_", dir=diretorio, delete=False
        ) as f:
            temporario = Path(f.name)
            df.to_csv(f, index=False)
        os.replace(temporario, _arquivo(base))
    finally:
        if temporario is not None and temporario.exists():
            temporario.unlink()


def _validar(latitude, longitude, possui_coordenadas):
    if not possui_coordenadas:
        return None, None, "PENDENTE_COORDENADAS"
    try:
        lat, lon = float(latitude.replace(",", ".")), float(longitude.replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError("Informe latitude e longitude numéricas. Ex.: -23.179828 e -45.880853.")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Latitude deve estar entre -90 e 90; longitude entre -180 e 180.")
    if lat == 0 and lon == 0:
        raise ValueError("As coordenadas 0,0 provavelmente não são o endereço informado.")
    return lat, lon, "PENDENTE_VALIDACAO_MANUAL"


def consultar_cep(cep):
    """Consulta ViaCEP. Retorna dados cadastrais; nao fornece coordenadas."""
    numeros = re.sub(r"\D", "", str(cep))
    if len(numeros) != 8:
        raise ValueError("Informe um CEP com oito dígitos, por exemplo 12210-200.")
    try:
        resposta = requests.get(
            f"https://viacep.com.br/ws/{numeros}/json/",
            headers={"Accept": "application/json"},
            timeout=12,
        )
        resposta.raise_for_status()
        dados = resposta.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError("Não foi possível consultar o ViaCEP. Verifique a internet e tente novamente.") from exc
    if dados.get("erro"):
        raise ValueError("CEP não encontrado. Confira o número ou preencha os dados manualmente.")
    return {
        "endereco": str(dados.get("logradouro") or "").strip(),
        "bairro": str(dados.get("bairro") or "").strip(),
        "municipio": str(dados.get("localidade") or "").strip(),
        "uf": str(dados.get("uf") or "SP").strip().upper(),
        "cep": numeros[:5] + "-" + numeros[5:],
    }


def painel_cadastro(base):
    st.subheader("Cadastrar novo estabelecimento")
    st.caption(
        "Cadastre locais que ainda não constam do histórico. "
        "A informação é salva em CSV LOCAL; ainda não é enviada ao OR-Tools nem a um banco online."
    )

    # As chaves da sessão são inicializadas ANTES dos widgets da página.
    chaves = {
        "cad_nome": "", "cad_endereco": "", "cad_numero": "",
        "cad_bairro": "", "cad_municipio": "", "cad_uf": "SP",
        "cad_cep": "", "cad_possui": False,
        "cad_lat": "", "cad_lon": "", "cad_fonte": "",
    }
    for chave, valor in chaves.items():
        if chave not in st.session_state:
            st.session_state[chave] = valor

    st.markdown("#### Buscar endereço pelo CEP")
    c_cep, c_busca = st.columns([3, 1], vertical_alignment="bottom")
    c_cep.text_input("CEP", placeholder="12210-200", key="cad_cep")
    buscar = c_busca.button("Buscar CEP", use_container_width=True)

    if buscar:
        try:
            endereco_cep = consultar_cep(st.session_state["cad_cep"])
            # Permite que o usuário corrija/complemente o resultado da consulta.
            for campo, chave in (
                ("endereco", "cad_endereco"), ("bairro", "cad_bairro"),
                ("municipio", "cad_municipio"), ("uf", "cad_uf")
            ):
                st.session_state[chave] = endereco_cep[campo]
            if endereco_cep["endereco"]:
                st.success("CEP encontrado. Confira os dados e informe o número do imóvel.")
            else:
                st.warning("CEP localizado, mas sem logradouro específico. Preencha o endereço manualmente.")
        except (ValueError, RuntimeError) as exc:
            st.warning(str(exc))

    st.caption("A consulta é opcional: você também pode preencher e corrigir o endereço manualmente. O CEP não fornece latitude e longitude.")

    # Fora do st.form: o checkbox precisa provocar uma nova execução da página
    # para mostrar ou esconder os campos de coordenadas imediatamente.
    possui = st.checkbox(
        "Já tenho latitude e longitude deste local",
        key="cad_possui",
    )

    with st.form("form_novo_estabelecimento", clear_on_submit=False):
        estabelecimento = st.text_input("Nome do estabelecimento *", key="cad_nome")
        c1, c2 = st.columns([3, 1])
        logradouro = c1.text_input("Endereço *", key="cad_endereco")
        numero = c2.text_input("Número *", placeholder="Ex.: 759 ou S/N", key="cad_numero")
        c3, c4 = st.columns(2)
        bairro = c3.text_input("Bairro", key="cad_bairro")
        municipio = c4.text_input("Município *", key="cad_municipio")
        c5, c6 = st.columns(2)
        uf = c5.text_input("UF", max_chars=2, key="cad_uf")
        cep = st.session_state["cad_cep"]
        st.caption(f"CEP informado: {cep or 'não informado'}")
        lat_texto, lon_texto, fonte = "", "", ""
        if possui:
            c7, c8 = st.columns(2)
            lat_texto = c7.text_input("Latitude *", placeholder="-23.179828", key="cad_lat")
            lon_texto = c8.text_input("Longitude *", placeholder="-45.880853", key="cad_lon")
            fonte = st.text_input("Fonte das coordenadas *", placeholder="Ex.: conferência em mapa", key="cad_fonte")
        enviar = st.form_submit_button("Salvar estabelecimento", type="primary")

    if enviar:
        try:
            if not all(x.strip() for x in [estabelecimento, logradouro, numero, municipio, uf]):
                raise ValueError("Preencha os campos obrigatórios marcados com *.")
            if not re.fullmatch(r"[A-Za-z]{2}", uf.strip()):
                raise ValueError("Informe a UF com duas letras (ex.: SP).")
            cep_numeros = re.sub(r"\D", "", cep)
            if cep and len(cep_numeros) != 8:
                raise ValueError("CEP deve conter oito números.")
            latitude, longitude, status = _validar(lat_texto, lon_texto, possui)
            if possui and not fonte.strip():
                raise ValueError("Informe a fonte das coordenadas para posterior validação.")
            anterior = _ler(base)
            chave = (
                _normalizar(estabelecimento), _normalizar(logradouro),
                _normalizar(numero), _normalizar(municipio), _normalizar(uf)
            )
            existentes = set(zip(*[
                anterior[col].fillna("").map(_normalizar).tolist()
                for col in ["ESTABELECIMENTO", "LOGRADOURO", "NUMERO", "MUNICIPIO", "UF"]
            ]))
            if chave in existentes:
                raise ValueError("Esse estabelecimento com o mesmo endereço já está no cadastro manual.")
            endereco = f"{logradouro.strip()}, {numero.strip()}"
            if bairro.strip():
                endereco += f" - {bairro.strip()}"
            endereco += f" - {municipio.strip()} / {uf.strip().upper()}"
            if cep_numeros:
                endereco += f" - CEP: {cep_numeros[:5]}-{cep_numeros[5:]}"
            novo = {
                "ID_NOVO": uuid4().hex, "ESTABELECIMENTO": estabelecimento.strip(),
                "LOGRADOURO": logradouro.strip(), "NUMERO": numero.strip(),
                "BAIRRO": bairro.strip(), "MUNICIPIO": municipio.strip(),
                "UF": uf.strip().upper(), "CEP": cep_numeros,
                "ENDERECO": endereco, "LATITUDE": latitude, "LONGITUDE": longitude,
                "STATUS_GEO": status, "FONTE_GEO": fonte.strip(),
                "CADASTRADO_EM_UTC": datetime.now(timezone.utc).isoformat()
            }
            atualizado = pd.concat([anterior, pd.DataFrame([novo])], ignore_index=True)
            _gravar(base, atualizado)
            st.success("Estabelecimento salvo no cadastro local.")
        except (ValueError, OSError, PermissionError, pd.errors.ParserError) as exc:
            st.error(f"Não foi possível cadastrar: {exc}")

    dados = _ler(base)
    st.markdown("#### Estabelecimentos cadastrados manualmente")
    if dados.empty:
        st.info("Nenhum estabelecimento novo cadastrado ainda.")
        return
    localizados = dados.dropna(subset=["LATITUDE", "LONGITUDE"]).copy()
    c1, c2 = st.columns(2)
    c1.metric("Estabelecimentos cadastrados", len(dados))
    c2.metric("Com coordenadas para revisão", len(localizados))
    st.dataframe(
        dados[["ESTABELECIMENTO", "ENDERECO", "STATUS_GEO", "LATITUDE", "LONGITUDE"]],
        hide_index=True, use_container_width=True
    )
    st.download_button(
        "Baixar cadastro (CSV)", dados.to_csv(index=False).encode("utf-8-sig"),
        "novos_estabelecimentos.csv", mime="text/csv"
    )
    if not localizados.empty:
        st.markdown("#### Prévia dos pontos informados")
        m = folium.Map(
            location=[float(localizados["LATITUDE"].mean()), float(localizados["LONGITUDE"].mean())],
            zoom_start=12, tiles=None
        )
        folium.TileLayer(
            tiles="https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
            attr="OpenStreetMap contributors | OpenTopoMap"
        ).add_to(m)
        for r in localizados.itertuples():
            folium.Marker(
                [float(r.LATITUDE), float(r.LONGITUDE)],
                tooltip=str(r.ESTABELECIMENTO),
                popup=folium.Popup(str(r.ENDERECO), max_width=350)
            ).add_to(m)
        m.fit_bounds(localizados[["LATITUDE", "LONGITUDE"]].values.tolist())
        components.html(m._repr_html_(), height=450)
        st.caption("Pontos informados manualmente, ainda não validados nem liberados para otimização.")

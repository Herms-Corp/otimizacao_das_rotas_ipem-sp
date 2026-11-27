# IPEM-SP — Entrega demonstrativa final

## Início rápido (Windows, CMD)

1. Extraia o ZIP; abra o CMD dentro da pasta `IPEM_ENTREGA_FINAL`.
2. Instale dependências em ambiente virtual (recomendado):
   `python -m venv .venv`
   `.venv\Scripts\activate`
   `python -m pip install -r requirements.txt`
3. Rode: `python -m streamlit run app_v3.py`
4. Abra http://localhost:8501.

**Se a versão v3 antiga estiver rodando, use outra porta:** `python -m streamlit run app_v3.py --server.port 8502`.

## O que testar

- Visão geral: filtros por data/mês/fiscal e ranking.
- Resultados e qualidade: rota piloto, triagem e demanda por regional (funciona sem internet).
- Rotas históricas e otimização: o cálculo online consulta OSRM; requer internet.
- Cadastro: salva apenas no CSV local.

## O que não está incluído

- `indicadores_aparelhos.csv` não estava no ZIP recebido: o ranking por aparelhos, motorista e aprovação só funciona se esse arquivo original for copiado para `dados_ipem/`.
- Não se inclui chave de API. Não é necessário consultar Geoapify para visualizar as auditorias já salvas.
- Coordenadas preliminares não são liberadas automaticamente à otimização.
- Não há banco online nem implantação pública automática.

Leia `RELATORIO_TECNICO_FINAL.md` para metodologia, seis respostas do cliente, resultados e limitações.

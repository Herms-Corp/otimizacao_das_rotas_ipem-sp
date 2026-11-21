# 📌 MVP - Otimização das Rotas das Equipes de Fiscalização do IPEM-SP

## 🎯 Objetivo do MVP

> Desenvolver e demonstrar uma solução de apoio ao planejamento das fiscalizações do IPEM-SP, utilizando dados históricos, geocodificação, matrizes viárias e Pesquisa Operacional.

- **Problema:** rotas de fiscalização podem implicar deslocamentos desnecessários, e a ausência de uma visão consolidada dificulta a análise de demanda e carga de trabalho.
- **Hipótese:** reordenar visitas por meio de um modelo de roteirização pode diminuir a distância e o tempo **estimados** de deslocamento, mantendo o conjunto de destinos atendidos.
- **Valor entregue:** dashboard gerencial, consulta ao histórico, planejamento de rotas, visualização em mapas, comparação de cenários e exportação de dados para apoiar decisões.

---

## 📝 Descrição da Solução

> MVP acadêmico desenvolvido em Python e Streamlit, com dados históricos de 2018 e roteirização de **uma equipe por simulação** utilizando OR-Tools e matrizes de distância e tempo do OSRM.

**Funcionalidades incluídas:**
- Visão geral com indicadores, filtros temporais, ranking de fiscais e análise da distribuição dos registros.
- Consulta às rotas históricas, exibição de paradas em mapa e otimização da sequência de visitas para destinos com coordenadas utilizáveis.
- Planejamento de uma nova rota por seleção de destinos disponíveis.
- Cadastro manual de estabelecimentos, consulta de endereço por CEP e registro opcional de coordenadas.
- Auditoria dos endereços geocodificados, identificação de rotas candidatas à conferência e exibição dos resultados quantitativos da rota piloto.
- Exportação de tabelas e resultados em CSV.

**Limitações conhecidas e escopo reduzido:**
- Os deslocamentos históricos foram **reconstruídos por hipótese** a partir da ordem registrada; não são trajetos comprovados por GPS.
- Das 27 fiscalizações do piloto, a simulação quantitativa considera 21 posições físicas distintas, com um registro sem coordenada utilizável.
- As coordenadas geradas em lote são candidatas à validação, não automaticamente confirmadas para roteirização.
- Não há validação operacional da distribuição entre múltiplas equipes fiscal + motorista: faltam dados completos de composição, jornada e tempos de atendimento.
- O cadastro manual é persistido em CSV local; essa persistência não é garantida em hospedagem pública do Streamlit.
- Indicadores de aparelhos, aprovação e motorista dependem do arquivo complementar `indicadores_aparelhos.csv`, não incluído no pacote final consolidado analisado.

---

## 👥 Personas / Usuários-Alvo

- **Persona 1 — Gestor/coordenador de fiscalização do IPEM-SP:** precisa acompanhar o volume histórico, a distribuição por fiscal e regional e o potencial de redução dos deslocamentos para apoiar o planejamento.
- **Persona 2 — Fiscal responsável pela execução de visitas:** precisa consultar destinos e visualizar uma sequência de atendimento planejada, considerando as condições e limitações da simulação.

---

## 🔑 User Stories (Backlog do MVP)

| ID | User Story | Prioridade | Estimativa |
|---|---|---|---|
| US1 | Como **gestor**, quero consultar as rotas e fiscalizações históricas por período e fiscal para compreender a distribuição do trabalho. | Alta | 5 pontos |
| US2 | Como **gestor**, quero visualizar ranking e indicadores de volume por fiscal para identificar diferenças na distribuição dos registros. | Alta | 5 pontos |
| US3 | Como **fiscal**, quero visualizar em mapa as paradas de uma rota histórica para conferir os locais cadastrados. | Alta | 5 pontos |
| US4 | Como **planejador**, quero otimizar a sequência de destinos com coordenadas disponíveis para estimar uma rota com menor deslocamento. | Alta | 8 pontos |
| US5 | Como **gestor**, quero comparar distâncias e tempos estimados dos cenários histórico reconstruído e otimizado para avaliar ganhos potenciais. | Alta | 8 pontos |
| US6 | Como **usuário**, quero cadastrar um estabelecimento e consultar seu endereço pelo CEP para facilitar a inclusão de destinos. | Média | 5 pontos |
| US7 | Como **analista**, quero distinguir coordenadas candidatas e pendentes de validação para evitar conclusões baseadas em localizações imprecisas. | Alta | 5 pontos |
| US8 | Como **gestor**, quero exportar dados e resultados em CSV para documentar e analisar a operação. | Média | 3 pontos |

> **Nota:** as estimativas em pontos são uma proposta de registro do backlog para conferência pela equipe, e não evidência de pontuação previamente aprovada nas sprints.

---

## 📅 Sprint(s) Relacionadas

| Sprint | Entregas Principais | Status |
|---|---|---|
| 01 | Consolidação e tratamento do histórico de fiscalizações; entendimento dos agrupamentos e endereços. | Concluída no escopo apresentado |
| 02 | MVP inicial de consulta, mapas e otimização da sequência de visitas; estrutura de planejamento. | Concluída no escopo apresentado |
| 03 | Dashboard ampliado, cadastro de estabelecimentos, geocodificação em lote, auditoria geográfica, cenário quantitativo piloto e documentação técnica. | Entrega preparada; validação local e publicação ainda a confirmar |

---

## 📊 Critérios de Aceitação

- O MVP deve carregar a base histórica consolidada com **5.381 registros distribuídos em 800 agrupamentos**.
- Deve permitir filtrar e consultar rotas históricas e indicadores, incluindo a análise por fiscal.
- Deve exibir no mapa os destinos com coordenadas e informar limitações quando faltar localização confiável.
- Deve calcular, com OR-Tools e matriz viária, uma sequência que contemple os destinos selecionados dentro dos limites da simulação.
- Deve apresentar uma comparação reproduzível de distância e tempo para a rota piloto, sem chamar de deslocamento real os valores reconstruídos.
- Deve possibilitar exportar resultados e cadastrar novos estabelecimentos localmente.
- Deve identificar dados geográficos ainda não validados, sem tratá-los automaticamente como pontos confirmados.
- Deve possuir documentação de instalação, método, limitações e evidências da Sprint 3.

**Status de verificação:** sintaxe dos módulos e recálculo dos arquivos do piloto foram verificados no pacote de entrega; testes completos da interface no computador do usuário e publicação pública dependem de confirmação.

---

## 📈 Métricas de Validação

| Métrica | Resultado / Situação |
|---|---|
| Rotas históricas cadastradas | **800** |
| Registros históricos consolidados | **5.381** |
| Endereços únicos identificados | **5.026** |
| Endereços processados pela Geoapify | **4.862** de 5.026 (**96,7%** de cobertura de processamento, não de validação) |
| Endereços candidatos prioritários à conferência | **2.735**; nenhum automaticamente aprovado como validação final |
| Rotas integralmente candidatas sem alerta de similaridade de rua | **87**, ainda sujeitas a conferência |
| Distância estimada no cenário piloto histórico reconstruído | **186,82 km** |
| Distância estimada no cenário piloto otimizado | **175,15 km** |
| Redução potencial de distância no piloto | **11,68 km (6,25%)** |
| Tempo de viagem estimado: histórico × otimizado | **217,38 min × 193,80 min** |
| Redução potencial de tempo no piloto | **23,58 min (10,85%)** |
| Usuários que testaram e feedback formal | **Não documentados nesta entrega**; inserir somente após coleta real |

> **Interpretação:** os ganhos se referem ao cenário **simulado e parcial** da rota `RLD_ID 1863587`, com circuito fechado no polo e 21 posições físicas distintas. Não são economias observadas em campo e não podem ser extrapoladas às 800 rotas.

---

## 🚀 Próximos Passos

- Validar coordenadas prioritárias, começando pelas rotas candidatas, antes de ampliar os cálculos do OSRM/OR-Tools.
- Confirmar o funcionamento integral do aplicativo no ambiente de demonstração e a publicação pelo repositório oficial da equipe.
- Incorporar, se disponibilizados e verificados, dados de motorista, tipos de fiscalização, resultados de aprovação, jornada e duração de atendimento.
- Evoluir da otimização de sequência para o balanceamento operacional entre equipes compostas por fiscal e motorista, condicionado à disponibilidade desses dados.
- Substituir a persistência local do cadastro por armazenamento apropriado para ambiente público.
- Realizar testes de usabilidade e registrar feedback efetivo dos usuários do cliente.

---

## 📂 Anexos / Evidências

**Arquivos existentes no pacote de entrega:**
- [`app_v3.py`](../app_v3.py) — aplicativo Streamlit.
- [`RELATORIO_TECNICO_FINAL.md`](../RELATORIO_TECNICO_FINAL.md) — metodologia, resultados, limitações e respostas às questões do cliente.
- [`README_ENTREGA.md`](../README_ENTREGA.md) — instruções de execução.
- [`dados_ipem/resultados_piloto.csv`](../dados_ipem/resultados_piloto.csv) — resultados numéricos reproduzíveis.
- [`dados_ipem/auditoria_geocodificacao_ipem_4862.csv`](../dados_ipem/auditoria_geocodificacao_ipem_4862.csv) — auditoria de endereços.
- [`dados_ipem/cobertura_rotas_ipem_4862.csv`](../dados_ipem/cobertura_rotas_ipem_4862.csv) — cobertura e triagem das rotas.
- [`scripts/recalcular_piloto.py`](../scripts/recalcular_piloto.py) — reprodução do resultado quantitativo.

**Evidências visuais pendentes de inclusão no GitHub:** capturas reais da Visão Geral, mapa histórico, rota otimizada, resultados do piloto e demonstração do cadastro. Vídeo do MVP: inserir link somente após publicação.

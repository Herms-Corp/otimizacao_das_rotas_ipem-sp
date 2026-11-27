# Relatório técnico — Otimização das rotas de fiscalização do IPEM-SP

**Projeto acadêmico — Logística / API 2026-2 | Base histórica de 2018**  
**Status:** MVP demonstrativo, com limitações de validação geográfica e operacional.

## 1. Desafio e método

O problema do cliente é planejar as fiscalizações minimizando deslocamentos e tempos de viagem, apoiando a distribuição da carga de trabalho. A base consolidada contém **5,381 registros** em **800 agrupamentos RLD_ID** (a vírgula indica milhar neste relatório). Os registros não constituem rastreamento GPS de rotas reais.

Utilizamos Python, pandas, Streamlit, Geoapify (geocodificação), OSRM (distâncias/tempos viários) e OR-Tools (sequenciamento de uma equipe). As matrizes já armazenadas são reproduzíveis offline para o piloto.

## 2. Tratamento e geocodificação

- Endereços únicos: **5.026**; elegíveis ao processamento automático: **4.862**; incompletos: **164**.
- Os cinco lotes de geocodificação foram coletados.
- Candidatos prioritários à validação: **2.735**, incluindo 368 com revisão do nome da rua.
- Candidatos sem alerta de rua: **2367**.
- Rotas com todos os registros candidatos sem alerta de rua: **87**.
- **Todas as 4.862 linhas ainda estavam com VALIDACAO_FINAL = NAO_VALIDADO** no material recebido. Os resultados não autorizam declarar 87 rotas como verificadas.

## 3. Demonstração quantitativa — rota piloto RLD_ID 1863587

Os arquivos `matriz_distancias.csv`, `matriz_tempos.csv`, `sequencia_historica.csv` e `sequencia_otimizada.csv` fornecidos no projeto permitem recomputar o seguinte cenário:

| Medida | Ordem histórica reconstruída | Sequência otimizada | Diferença potencial |
|---|---:|---:|---:|
| Distância viária | 186.82 km | 175.15 km | 11.68 km (**6.25%**) |
| Tempo de viagem | 217.38 min | 193.80 min | 23.58 min (**10.85%**) |

Hipóteses: circuito fechado no Polo Regional; **21 locais físicos distintos**, em **26 registros com coordenadas**, de **27 fiscalizações históricas**. O tratamento consolida destinos coincidentes. Não há medição de deslocamento real de 2018. A ausência de um destino impede extrapolar o ganho à rota completa, às 800 rotas ou ao IPEM-SP inteiro. Não é uma estimativa de economia financeira comprovada.

## 4. Modelo matemático implementado e extensão proposta

Para uma equipe, o problema de roteirização usa grafo dirigido com nós {0,...,n}, em que 0 representa o polo, e custos viários `c[i,j]` oriundos da matriz OSRM. Seja `x[i,j]` binária, indicando deslocamento de i a j. O objetivo é **minimizar Σ_i Σ_j c[i,j] x[i,j]**, sujeito a uma entrada e uma saída por destino, partida/retorno ao polo na configuração de circuito fechado e eliminação de subciclos. O OR-Tools aplica uma heurística de busca e não constitui, por si só, prova de ótimo global.

A extensão para `k` equipes requer `x[i,j,k]`, capacidades e/ou jornadas `T_k`, tempo de serviço `s_i` e restrições de atribuição. Como não se dispõe de vínculo completo entre fiscal e motorista, turnos, tempos de atendimento ou habilitações, a solução operacional multi-equipes **não foi validada**; fica proposta como evolução.

## 5. Respostas às seis questões do cliente

**1. Como as equipes foram distribuídas historicamente?** Os 800 agrupamentos podem ser estratificados por data, fiscal e regional; o ranking e o painel de carga mostram distribuição por fiscal. O vínculo fiscal+motorista e a composição exata das equipes não são comprovados pela base histórica incluída.

**2. Qual seria a melhor distribuição das fiscalizações entre as equipes?** Não é possível afirmar uma distribuição operacional ótima sem informações de equipes, disponibilidade de motoristas e restrições de jornada. Foi implementada a otimização de sequência para uma equipe; o VRP multi-equipes é evolução futura.

**3. Qual a redução potencial de quilômetros e tempo de deslocamento?** No cenário simulado piloto, **11.68 km (6.25%)** e **23.58 min (10.85%)**, exclusivamente no conjunto de locais cobertos.

**4. Como balancear a carga de trabalho?** O painel exibe fiscalizações, dias ativos e volume por fiscal. Para planejar balanceamento real, são necessários tempos de atendimento, jornada e composição fiscal+motorista; quantidade de paradas isolada não mede esforço.

**5. Quais municípios e tipos de fiscalização concentram maior demanda?** A distribuição por **regional** está disponível em `demanda_por_regional.csv`, mas a regional não deve ser rotulada automaticamente como município do estabelecimento. Não foi identificado campo confiável de **tipo de fiscalização** na base consolidada disponível. Essas duas dimensões demandam enriquecimento/validação para resposta definitiva.

**6. Como comparar a operação real com a otimizada?** A tabela do item 3 compara **sequência histórica reconstruída** e otimizada para os mesmos pontos, sob igual hipótese de origem e retorno. A comparação não constitui auditoria do deslocamento efetivo.

## 6. Indicadores e limitações

Indicadores disponíveis: fiscalizações consolidadas, rotas, dias ativos, fiscalizações por fiscal, variabilidade de volume, cobertura de triagem geográfica, distância e tempo potencial no piloto. O aplicativo prevê enriquecimento com `dados_ipem/indicadores_aparelhos.csv`, mas **o CSV não estava presente no ZIP recebido**; por isso contagens de aparelhos e taxa de aprovação não podem ser demonstradas a partir desta entrega isolada. O cadastro manual usa CSV local, que não é persistente em implantação Streamlit Cloud.

## 7. Verificação, exportações e próximas evoluções

O aplicativo fornece filtros e download CSV em seções existentes. O pacote anexa `resultados_piloto.csv`, `fila_conferencia_prioritaria.csv`, `cobertura_rotas_ipem_4862.csv` e `demanda_por_regional.csv`. Os números do piloto foram recalculados sobre matrizes e sequências recebidas, sem chamadas externas. A implantação pública na organização GitHub/Streamlit requer confirmação separada de permissões e persistência.

**Conclusão:** o MVP oferece base histórica, painel, cadastro e roteirização simulada reproduzível; não comprova otimização integral das operações do IPEM-SP. Os resultados são fundamentados e as limitações são explicitadas.

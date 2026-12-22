# forecast-outbound

Capacity & Delivery Forecast (previsão de capacidade e de entregas) do 4TAXCLOUD Outbound: calcula a capacidade real de trabalho
do time e prevê quando cada demanda poderá ser entregue. https://lemgsp1918.github.io/forecast-outbound/

```
Azure DevOps → rotina do Claude → dados.json (este repositório) → página
```

| Arquivo | Função |
|---|---|
| `index.html` | A página. Lê `dados.json` ao abrir e em "Atualizar base", e calcula o forecast. |
| `dados.json` | Demandas, calendário, ausências e feriados. Gerado; não edite à mão. |
| `tools/gerar_dados.py` | Converte as leituras do Azure DevOps em `dados.json`. Só usa a biblioteca padrão do Python 3.9+. |
| `tools/forecast.json` | Decisões do time: capacidade por especialidade, feriados, especialidade de cada pessoa e categorias internas. |

## Regras

- Demandas: todas as Demands da área Arquitetura. "Macro ABAP" vem do campo "Estimativa Macro".
- Sprints: nomes e datas do time Melhorias Backend. Cadastre as próximas no Azure DevOps para estender o calendário.
- Capacidade: valores de `tools/forecast.json`, da sprint inteira e antes das ausências. Sprint sem valor próprio usa o padrão.
- Ausências: "Days off" da capacidade dos times. São publicadas por especialidade, sem nomes. Pessoa fora da lista `pessoas`
  não gera desconto e aparece no relatório em `folgas_sem_especialidade`.
- Feriado não desconta de novo quem tem folga lançada no mesmo dia.
- O repositório é público: clientes viram `[cliente]` e e-mails são removidos. Outros termos a esconder vão em `ocultar`,
  no `entrada.json` (formato no início de `tools/gerar_dados.py`).
- Para testar no computador: `python -m http.server` e abra `http://localhost:8000`.

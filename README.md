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
| `tools/forecast.json` | Times lidos, Activities aceitas, valores de reserva, feriados e categorias internas. |

## Regras

- Demandas: todas as Demands da área Arquitetura. "Macro ABAP" vem do campo "Estimativa Macro".
- Fila: menor Ordem de Planejamento primeiro (sem ordem, por último); em empate, data em que pode começar e ID.
- "Aguardando Testes" consome só QA. "Done" conta como concluída.
- Histórico: `dados.json` guarda a última leitura de cada um dos 15 dias anteriores com leitura, sem títulos nem clientes. A página recalcula
  as datas dessas leituras com as regras atuais; assim, mudar uma regra não aparece como atraso.
- Sprints: nomes e datas do time Melhorias Backend. Cadastre as próximas no Azure DevOps para estender o calendário.
- Capacidade: horas por dia da Capacity dos times de `times_capacity`, somadas pela Activity de cada pessoa (nomes aceitos em
  `atividades`) e multiplicadas pelos dias da sprint. De cada time, vale a sprint com mais
  dias úteis em comum com a do calendário; o número não importa.
- Reserva: a especialidade sem ninguém classificado em uma sprint usa `capacidade_reserva`. `Observações` diz a origem de cada uma.
- Férias: "Days off" da Capacity. Descontam as horas por dia da própria pessoa, em todos os times dela, e são publicadas só como
  horas, sem nomes. Na reserva, vale `desconto_reserva` para quem está em `pessoas_reserva`.
- Feriado não desconta de novo quem tem folga lançada no mesmo dia.
- O repositório é público: clientes viram `[cliente]` e e-mails são removidos. Outros termos a esconder vão em `ocultar`,
  no `entrada.json` (formato no início de `tools/gerar_dados.py`).
- Para testar no computador: `python -m http.server` e abra `http://localhost:8000`.

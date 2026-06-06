# parlay-ev-tracker

Rastreador de EV (valor esperado) de combinadas esportivas — uma ferramenta de
**paper trading** que prova, com os seus próprios dados, que combinadas de alto
multiplicador têm **EV negativo por construção**.

Não aposta dinheiro. Você registra os combos que vê (num CSV), marca os
resultados, e a ferramenta calcula o retorno **realizado** vs. o EV **teórico**
(a margem composta da casa, que não depende de sorte).

## Setup

Requer [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

## Uso

```bash
uv run parlay-ev-tracker examples/sample.csv
uv run parlay-ev-tracker minha-semana.csv --bankroll 100 --margin 0.05
```

### Formato do CSV (long: uma linha por perna)

```csv
bet_id,placed_at,stake,event,market,selection,odds,market_odds,outcome
1,2026-06-01,10,Fla x Pal,corners,over 9.5,1.80,1.80|2.00,win
1,2026-06-01,10,Fla x Pal,goals,over 2.5,1.90,1.90|1.95,lose
2,2026-06-02,10,Cor x SPo,result,home,2.50,2.50|3.20|2.90,lose
```

- Pernas com o mesmo `bet_id` formam uma combinada.
- `outcome`: `win` | `lose` | `void` | `pending`.
- `pending` = combo lançado, ainda não resolvido (fica fora do relatório até resolver).
- `odds` decimais (> 1.0); `stake` consistente entre as pernas de um mesmo `bet_id`.
- `market_odds` (**opcional**): as odds de **todas as vias** daquele mercado,
  incluindo a sua, separadas por `|` (ex.: `2.50|3.20|2.90` num 1X2). Quando
  presente em **todas** as pernas de uma combinada, o relatório calcula o EV
  teórico **exato** (overround real da casa) além do estimado por margem
  assumida. Coluna ausente ou célula vazia → cai no fallback de margem assumida.

## Desenvolvimento

```bash
uv run pytest            # 158 testes
ruff check src tests
```

> ⚠ **Packaging:** se `uv run parlay-ev-tracker` falhar com `ModuleNotFoundError`
> (acontece quando o **código-fonte muda** entre execuções — rough edge do editable
> install do uv), rode `uv sync --reinstall`. Em uso normal (só editando o CSV) ele
> é estável. Alternativa à prova de bala, que ignora o editable:
>
> ```bash
> PYTHONPATH=src uv run python -m parlay_ev_tracker minha-semana.csv
> ```
>
> O `pytest` nunca é afetado (usa `pythonpath = ["src"]`).

## Arquitetura (Clean Architecture)

```
domain/      modelos imutáveis (Leg, Bet, Outcome, BetResult, SettledBet, ParsedBet)
core/        lógica pura: ev · settlement · report · use_cases
gateways/    adaptadores de entrada: csv_gateway
cli.py       interface de linha de comando
```

Dependências apontam para dentro: `cli → gateways/core → domain`. O domínio não
conhece ninguém de fora.

Backlog de melhorias em [NOTES.md](NOTES.md).

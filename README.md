# parlay-ev-tracker

> Rastreador de EV (valor esperado) de combinadas esportivas. Uma ferramenta de
> **paper trading** que prova, com os seus próprios dados, que combinadas de alto
> multiplicador têm **EV negativo por construção**.

**Não aposta dinheiro.** Você registra os combos que vê (num CSV), marca os
resultados, e a ferramenta confronta três números:

| número | o que é | depende de sorte? |
|--------|---------|-------------------|
| **realizado** | o que de fato aconteceu (ROI / retorno por R$1) | sim — precisa de amostra grande |
| **teórico** | a margem composta da casa, por margem assumida `1/(1+m)^N` | **não** |
| **exato** | a margem **real** medida das odds do mercado, `1/∏(1+mᵢ)` | **não** |

O ponto: o teórico e o exato **não dependem de sorte** — são a prova matemática
de que a casa ganha por construção. O realizado só conta a história que a sua
amostra (geralmente pequena) deixa contar.

## A matemática (por que combinar piora o EV)

Uma odd decimal `o` embute a margem da casa: `1/o` **superestima** a
probabilidade justa. De-vigando proporcionalmente, `p_justa = (1/o)/(1+m)`, onde
`m` é o *overround* do mercado (`Σ 1/oᵢ − 1`). O EV bruto por R$1 de uma
combinada que paga `O = ∏ oᵢ` se todas as pernas vencerem é:

```text
EV_bruto = P(todas vencem) · O
         = ∏ p_justaᵢ · ∏ oᵢ
         = [∏ (1/oᵢ) / ∏ (1+mᵢ)] · ∏ oᵢ
         = 1 / ∏ (1 + mᵢ)        ← as odds se cancelam!
```

Sobra **só a margem composta**. Cada perna adicional multiplica mais um
`(1+mᵢ)` no denominador → o retorno esperado **cai** a cada perna. Combinar é
ruim por aritmética, não por azar.

## Saída de exemplo

```text
$ uv run parlay-ev-tracker examples/sample.csv --bankroll 100 --strategy percent --stake 0.10

=== Relatorio de EV -- parlay-ev-tracker ===
Combinadas liquidadas: 3   (pendentes: 1)
Resultados: 1 ganhas - 2 perdidas - 0 anuladas

Apostado:       R$    30.00
Retornou:       R$    14.00
Lucro liquido:  R$   -16.00   (ROI -53.3%)

Retorno por R$1 apostado:
  realizado:  R$ 0.47
  teorico*:   R$ 0.89   (margem assumida 5%/perna)
  exato**:    R$ 0.89   (overround real, 3/3 combinadas)

Prob. implicita media (casa): 26.5% por aposta / 26.5% por R$
Taxa de acerto real: 33.3%   (em 3 decididas; VOID fora)

* EV teorico nao depende de sorte -- e a prova matematica do EV.
** exato: margem REAL do mercado (market_odds), nao assumida.
! Amostra pequena (decididas=3): numeros realizados sao descritivos, nao inferenciais.

Banca R$ 100.00 -> R$ 84.00   curva: [100.0, 90.0, 80.0, 84.0]
Simulacao (percent, stake=0.1): R$ 100.00 -> R$ 84.24
```

## Setup

Requer [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

## Uso

A CLI tem dois subcomandos: `report` (analisa um CSV/DB) e `odds` (consulta odds
reais). Por compatibilidade, `report` é o padrão — passar um CSV direto funciona.

### `report` — relatório de EV

```bash
# forma curta (report é o padrão)
uv run parlay-ev-tracker examples/sample.csv

# completo: banca, simulação de staking, margem assumida customizada
uv run parlay-ev-tracker report minha-semana.csv \
  --bankroll 100 --strategy kelly --stake 0.5 --margin 0.05

# persistir as combinadas num SQLite e, depois, relatar a partir dele
uv run parlay-ev-tracker report minha-semana.csv --save-db bets.db
uv run parlay-ev-tracker report --from-db bets.db
```

| flag | efeito |
|------|--------|
| `--bankroll N` | imprime a curva de banca usando os stakes reais (as-recorded) |
| `--strategy {flat,percent,kelly}` `--stake X` | simula uma política de staking (exige `--bankroll`) |
| `--save-db PATH` | persiste as combinadas lidas num SQLite (append) |
| `--from-db PATH` | carrega as combinadas de um SQLite em vez do CSV |
| `--margin M` | margem assumida por perna no EV teórico (default `0.05`) |

**Staking:** `flat` aposta um valor fixo; `percent` aposta uma fração da banca
corrente; `kelly` dimensiona por Kelly fracionado. Como combinadas são −EV por
construção, **o Kelly aposta sempre 0** (banca parada) — a tese virada teorema.

### `odds` — odds reais (API sancionada)

Consulta a [the-odds-api](https://the-odds-api.com/) (API pública, **não**
scraping) e mostra o overround real de cada mercado. Exige a variável de
ambiente `ODDS_API_KEY`.

```bash
export ODDS_API_KEY=sua_chave
uv run parlay-ev-tracker odds soccer_brazil_campeonato --regions eu --markets h2h
```

```text
=== Odds reais (the-odds-api) ===

Flamengo x Palmeiras   (2026-06-10T18:00:00Z)
  [h2h] Flamengo @ 1.91   Palmeiras @ 1.95   (overround +4.7%)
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
- `pending` = combo lançado, ainda não resolvido (fica fora do relatório).
- `odds` decimais (> 1.0); `stake` consistente entre as pernas de um `bet_id`.
- `market_odds` (**opcional**): as odds de **todas as vias** do mercado,
  incluindo a sua, separadas por `|` (ex.: `2.50|3.20|2.90` num 1X2). Presente em
  **todas** as pernas → habilita o EV teórico **exato** (overround real). Ausente
  → cai no fallback de margem assumida. O domínio exige que a sua odd esteja
  entre as vias e que o overround seja ≥ 0 (rejeita mercado impossível).

## As métricas, linha a linha

- **realizado** — `total_retornado / total_apostado`. Ruidoso: precisa de muita
  amostra pra significar algo.
- **teórico** — média de `1/(1+m)^N` com margem `m` assumida por perna. A-priori.
- **exato** — média de `1/∏(1+mᵢ)` com o overround **real** de cada perna (só
  para combinadas com `market_odds` em todas as pernas).
- **prob. implícita média** — o que a casa "previu", em duas bases: *por aposta*
  (casa com a taxa de acerto) e *por R$* (ponderada por stake, casa com o ROI).
- **taxa de acerto** — `ganhas / decididas`. VOID fica de fora (devolve stake,
  não informa acerto), igual à prob. implícita — comparação maçã-com-maçã.
- **amostra pequena** — aviso quando há menos de 30 combinadas *decididas*: os
  números realizados viram descritivos, não inferenciais.

## Arquitetura (Clean Architecture)

```text
domain/      modelos imutáveis (Leg, Bet, Outcome, BetResult, SettledBet, ParsedBet)
core/        lógica pura: ev · settlement · report · staking · use_cases
gateways/    adaptadores: csv_gateway · sqlite_gateway · odds_api_gateway
cli.py       interface de linha de comando (subcomandos report/odds)
```

Dependências apontam para dentro: `cli → gateways/core → domain`. O domínio não
conhece ninguém de fora; os gateways traduzem o mundo externo (CSV, SQLite, HTTP)
em modelos do domínio e convertem erros de I/O em `ValueError` na fronteira.

## Desenvolvimento

```bash
uv run pytest            # 237 testes
ruff check src tests
```

Cada feature foi construída por TDD e endurecida por **auditoria adversarial**
(múltiplos revisores independentes + síntese cética) antes de entrar.

> ⚠ **Packaging:** se `uv run parlay-ev-tracker` falhar com `ModuleNotFoundError`
> (acontece quando o **código-fonte muda** entre execuções — rough edge do
> editable install do uv), rode `uv sync --reinstall`. Em uso normal (só editando
> o CSV) ele é estável. Alternativa à prova de bala, que ignora o editable:
>
> ```bash
> PYTHONPATH=src uv run python -m parlay_ev_tracker minha-semana.csv
> ```
>
> O `pytest` nunca é afetado (usa `pythonpath = ["src"]`).

## Escopo e limites

- **Não é conselho de aposta** nem um bot que aposta dinheiro — é paper trading
  educativo. O propósito é *desencorajar*, mostrando o EV negativo a-priori.
- **Sem scraping de site de apostas** (frágil + viola ToS). A entrada é CSV
  manual; odds reais vêm de uma API sancionada com chave (`odds`).
- Decisões de design e o histórico do backlog (todas resolvidas) em
  [NOTES.md](NOTES.md).
```

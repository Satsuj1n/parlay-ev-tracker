# Design log — parlay-ev-tracker

Decisões de produto/honestidade (não bugs). Levantadas na auditoria adversarial
de 2026-06-05 e **resolvidas** em 2026-06-06 — todas implementadas via TDD e
endurecidas por uma segunda auditoria adversarial.

## 1. EV teórico via overround (a-priori) — ✅ RESOLVIDO

EV teórico **exato** implementado: coluna opcional `market_odds` (todas as vias
do mercado, `|`-separadas) → `overround()` real por perna →
`exact_theoretical_return_per_unit = 1/∏(1+mᵢ)` no relatório
(`avg_exact_theoretical_return_per_unit`, `n_with_market_odds`). Cai no fallback
de margem assumida `1/(1+m)^N` quando o CSV não traz `market_odds`. Guards de
domínio no `Leg`: a nossa odd precisa ser uma das vias, e o overround do mercado
≥ 0 (rejeita book impossível / erro de entrada). Ver `core/ev.py`,
`core/report.py`, `domain/models.py`.

## 2. Semântica do VOID nas métricas — ✅ RESOLVIDO

VOID saiu de `hit_rate` e `avg_implied_win_prob`: ambos agora são sobre
combinadas **decididas** (WIN+LOSE). Campo `n_decided` exposto; bases alinhadas
para a comparação casa-vs-realidade. `core/report.py`.

## 3. Sinal de tamanho de amostra — ✅ RESOLVIDO

Campo `is_sample_significant` (= `n_decided >= MIN_DECIDED_FOR_SIGNIFICANCE`, 30).
A CLI avisa quando a amostra de **decididas** é pequena (ROI/retorno realizado
são descritivos, não inferenciais). `core/report.py`, `cli.py`.

## 4. Ponderação por stake do avg_implied_win_prob — ✅ RESOLVIDO

Adicionado `avg_implied_win_prob_weighted` (ponderado por stake, casa com o ROI
por R$) **ao lado** do equal-weight (por aposta, casa com `hit_rate`) — duas
bases honestas, nenhuma perdida. A CLI mostra as duas. `core/report.py`, `cli.py`.

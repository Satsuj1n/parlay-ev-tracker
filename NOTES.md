# Design backlog — parlay-ev-tracker

Decisões adiadas (auditoria adversarial 2026-06-05). A aritmética do report
está **correta**; estas são escolhas de produto/honestidade, não bugs.

## 1. EV teórico via overround (a-priori) — ALTO valor

`overround()` já existe em `core/ev.py` mas o report não usa. Adicionar uma
métrica `theoretical_ev_per_unit` / `avg_house_margin` que prova EV negativo a
partir da **matemática**, independente do resultado realizado (que precisa de
amostra enorme pra significar algo).

- **Versão exata:** precisa capturar as odds do OUTRO lado de cada mercado
  (hoje `Leg` só guarda a nossa odd) → extensão de modelo.
- **Versão simples:** parametrizar por margem assumida por perna (ex.: 5%) e
  mostrar o overround composto `(1+m)^N` → EV por R$1. Prova "margens compõem".

## 2. Semântica do VOID nas métricas

`hit_rate = n_won / n_bets` inclui VOID no denominador (dilui). E
`avg_implied_win_prob` inclui a bet VOID no numerador. Decidir: excluir VOIDs
(apostas decididas = WIN+LOSE) e/ou expor `n_decided`. Aritmética correta; é
honestidade da comparação casa-vs-realidade. Se mudar, atualizar
`test_void_does_not_count_as_win_but_dilutes_hit_rate` e
`test_win_lose_void_counters_are_independent`.

## 3. Sinal de tamanho de amostra

`n_bets=1` vencedor → ROI +500% (ruído que contradiz a tese). Flag
`is_sample_significant` / `n_decided`, ou avisar na CLI que ROI/rrpu com n
pequeno são descritivos, não inferenciais.

## 4. Ponderação por stake do avg_implied_win_prob

`implied` e `hit_rate` são equal-weight (por aposta); `roi`/`rrpu` são
stake-weighted (por R$). Com stakes desiguais as bases divergem. Considerar
versão ponderada ou documentar a diferença.

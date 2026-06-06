"""CLI: subcomandos `report` (EV de um CSV/DB de combinadas) e `odds` (consulta
odds reais de uma API sancionada).

format_report e format_odds sao PUROS (dados -> str), testaveis sem I/O. As
funcoes `_cmd_*` e `run` sao os adaptadores que fazem I/O (arquivo, rede, stdout)
e retornam exit codes. Compatibilidade: `parlay-ev-tracker <csv>` (sem subcomando)
ainda funciona -- o dispatch injeta `report` na frente.
"""

from __future__ import annotations

import argparse
import os
import sys

from parlay_ev_tracker.core.report import (
    DEFAULT_LEG_MARGIN,
    EvReport,
    bankroll_curve,
    build_ev_report,
)
from parlay_ev_tracker.core.staking import (
    FlatStake,
    KellyStake,
    PercentStake,
    StakingStrategy,
    simulate,
)
from parlay_ev_tracker.core.use_cases import settle_parsed_bets
from parlay_ev_tracker.gateways.csv_gateway import load_parsed_bets_from_csv
from parlay_ev_tracker.gateways.odds_api_gateway import (
    EventOdds,
    fetch_odds,
    market_overround,
)
from parlay_ev_tracker.gateways.sqlite_gateway import (
    load_parsed_bets_from_db,
    save_parsed_bets_to_db,
)

_SUBCOMMANDS = ("report", "odds")


def format_report(report: EvReport, n_pending: int = 0) -> str:
    """Formata um EvReport como texto legivel (funcao pura)."""
    lines = [
        "=== Relatorio de EV -- parlay-ev-tracker ===",
        f"Combinadas liquidadas: {report.n_bets}   (pendentes: {n_pending})",
        f"Resultados: {report.n_won} ganhas - {report.n_lost} perdidas - {report.n_void} anuladas",
        "",
        f"Apostado:       R$ {report.total_staked:8.2f}",
        f"Retornou:       R$ {report.total_returned:8.2f}",
        f"Lucro liquido:  R$ {report.net_profit:+8.2f}   (ROI {report.roi * 100:+.1f}%)",
        "",
        "Retorno por R$1 apostado:",
        f"  realizado:  R$ {report.realized_return_per_unit:.2f}",
        f"  teorico*:   R$ {report.avg_theoretical_return_per_unit:.2f}   "
        f"(margem assumida {report.assumed_leg_margin * 100:.0f}%/perna)",
    ]
    # Linha exata so quando ha market_odds (overround real) em alguma combinada.
    has_exact = report.avg_exact_theoretical_return_per_unit is not None
    if has_exact:
        lines.append(
            f"  exato**:    R$ {report.avg_exact_theoretical_return_per_unit:.2f}   "
            f"(overround real, {report.n_with_market_odds}/{report.n_bets} combinadas)"
        )
    lines += [
        "",
        f"Prob. implicita media (casa): {report.avg_implied_win_prob * 100:.1f}% por aposta / "
        f"{report.avg_implied_win_prob_weighted * 100:.1f}% por R$",
        f"Taxa de acerto real: {report.hit_rate * 100:.1f}%   "
        f"(em {report.n_decided} decididas; VOID fora)",
        "",
        "* EV teorico nao depende de sorte -- e a prova matematica do EV.",
    ]
    if has_exact:
        lines.append("** exato: margem REAL do mercado (market_odds), nao assumida.")
    if not report.is_sample_significant:
        lines.append(
            f"! Amostra pequena (decididas={report.n_decided}): numeros realizados "
            "sao descritivos, nao inferenciais."
        )
    return "\n".join(lines)


def format_odds(events: list[EventOdds]) -> str:
    """Formata odds reais de eventos, com o overround (margem) de cada mercado.

    Funcao pura -- nao toca rede. O valor aqui e expor a margem REAL da casa
    medida direto das vias precificadas (a mesma honestidade do EV exato).
    """
    if not events:
        return "Nenhum evento retornado."
    lines = ["=== Odds reais (the-odds-api) ==="]
    for ev in events:
        lines.append(f"\n{ev.home} x {ev.away}   ({ev.commence_time})")
        if not ev.markets:
            lines.append("  (sem bookmaker/precos)")
            continue
        for market in ev.markets:
            vias = "   ".join(f"{o.name} @ {o.price:.2f}" for o in market.outcomes)
            try:
                margin = f"overround {market_overround(market) * 100:+.1f}%"
            except ValueError:
                margin = "overround n/d"
            lines.append(f"  [{market.key}] {vias}   ({margin})")
    return "\n".join(lines)


def _build_strategy(name: str, stake: float | None) -> StakingStrategy:
    """Constroi a estrategia de staking a partir do nome + parametro da CLI.

    `stake` e o amount (flat) ou a fracao (percent/kelly). As proprias dataclasses
    validam o dominio do parametro (amount > 0, fraction em (0, 1]).
    """
    if stake is None:
        raise ValueError(f"--strategy {name} exige --stake")
    if name == "flat":
        return FlatStake(stake)
    if name == "percent":
        return PercentStake(stake)
    return KellyStake(stake)  # name == "kelly" (garantido pelos choices do argparse)


def _cmd_report(args: argparse.Namespace) -> int:
    """Subcomando `report`: le CSV/DB, liquida, imprime EV (e simula staking)."""
    source = args.from_db or args.source
    if args.from_db and args.source:
        print(
            f"Aviso: --from-db tem precedencia; ignorando o CSV {args.source!r}.",
            file=sys.stderr,
        )
    try:
        if args.from_db:
            parsed = load_parsed_bets_from_db(args.from_db)
        elif args.source:
            parsed = load_parsed_bets_from_csv(args.source)
        else:
            print("Erro: informe um CSV (source) ou --from-db.", file=sys.stderr)
            return 2
    except (OSError, ValueError) as exc:
        print(f"Erro ao ler {source!r}: {exc}", file=sys.stderr)
        return 2

    if args.save_db:
        try:
            save_parsed_bets_to_db(args.save_db, parsed)
        except (OSError, ValueError) as exc:
            print(f"Erro ao salvar em {args.save_db!r}: {exc}", file=sys.stderr)
            return 2

    settled, pending = settle_parsed_bets(parsed)
    if not settled:
        print(
            f"Nenhuma combinada liquidada ainda "
            f"(pendentes: {len(pending)}, total lido: {len(parsed)})."
        )
        return 0

    try:
        report = build_ev_report(settled, assumed_leg_margin=args.margin)
    except ValueError as exc:
        print(f"Erro no relatorio: {exc}", file=sys.stderr)
        return 2
    print(format_report(report, n_pending=len(pending)))

    if args.strategy and args.bankroll is None:
        print("Erro: --strategy exige --bankroll.", file=sys.stderr)
        return 2

    if args.bankroll is not None:
        try:
            curve = bankroll_curve(settled, args.bankroll)
        except ValueError as exc:
            print(f"Erro na banca: {exc}", file=sys.stderr)
            return 2
        print(
            f"\nBanca R$ {args.bankroll:.2f} -> R$ {curve[-1]:.2f}   "
            f"curva: {[round(x, 2) for x in curve]}"
        )

        if args.strategy:
            try:
                strategy = _build_strategy(args.strategy, args.stake)
                sim = simulate(settled, args.bankroll, strategy)
            except ValueError as exc:
                print(f"Erro na simulacao: {exc}", file=sys.stderr)
                return 2
            print(
                f"Simulacao ({args.strategy}, stake={args.stake}): "
                f"R$ {args.bankroll:.2f} -> R$ {sim[-1]:.2f}"
            )
    return 0


def _cmd_odds(args: argparse.Namespace) -> int:
    """Subcomando `odds`: consulta odds reais e imprime o overround de cada mercado."""
    api_key = os.environ.get("ODDS_API_KEY", "")
    try:
        events = fetch_odds(args.sport, api_key=api_key, regions=args.regions, markets=args.markets)
    except ValueError as exc:
        print(f"Erro ao consultar odds: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:  # falha de rede / HTTP
        print(f"Erro de rede ao consultar the-odds-api: {exc}", file=sys.stderr)
        return 2
    print(format_odds(events))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="parlay-ev-tracker",
        description="Rastreador de EV de combinadas. `report` analisa um CSV/DB; "
        "`odds` consulta odds reais de uma API sancionada.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_report = sub.add_parser("report", help="relatorio de EV de um CSV/DB de combinadas")
    p_report.add_argument("source", nargs="?", help="caminho do CSV (uma linha por perna)")
    p_report.add_argument("--from-db", help="carrega combinadas de um SQLite (em vez do CSV)")
    p_report.add_argument("--save-db", help="tambem persiste as combinadas lidas neste SQLite")
    p_report.add_argument(
        "--margin",
        type=float,
        default=DEFAULT_LEG_MARGIN,
        help=f"margem assumida por perna no EV teorico (default {DEFAULT_LEG_MARGIN})",
    )
    p_report.add_argument(
        "--bankroll",
        type=float,
        default=None,
        help="se informado, imprime a curva de banca a partir desse valor",
    )
    p_report.add_argument(
        "--strategy",
        choices=["flat", "percent", "kelly"],
        default=None,
        help="simula uma politica de staking (exige --bankroll e --stake)",
    )
    p_report.add_argument(
        "--stake",
        type=float,
        default=None,
        help="parametro da estrategia: valor fixo (flat) ou fracao (percent/kelly)",
    )
    p_report.set_defaults(func=_cmd_report)

    p_odds = sub.add_parser("odds", help="consulta odds reais (the-odds-api; exige ODDS_API_KEY)")
    p_odds.add_argument("sport", help="chave do esporte (ex: soccer_brazil_campeonato)")
    p_odds.add_argument("--regions", default="eu", help="regioes de books (default eu)")
    p_odds.add_argument("--markets", default="h2h", help="mercados (default h2h)")
    p_odds.set_defaults(func=_cmd_odds)

    return parser


def run(argv: list[str] | None = None) -> int:
    """Ponto de entrada da CLI. Retorna o exit code.

    Compatibilidade: se o 1o argumento nao for um subcomando conhecido (nem -h),
    assume `report` (uso historico `parlay-ev-tracker <csv>`).
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in _SUBCOMMANDS and argv[0] not in ("-h", "--help"):
        argv = ["report", *argv]

    parser = _build_parser()
    args = parser.parse_args(argv)
    return args.func(args)

"""CLI: le um CSV de combinadas, liquida as resolvidas e imprime o relatorio.

format_report e PURO (EvReport -> str), testavel sem I/O. run() e o adaptador
que faz o I/O (le arquivo, escreve stdout, retorna exit code).
"""

from __future__ import annotations

import argparse
import sys

from parlay_ev_tracker.core.report import (
    DEFAULT_LEG_MARGIN,
    EvReport,
    bankroll_curve,
    build_ev_report,
)
from parlay_ev_tracker.core.use_cases import settle_parsed_bets
from parlay_ev_tracker.gateways.csv_gateway import load_parsed_bets_from_csv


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


def run(argv: list[str] | None = None) -> int:
    """Ponto de entrada da CLI. Retorna o exit code."""
    parser = argparse.ArgumentParser(
        prog="parlay-ev-tracker",
        description="Le um CSV de combinadas (formato long, uma linha por perna), "
        "liquida as resolvidas e imprime o relatorio de EV realizado vs teorico.",
    )
    parser.add_argument("csv_path", help="caminho do CSV (uma linha por perna)")
    parser.add_argument(
        "--margin",
        type=float,
        default=DEFAULT_LEG_MARGIN,
        help=f"margem assumida por perna no EV teorico (default {DEFAULT_LEG_MARGIN})",
    )
    parser.add_argument(
        "--bankroll",
        type=float,
        default=None,
        help="se informado, imprime tambem a curva de banca a partir desse valor",
    )
    args = parser.parse_args(argv)

    try:
        parsed = load_parsed_bets_from_csv(args.csv_path)
    except (OSError, ValueError) as exc:
        print(f"Erro ao ler {args.csv_path!r}: {exc}", file=sys.stderr)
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
    return 0

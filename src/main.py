"""CLI do radar.

Uso (a partir da raiz do projeto):
    python -m src.main --test-telegram
    python -m src.main --test-llm
    python -m src.main --mode radar --dry-run
    python -m src.main --mode sniper --dry-run
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from src.collectors import github_vel, hackernews, huggingface, rss_ui
from src.engine import dedup, scoring
from src.models import Item
from src.storage.db import Storage


def _print_item(item: Item) -> None:
    print(f"  [{item.score:5.1f}] ({item.source}) {item.title}")
    print(f"          {item.url}")
    if item.source == "x":
        print(f"          {item.text[:140]!r}  {item.metrics}  {item.extra.get('score_breakdown')}")


def _print_curation(cur) -> None:
    print(f"    jogada: {cur.jogada} | categoria: {cur.category} | mídia: {cur.midia_sugerida}")
    print(f"    resumo: {cur.summary_pt}")
    print(f"    por que importa: {cur.why_it_matters}")
    for i, a in enumerate(cur.angles, 1):
        print(f"    {i}. ({a.style}) {a.text}")


def cmd_test_telegram() -> int:
    from src.delivery import telegram

    telegram.send_test()
    print("Mensagem de teste enviada ao Telegram.")
    return 0


def cmd_test_llm() -> int:
    from src.engine.curator import LLMClient, test_llm

    client = LLMClient()
    print(f"provider={client.provider} model={client.model} base_url={client.base_url}")
    result = test_llm()
    print(f"OK: {result!r}")
    return 0


def _curate_and_deliver(items: list[Item], args, storage: Storage, kind: str) -> None:
    from src.engine.curator import LLMClient, curate_batch

    client = LLMClient()
    pool = scoring.diversify(items, max_total=15)
    mix = {}
    for it in pool:
        mix[it.source] = mix.get(it.source, 0) + 1
    print(f"\nPool diversificado: {len(pool)} candidatos {mix}")
    print(f"1 chamada ao LLM ({' -> '.join(t.label for t in client.targets)}), escolhendo top {args.limit}...\n")
    try:
        picks = curate_batch(pool, client, top_n=args.limit)
    except Exception:
        print("curadoria falhou (detalhes acima)")
        return
    if not picks:
        print("O curador nao escolheu nenhum candidato valido.")
    from src.collectors import media

    for item, cur in picks:
        _print_item(item)
        _print_curation(cur)
        media_url = media.find_media(item)  # so para os escolhidos pelo curador
        print(f"    media_url: {media_url or '(nenhuma)'}")
        print()
        if not args.dry_run:
            from src.delivery import telegram

            message = telegram.send_alert(item, cur, kind, media_url)
            item_id = storage.save_item(item)
            storage.log_alert(item_id, kind, message)


def cmd_radar(args) -> int:
    print("Coletando fontes gratuitas...")
    items: list[Item] = []
    for name, collector in [("github", github_vel), ("huggingface", huggingface),
                            ("hackernews", hackernews), ("rss", rss_ui)]:
        try:
            got = collector.collect()
        except Exception as e:  # noqa: BLE001
            print(f"[{name}] falhou: {type(e).__name__}: {e}")
            continue
        print(f"[{name}] {len(got)} itens")
        items += got

    storage = Storage()
    try:
        fresh = dedup.unique_urls(items) if args.ignore_seen else dedup.filter_new(items, storage)
        print(f"{len(fresh)} {'(ignorando vistos)' if args.ignore_seen else 'novos'} de {len(items)} coletados")
        ranked = scoring.score_all(fresh)
        print("\nTop por score:")
        for it in ranked[:15]:
            _print_item(it)
        if ranked:
            _curate_and_deliver(ranked, args, storage, "radar")
            if not args.dry_run:  # dry-run nao marca como visto
                for it in ranked:
                    storage.save_item(it)
    finally:
        storage.close()
    return 0


def cmd_sniper(args) -> int:
    from src.collectors import x_sniper

    try:
        tiers = [int(t) for t in args.tiers.split(",") if t.strip()]
    except ValueError:
        print(f"--tiers invalido: {args.tiers!r} (use ex: 1 ou 1,2,3)")
        return 2
    if not tiers or any(t not in (1, 2, 3, 4) for t in tiers):
        print("--tiers aceita apenas 1, 2, 3 e 4")
        return 2

    storage = Storage()
    try:
        items = asyncio.run(x_sniper.collect(
            tiers=tiers, lookback_minutes=args.lookback, storage=storage))
        fresh = dedup.unique_urls(items) if args.ignore_seen else dedup.filter_new(items, storage)
        ranked = scoring.score_all(fresh)
        print(f"\n{len(ranked)} tweets novos (janela {args.lookback} min). Top por score:")
        for it in ranked[:20]:
            _print_item(it)
        if ranked and args.curate:
            _curate_and_deliver(ranked, args, storage, "sniper")
        if not args.dry_run:
            for it in ranked:
                storage.save_item(it)
    except x_sniper.XAuthError as e:
        print(f"[x] abortado (sem retry): {e}")
        return 1
    finally:
        storage.close()
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="delagexe-radar")
    p.add_argument("--mode", choices=["sniper", "radar", "voice-extract"])
    p.add_argument("--dry-run", action="store_true", help="imprime no terminal, nao envia nem persiste")
    p.add_argument("--test-telegram", action="store_true")
    p.add_argument("--test-llm", action="store_true")
    p.add_argument("--limit", type=int, default=5, help="quantos itens enviar ao curador")
    p.add_argument("--lookback", type=int, default=360, help="sniper: janela em minutos")
    p.add_argument("--ignore-seen", action="store_true", help="reteste: nao filtra itens ja vistos no radar.db")
    p.add_argument("--tiers", default="1", help="sniper: tiers separados por virgula (ex: 1,2,3)")
    p.add_argument("--curate", action="store_true", help="sniper: tambem passa pelo LLM")
    args = p.parse_args()

    if args.test_telegram:
        return cmd_test_telegram()
    if args.test_llm:
        return cmd_test_llm()
    if args.mode == "radar":
        return cmd_radar(args)
    if args.mode == "sniper":
        return cmd_sniper(args)
    if args.mode == "voice-extract":
        print("voice-extract: planejado para a Fase 2.")
        return 0
    p.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

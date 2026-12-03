"""Gather one turn's orders from every commander, LLM and scripted alike.

LLM commanders are queried in parallel - on a local server the requests queue
up, but parallelism still lets prompt processing overlap generation, and it
makes the orchestration code identical when a faster backend appears.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from commanders.dossier import Dossier
from commanders.llm import LMStudioClient
from commanders.scripted import scripted_orders
from engine.orders import CommanderOrders
from engine.state import GameState


async def gather_orders(
    state: GameState,
    dossiers: dict[str, Dossier],
    client: LMStudioClient,
    llm_commanders: set[str],
    scripted: dict[str, tuple[str, str | None]],
    on_commander_done: Callable[[str], None] | None = None,
) -> dict[str, CommanderOrders]:
    llm_ids = sorted(llm_commanders)
    # Never fan out into a model that is still loading: a mid-load reply comes
    # back empty and costs every commander a repair round-trip. No-op after the
    # first turn, and silent if the backend is down.
    await client.warm_up()

    async def _one(cid: str) -> CommanderOrders:
        result = await client.request_orders(state, dossiers[cid])
        if on_commander_done is not None:
            on_commander_done(cid)
        return result

    llm_results = await asyncio.gather(*(_one(cid) for cid in llm_ids))
    all_orders = dict(zip(llm_ids, llm_results, strict=True))
    for cid, (stance, goal) in scripted.items():
        all_orders[cid] = scripted_orders(state, cid, stance=stance, goal=goal)
    return all_orders

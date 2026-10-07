from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection
from nflbets.signals.edge import TradeSuggestion

logger = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LiveTradingDisabled(RuntimeError):
    pass


def assert_live_allowed(settings: Settings) -> None:
    if not settings.live_trading_enabled:
        raise LiveTradingDisabled(
            "LIVE_TRADING_ENABLED is false. This tool defaults to paper-only."
        )
    if settings.live_kill_switch:
        raise LiveTradingDisabled(
            "LIVE_KILL_SWITCH is true. Flip it to false only when you intentionally unlock live orders."
        )
    if not settings.polymarket_private_key:
        raise LiveTradingDisabled("POLYMARKET_PRIVATE_KEY is not set.")


def place_limit_order(
    suggestion: TradeSuggestion,
    *,
    settings: Settings | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """
    Place (or simulate) a live limit buy at max entry.

    Requires optional dependency py-clob-client-v2 and explicit env unlocks.
    """
    settings = settings or get_settings()
    size = settings.max_position_usd / suggestion.entry_ask if suggestion.entry_ask else 0
    payload = {
        "token_id": suggestion.token_id,
        "side": "BUY",
        "price": suggestion.entry_ask,
        "size": round(size, 2),
        "condition_id": suggestion.condition_id,
        "outcome_side": suggestion.side,
    }

    if dry_run:
        record = {**payload, "status": "dry_run", "external_id": None}
        _persist_live_order(record, settings)
        return record

    assert_live_allowed(settings)

    try:
        from py_clob_client_v2 import ClobClient  # type: ignore
    except ImportError as exc:
        raise LiveTradingDisabled(
            "Install live extras: pip install 'nflbets[live]' (py-clob-client-v2)."
        ) from exc

    # Client construction follows Polymarket V2 patterns; kept behind kill switch.
    client = ClobClient(
        host=settings.polymarket_clob_url,
        key=settings.polymarket_private_key,
        chain=settings.polymarket_chain_id,
        signature_type=0,
        funder=settings.polymarket_funder or None,
    )
    try:
        args = {
            "token_id": suggestion.token_id,
            "price": suggestion.entry_ask,
            "size": size,
            "side": "BUY",
        }
        # Method names vary slightly across SDK versions; try common ones.
        if hasattr(client, "create_and_post_order"):
            resp = client.create_and_post_order(args)
        elif hasattr(client, "create_order"):
            order = client.create_order(args)
            resp = client.post_order(order) if hasattr(client, "post_order") else order
        else:
            raise LiveTradingDisabled("Unsupported py-clob-client-v2 API surface.")
    except LiveTradingDisabled:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Live order failed")
        record = {**payload, "status": "error", "external_id": None, "error": str(exc)}
        _persist_live_order(record, settings)
        raise

    record = {
        **payload,
        "status": "submitted",
        "external_id": str((resp or {}).get("orderID") or (resp or {}).get("id") or ""),
        "raw": resp,
    }
    _persist_live_order(record, settings)
    return record


def _persist_live_order(record: dict[str, Any], settings: Settings) -> None:
    with get_connection(settings) as conn:
        conn.execute(
            """
            INSERT INTO live_orders (
                condition_id, token_id, side, price, size, status, external_id, created_at, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.get("condition_id"),
                record.get("token_id"),
                record.get("outcome_side") or record.get("side"),
                record.get("price"),
                record.get("size"),
                record.get("status"),
                record.get("external_id"),
                utc_now(),
                json.dumps(record.get("raw") or record),
            ),
        )

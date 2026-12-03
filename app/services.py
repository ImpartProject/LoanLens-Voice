"""Composition root: builds every long-lived component once."""
from __future__ import annotations

from dataclasses import dataclass

from . import telemetry
from .agents.chat import ChatService
from .blobstore import make_blobs
from .config import Settings, get_settings
from .gemini_client import make_gateway
from .guardrails.events import GuardEvents
from .guardrails.policy import RateLimiter
from .logging_setup import setup_logging
from .store import Store
from .tokens import Pricing, TokenLedger


@dataclass
class Services:
    settings: Settings
    store: Store
    pricing: Pricing
    ledger: TokenLedger
    gw: object
    guard: GuardEvents
    limiter: RateLimiter
    ip_limiter: RateLimiter
    chat: ChatService
    blobs: object


def build(settings: Settings | None = None, db_path: str | None = None) -> Services:
    s = settings or get_settings()
    if db_path:
        s.db_path = db_path
    setup_logging(s.log_level, s.gcp_project)
    store = Store(s.db_path)
    telemetry.bind_store(store)
    pricing = Pricing(s.pricing_path)
    ledger = TokenLedger(s, store, pricing)
    gw = make_gateway(s, ledger)
    guard = GuardEvents(store)
    limiter = RateLimiter(s.rate_limit_per_min)
    ip_limiter = RateLimiter(20)
    chat = ChatService(s, gw, ledger, guard, limiter)
    return Services(s, store, pricing, ledger, gw, guard, limiter, ip_limiter, chat, make_blobs(s))

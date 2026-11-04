"""verdict-row-core — framework-agnostic x402 core for the Verdict Row fleet.

One client with a pluggable payment signer callback and one
injectable HTTP transport for: the Item-4 pack's 24 paid tools (every
fleet route <= $0.05, generated from the embedded function-calling
schema pack), the free hash-chained Recheck feed tool, and the legacy
Fleet Check / verdict-route surface. Framework adapters
(``verdict-row-langchain``, ``verdict-row-crewai``) wrap
:class:`VerdictRowTools`.
"""

from .client import ROUTES, SERVICES, Signer, VerdictRowClient, split_urls
from .feed import (
    FEED_GENESIS,
    FeedChainError,
    FeedCursor,
    canonical_record_json,
    chain_hash,
    parse_envelope,
    verify_envelope,
    verify_page,
)
from .pack import (
    FUNCTION_TOOLS_PACK,
    PACK_OPENAI_TOOLS,
    PACK_ROUTES,
    PACK_TOOLS,
    build_args_model,
    get_pack_route,
    get_pack_tool,
    pack_price_units,
)
from .tools import (
    FEED_TOOL_NAME,
    FEED_TOOL_SCHEMA,
    FEED_TOOL_SPEC,
    PACK_ROUTE_INDEX,
    PACK_TOOL_SPECS,
    TOOL_SPECS,
    VerdictRowTools,
)
from .x402 import PaymentRequired, UpstreamError, VerdictRowError

__version__ = "0.2.0"

__all__ = [
    "FEED_GENESIS",
    "FEED_TOOL_NAME",
    "FEED_TOOL_SCHEMA",
    "FEED_TOOL_SPEC",
    "FUNCTION_TOOLS_PACK",
    "PACK_OPENAI_TOOLS",
    "PACK_ROUTES",
    "PACK_ROUTE_INDEX",
    "PACK_TOOLS",
    "PACK_TOOL_SPECS",
    "ROUTES",
    "SERVICES",
    "TOOL_SPECS",
    "FeedChainError",
    "FeedCursor",
    "PaymentRequired",
    "Signer",
    "UpstreamError",
    "VerdictRowClient",
    "VerdictRowError",
    "VerdictRowTools",
    "__version__",
    "build_args_model",
    "canonical_record_json",
    "chain_hash",
    "get_pack_route",
    "get_pack_tool",
    "pack_price_units",
    "parse_envelope",
    "split_urls",
    "verify_envelope",
    "verify_page",
]

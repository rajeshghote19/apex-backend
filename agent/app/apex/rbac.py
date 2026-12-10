"""Two-tier RBAC (architecture.md, Phase 7c): resolves per-role access to
`security_tier`-tagged evidence BEFORE any retrieval call runs (pre-retrieval,
not a post-filter — see CLAUDE.md's RBAC rule).

The case-study/proposal library has no real client names (every `client`
value is an anonymized descriptor, e.g. "a Leading Fortune 500 Bank") — so
the restricted set below is a real, existing subset of those descriptor
values, not an invented client list. A chunk's `security_tier` is computed
once, at KB-source build time (scripts/build_kb_source.py), from whether its
`client` value is in RESTRICTED_CLIENTS.
"""

RESTRICTED_CLIENTS = {
    "a Leading US Financial Services Company",
    "a Global Financial Services Company",
    "a Leading Banking Institution",
    "a Leading Fortune 500 Bank",
    "a Leading Digital Currency Wallet",
    "a Global Investment Firm",
    "a Leading Insurance Provider",
    "a Leading Credit Union",
    "a Leading Investment Bank",
    "a Leading Health Insurance Provider",
    "a Leading Life Insurance Provider",
}

ROLE_ALLOWED_TIERS: dict[str, set[str]] = {
    "standard_associate": {"standard"},
    "executive_cleared": {"standard", "executive_cleared"},
    "bid_manager": {"standard"},  # back-compat alias for the pre-Phase-7 default role
}


def resolve_allowed_tiers(role: str) -> set[str]:
    """Unknown roles get the least-privileged tier, not an error — a typo'd
    role must never silently grant restricted access."""
    return ROLE_ALLOWED_TIERS.get(role, {"standard"})


def security_tier_for_client(client: str) -> str:
    return "executive_cleared" if client in RESTRICTED_CLIENTS else "standard"

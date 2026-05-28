"""DeFi domain adapter — ARCHON for protocol simulation, audit, and counterfactual analysis."""
from archon.domains.defi.adapter import (
    DEFI_ACTION_TYPES,
    DEFI_DISPATCH_ENTRIES,
    DeFiOracleBridge,
    defi_policy_templates,
    run_flash_loan_demo,
    register_defi_handlers,
    apply_swap,
    apply_add_liquidity,
    apply_oracle_update,
)

# Auto-register DeFi handlers on import
register_defi_handlers()

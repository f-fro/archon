"""
CLI formatting helpers — make ARCHON output beautiful and human-readable.
No external dependencies. Pure ANSI escape codes + Unicode box drawing.
"""

import shutil
from typing import Any, Dict, List, Optional, Tuple


# -- ANSI colors ----------------------------------------------

class C:
    """ANSI color constants — noop when output is redirected."""
    _no_color = False

    @classmethod
    def _init(cls):
        try:
            cls._no_color = not shutil.get_terminal_size().columns
        except Exception:
            cls._no_color = True

    BOLD = "\033[1m"
    DIM = "\033[2m"
    RESET = "\033[0m"

    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"
    GRAY = "\033[90m"

    RED_BG = "\033[41m"
    GREEN_BG = "\033[42m"
    YELLOW_BG = "\033[43m"
    BLUE_BG = "\033[44m"

    @classmethod
    def s(cls, code: str, text: str) -> str:
        """Apply color if terminal supports it."""
        if cls._no_color:
            return text
        return f"{code}{text}{cls.RESET}"

    @classmethod
    def bold(cls, text: str) -> str:
        return cls.s(cls.BOLD, text)

    @classmethod
    def green(cls, text: str) -> str:
        return cls.s(cls.GREEN, text)

    @classmethod
    def red(cls, text: str) -> str:
        return cls.s(cls.RED, text)

    @classmethod
    def yellow(cls, text: str) -> str:
        return cls.s(cls.YELLOW, text)

    @classmethod
    def blue(cls, text: str) -> str:
        return cls.s(cls.BLUE, text)

    @classmethod
    def magenta(cls, text: str) -> str:
        return cls.s(cls.MAGENTA, text)

    @classmethod
    def cyan(cls, text: str) -> str:
        return cls.s(cls.CYAN, text)

    @classmethod
    def gray(cls, text: str) -> str:
        return cls.s(cls.GRAY, text)

    @classmethod
    def dim(cls, text: str) -> str:
        return cls.s(cls.DIM, text)


# -- Box drawing ----------------------------------------------
# ASCII-safe (works on Windows cp1251, all terminals)

_H = "-"
_V = "│"
_TL = "+"
_TR = "+"
_BL = "+"
_BR = "+"
_LV = "+"
_RV = "+"
_TV = "+"
_BV = "+"
_CR = "+"


def _width() -> int:
    try:
        return shutil.get_terminal_size().columns
    except Exception:
        return 80


def rule(title: str = "", char: str = "-") -> str:
    """Print a horizontal rule with optional centered title."""
    w = _width()
    if title:
        avail = w - len(title) - 4
        if avail < 4:
            return char * w
        left = avail // 2
        right = avail - left
        return f"{char * left}  {C.bold(title)}  {char * right}"
    return char * w


def heading(text: str, level: int = 1) -> str:
    """Print a section heading."""
    if level == 1:
        return f"\n{C.bold(C.cyan(text))}\n{rule('', '=')}"
    return f"\n  {C.bold(C.blue(text))}"


def table(headers: List[str], rows: List[List[str]]) -> str:
    """Draw a markdown-style table with aligned columns."""
    if not rows:
        return ""

    cols = len(headers)
    # Compute column widths (min 6, max 40)
    widths = []
    for i in range(cols):
        w = max(len(str(h)) for h in [headers[i]] + [r[i] if i < len(r) else "" for r in rows])
        widths.append(min(max(w + 2, 6), 40))

    sep = "| ".join(h.center(w) for h, w in zip(headers, widths))
    result = [f"| {sep} |"]

    for row in rows:
        cells = []
        for i in range(cols):
            val = str(row[i]) if i < len(row) else ""
            cells.append(val.ljust(widths[i]))
        sep = "| ".join(cells)
        result.append(f"| {sep} |")

    # Top and bottom borders
    # ASCII borders — no Unicode, works everywhere
    top = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    mid = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    bot = "+" + "+".join("-" * (w + 2) for w in widths) + "+"

    lines = [top, result[0], mid] + result[1:] + [bot]
    return "\n".join(lines)


# -- Event log display ----------------------------------------

_GOV_COLORS = {
    "ALLOW": lambda s: C.green(f"  ALLOW  "),
    "DENY": lambda s: C.red(f"  DENY   "),
    "THROTTLE": lambda s: C.yellow(f"THROTTLE "),
    "FREEZE": lambda s: C.magenta(f" FREEZE  "),
    "GENESIS": lambda s: C.dim(f" GENESIS "),
}


def action_label(action_type: str, params: Dict[str, Any]) -> str:
    """Short human-readable action description."""
    if action_type == "MINT":
        amt = params.get("amount", "?")
        return f"MINT {amt}"
    if action_type == "TRANSFER":
        tgt = params.get("target", "?")
        amt = params.get("amount", "?")
        return f"-> {tgt}  {amt}"
    if action_type == "FREEZE_AGENT":
        return "FREEZE"
    if action_type == "GENESIS":
        return "genesis"
    return f"{action_type} {params}"


def governance_badge(decision: str) -> str:
    """Color-coded governance badge."""
    fmt = _GOV_COLORS.get(decision)
    if fmt:
        return fmt(decision)
    return decision


def event_table(events: List) -> str:
    """Render a list of events as a formatted table."""
    headers = ["Step", "Agent", "Action", "Governance"]
    rows = []
    for ev in events:
        if ev.action_type == "GENESIS":
            continue
        rows.append([
            str(ev.step),
            ev.agent_id,
            action_label(ev.action_type, ev.action_params),
            governance_badge(ev.governance_decision),
        ])
    if not rows:
        return "  (no events)"
    return table(headers, rows)


# -- State display --------------------------------------------

def agent_table(agents: Dict[str, Dict]) -> str:
    """Render agent balances as a formatted table."""
    if not agents:
        return "  (no agents)"
    headers = ["Agent", "Balance", "Status"]
    rows = []
    for aid, data in sorted(agents.items()):
        bal = data.get("balance", 0.0)
        status = data.get("status", "ACTIVE")
        bal_str = f"{bal:>10.2f}" if isinstance(bal, (int, float)) else str(bal)
        s_colored = C.green(status) if status == "ACTIVE" else C.red(status)
        rows.append([aid, bal_str, s_colored])
    return table(headers, rows)


def cost_table(cost: Dict[str, float], diff: Optional[Dict[str, float]] = None) -> str:
    """Render cost breakdown, optionally with diff column."""
    if not cost and not diff:
        return "  (no cost data)"

    if diff:
        headers = ["Category", "Original", "Forked", "Delta"]
        rows = []
        all_keys = sorted(set(cost) | set(diff))
        for k in all_keys:
            orig_v = cost.get(k, 0.0)
            new_v = diff.get(k, 0.0)
            delta = new_v - orig_v
            if delta == 0:
                d_str = "  —"
            elif delta > 0:
                d_str = C.red(f"+{delta:.2f}")
            else:
                d_str = C.green(f"{delta:.2f}")
            rows.append([k, f"{orig_v:.2f}", f"{new_v:.2f}", d_str])
        return table(headers, rows)
    else:
        headers = ["Category", "Value"]
        rows = [[k, f"{v:.2f}"] for k, v in sorted(cost.items())]
        return table(headers, rows)


# -- Status bar -----------------------------------------------

def status_bar(items: List[Tuple[str, str]]) -> str:
    """Render a horizontal status bar: key: value | key: value."""
    parts = [f"{C.bold(k)}: {v}" for k, v in items]
    return " │ ".join(parts)


# -- Pool display --------------------------------------------

def pool_table(pool: Dict[str, float], diff_pool: Optional[Dict[str, float]] = None) -> str:
    """Render pool state, optionally with a diff column for comparison."""
    if not pool:
        return "  (no pool data)"
    if diff_pool:
        headers = ["Token", "Original", "Forked", "Verdict"]
        rows = []
        all_keys = sorted(set(pool) | set(diff_pool))
        for k in all_keys:
            orig_v = pool.get(k, 0.0)
            diff_v = diff_pool.get(k, 0.0)
            if diff_v > orig_v:
                verdict = C.green("PRESERVED")
            elif diff_v < orig_v:
                verdict = C.red(f"DRAINED  (lost {orig_v - diff_v:,.0f})")
            else:
                verdict = C.dim("—")
            rows.append([k, f"{orig_v:>12,.0f}", f"{diff_v:>12,.0f}", verdict])
        return table(headers, rows)
    headers = ["Token", "Balance"]
    rows = [[k, f"{v:>12,.0f}"] for k, v in sorted(pool.items())]
    return table(headers, rows)


# -- Demo-specific --------------------------------------------

LOGO = C.cyan("""
  +============================================+
  |        ARCHON  Observatory                 |
  |  Deterministic Governance & Replay Engine  |
  +============================================+
""")


def boxed(text: str, color=C.CYAN) -> str:
    """Put text in a simple colored box (ASCII-safe)."""
    lines = text.split("\n")
    w = max(len(l) for l in lines) + 4
    result = [color + "+" + "-" * w + "+" + C.RESET]
    for l in lines:
        result.append(color + "| " + l.ljust(w - 2) + " |" + C.RESET)
    result.append(color + "+" + "-" * w + "+" + C.RESET)
    return "\n".join(result)

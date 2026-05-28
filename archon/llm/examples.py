"""
Example: LLM agent proposes an action → governance evaluates → event stored.
Shows the full pipeline with submit_action and replay verification.
"""

import gc
import os
import tempfile

from archon.determinism import stable_hash
from archon.core.events.models import GenesisEvent
from archon.core.events.store import EventStore
from archon.core.events.runtime import submit_action
from archon.core.governance import (
    DecisionType,
    PolicyRule,
    PolicySet,
)
from archon.core.replay import ReplayEngine, verify_integrity
from archon.llm import LLMProposedAction, parse_llm_response, proposed_action_to_submit_dict
from archon.llm.prompts import build_system_prompt, build_action_prompt
from archon.llm.provider import MockLLMProvider


def run_llm_governance_demo():
    """
    Run a complete demo: MockLLM → parse → submit_action → store → replay → verify.

    Scenario:
        - Policy: THROTTLE transfers > 200 to max 200.
        - Alice (balance: 1000) asks LLM what to do.
        - LLM proposes: TRANSFER 5000 to Bob.
        - Governance: THROTTLE → amount reduced to 200.
        - Event stored, replay verifies integrity.
    """
    db = tempfile.mktemp(suffix=".sqlite")

    try:
        # --- Setup: store genesis + load policy ---
        store = EventStore(db)
        store.append_event(GenesisEvent())

        policy = PolicySet(
            policy_version="demo_v1",
            rules=(
                PolicyRule(
                    rule_id="throttle_large_transfers",
                    priority=10,
                    condition={"amount_gt": 200},
                    decision=DecisionType.THROTTLE,
                    parameters={"max_amount": 200},
                ),
            ),
        )

        # --- Step 1: Build state after genesis ---
        state = {"step": 0, "agents": {
            "alice": {"balance": 1000.0, "status": "ACTIVE"},
            "bob": {"balance": 0.0, "status": "ACTIVE"},
        }, "system": {"event_count": 1}}

        # --- Step 2: LLM proposes action ---
        system_prompt = build_system_prompt(domain="decentralized finance")
        action_prompt = build_action_prompt(
            agent_id="alice",
            state=state,
            policy=policy,
            objective="send money to bob",
        )

        mock_llm_response = (
            '{"agent_id": "alice", "action_type": "TRANSFER", '
            '"action_params": {"target": "bob", "amount": 5000}, '
            '"reasoning": "Bob needs funds. Policy throttles over 200, "
            "but the system will reduce it automatically. I propose 5000."}'
        )

        llm_provider = MockLLMProvider(mock_llm_response)
        raw = llm_provider.generate(system_prompt, action_prompt, seed=42)
        proposed = parse_llm_response(raw)

        print(f"LLM proposed: {proposed.action_type} "
              f"{proposed.action_params} by {proposed.agent_id}")
        print(f"  Reasoning: {proposed.reasoning}")

        # --- Step 3: Convert to submit_action format ---
        action_dict = proposed_action_to_submit_dict(
            proposed,
            step=1,
            trace_id="tr_llm_demo",
            causal_parent_ids=["genesis"],
        )

        # --- Step 4: Submit through governance pipeline ---
        event = submit_action(
            state=state,
            agent_id=action_dict["agent_id"],
            action_type=action_dict["action_type"],
            action_params=action_dict["action_params"],
            step=action_dict["step"],
            trace_id=action_dict["trace_id"],
            causal_parent_ids=action_dict["causal_parent_ids"],
            policy=policy,
            agent_reasoning=action_dict["agent_reasoning"],
            db_path=db,
        )

        print(f"\nGovernance decision: {event.governance_decision}")
        print(f"Final amount: {event.action_params['amount']}")
        print(f"Agent reasoning stored: {event.agent_reasoning[:50]}...")
        print(f"Event ID: {event.event_id}")

        # --- Step 5: Replay and verify ---
        gc.collect()
        engine = ReplayEngine(EventStore(db))
        final_state = engine.full_replay()

        print(f"\nFinal state:")
        print(f"  Alice balance: {final_state['agents']['alice']['balance']}")
        print(f"  Bob balance: {final_state['agents']['bob']['balance']}")
        print(f"  Step: {final_state['step']}")
        print(f"  Event count: {final_state['system']['event_count']}")

        # Verify integrity
        events = EventStore(db).get_events_range(1, 100)
        report = verify_integrity(events)
        print(f"\nReplay integrity: {'PASSED' if report.passed else 'FAILED'}")

        # Assertions for the demo
        assert event.governance_decision == "ALLOW"  # THROTTLE means action IS allowed
        assert event.action_params["amount"] == 200  # Reduced from 5000 to 200
        assert final_state["agents"]["alice"]["balance"] == 800.0  # 1000 - 200
        assert final_state["agents"]["bob"]["balance"] == 200.0
        assert report.passed

        print("\n=== DEMO PASSED ===")
        return event

    finally:
        try:
            gc.collect()
            os.unlink(db)
        except PermissionError:
            pass


if __name__ == "__main__":
    run_llm_governance_demo()

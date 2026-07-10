"""Tests for FOREX session context computation.

Validates that compute_session_context correctly identifies sessions,
overlaps, phases, and volatility biases across the full 24h cycle.
"""

from datetime import datetime, timezone
from services.technical_analysis import compute_session_context


def test_all_sessions():
    """Test session identification across all time windows."""
    test_cases = [
        # (label, utc_hour, minute, expected_session, expected_overlap, expected_vol_bias)
        ("Asian open", 0, 30, "asian", None, "low"),
        ("Asian mid", 4, 0, "asian", None, "low"),
        ("Asian close", 8, 0, "london", "asian_london", "high"),
        ("London open", 7, 30, "london", "asian_london", "high"),
        ("London mid (no overlap)", 10, 0, "london", None, "normal"),
        ("London-NY overlap start", 12, 0, "london_new_york_overlap", "london_new_york", "peak"),
        ("London-NY overlap mid", 14, 0, "london_new_york_overlap", "london_new_york", "peak"),
        ("NY after London close", 16, 30, "new_york", None, "normal"),
        ("NY mid", 18, 0, "new_york", None, "normal"),
        ("NY close", 20, 0, "new_york", None, "normal"),
        ("Off hours", 22, 0, "off_hours", None, "low"),
    ]

    failures = []
    for label, hour, minute, exp_session, exp_overlap, exp_vol in test_cases:
        t = datetime(2026, 2, 10, hour, minute, tzinfo=timezone.utc)  # Tuesday
        ctx = compute_session_context(t)

        if ctx.primary_session != exp_session:
            failures.append(f"{label}: session={ctx.primary_session}, expected={exp_session}")
        if ctx.overlap != exp_overlap:
            failures.append(f"{label}: overlap={ctx.overlap}, expected={exp_overlap}")
        if ctx.volatility_bias != exp_vol:
            failures.append(f"{label}: volatility_bias={ctx.volatility_bias}, expected={exp_vol}")

    assert not failures, "Session context failures:\n" + "\n".join(failures)


def test_weekend():
    """Test weekend detection."""
    # Saturday
    sat = datetime(2026, 2, 14, 12, 0, tzinfo=timezone.utc)
    ctx = compute_session_context(sat)
    assert ctx.is_weekend, "Saturday should be weekend"
    assert ctx.volatility_bias == "low", "Weekend should have low volatility bias"

    # Sunday
    sun = datetime(2026, 2, 15, 4, 0, tzinfo=timezone.utc)
    ctx = compute_session_context(sun)
    assert ctx.is_weekend, "Sunday should be weekend"

    # Wednesday
    wed = datetime(2026, 2, 11, 12, 0, tzinfo=timezone.utc)
    ctx = compute_session_context(wed)
    assert not ctx.is_weekend, "Wednesday should not be weekend"


def test_session_phases():
    """Test session phase detection (open/mid/close)."""
    # London open
    t = datetime(2026, 2, 10, 7, 30, tzinfo=timezone.utc)
    ctx = compute_session_context(t)
    assert ctx.session_phase == "open", f"London 07:30 should be 'open', got '{ctx.session_phase}'"

    # London mid
    t = datetime(2026, 2, 10, 11, 0, tzinfo=timezone.utc)
    ctx = compute_session_context(t)
    assert ctx.session_phase == "mid", f"London 11:00 should be 'mid', got '{ctx.session_phase}'"

    # London close
    t = datetime(2026, 2, 10, 15, 0, tzinfo=timezone.utc)
    ctx = compute_session_context(t)
    # At 15:00, London-NY overlap is active, phase should be 'close' for overlap
    assert ctx.session_phase in ("close", "mid"), f"15:00 phase should be close or mid, got '{ctx.session_phase}'"

    # Asian open
    t = datetime(2026, 2, 10, 0, 30, tzinfo=timezone.utc)
    ctx = compute_session_context(t)
    assert ctx.session_phase == "open", f"Asian 00:30 should be 'open', got '{ctx.session_phase}'"


def test_probabilistic_notes():
    """Test that appropriate notes are generated per session."""
    # Asian session should have range notes
    t = datetime(2026, 2, 10, 4, 0, tzinfo=timezone.utc)
    ctx = compute_session_context(t)
    assert len(ctx.probabilistic_notes) > 0, "Asian session should have notes"
    assert any("range" in n.lower() for n in ctx.probabilistic_notes), \
        "Asian notes should mention ranges"

    # London-NY overlap should have peak liquidity notes
    t = datetime(2026, 2, 10, 14, 0, tzinfo=timezone.utc)
    ctx = compute_session_context(t)
    assert any("overlap" in n.lower() or "largest" in n.lower()
               for n in ctx.probabilistic_notes), \
        "London-NY overlap notes should mention peak activity"

    # Weekend should have volume warning
    t = datetime(2026, 2, 14, 12, 0, tzinfo=timezone.utc)
    ctx = compute_session_context(t)
    assert any("weekend" in n.lower() for n in ctx.probabilistic_notes), \
        "Weekend notes should mention reduced volume"

    # Monday should have Monday-specific note
    t = datetime(2026, 2, 9, 4, 0, tzinfo=timezone.utc)  # Monday
    ctx = compute_session_context(t)
    assert any("monday" in n.lower() for n in ctx.probabilistic_notes), \
        "Monday notes should be present"

    # Friday should have Friday-specific note
    t = datetime(2026, 2, 13, 16, 0, tzinfo=timezone.utc)  # Friday
    ctx = compute_session_context(t)
    assert any("friday" in n.lower() for n in ctx.probabilistic_notes), \
        "Friday notes should be present"


def test_expected_behavior_text():
    """Test that expected behavior text is populated for all sessions."""
    sessions_to_test = [
        (2, 0),   # Asian
        (10, 0),  # London
        (14, 0),  # London-NY overlap
        (18, 0),  # New York
        (22, 0),  # Off hours
    ]

    for hour, minute in sessions_to_test:
        t = datetime(2026, 2, 10, hour, minute, tzinfo=timezone.utc)
        ctx = compute_session_context(t)
        assert ctx.expected_behavior, \
            f"Expected behavior should be populated at {hour:02d}:{minute:02d} UTC " \
            f"(session={ctx.primary_session})"


if __name__ == '__main__':
    test_all_sessions()
    test_weekend()
    test_session_phases()
    test_probabilistic_notes()
    test_expected_behavior_text()
    print("\nAll session context tests passed!")

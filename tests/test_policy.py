from citation_agent.judgment.policy import PolicyEngine, PolicyState


def _engine() -> PolicyEngine:
    return PolicyEngine({"window_ladder": [1, 3, "paragraph"], "max_consecutive_no_new": 10})


def test_window_ladder_ends_at_paragraph():
    engine = _engine()
    assert engine.next_window(1) == 3
    assert engine.next_window(3) == "paragraph"
    assert engine.next_window("paragraph") is None


def test_stop_on_no_new_positive_streak():
    engine = _engine()
    assert not engine.should_stop_paper(9)
    assert engine.should_stop_paper(10)


def test_stop_when_no_fulltext_ratio_too_high():
    engine = _engine()
    state = PolicyState(processed=10, no_fulltext=9)
    stop, reason = engine.should_stop_all(state)
    assert stop
    assert "无全文" in reason

def test_no_evidence_key_wins_over_legacy_key():
    """新键 max_consecutive_no_evidence 优先；旧键仍兼容（老配置不报错）。"""
    engine = PolicyEngine({"max_consecutive_no_evidence": 25, "max_consecutive_no_new": 10})
    assert engine.max_streak == 25
    legacy = PolicyEngine({"max_consecutive_no_new": 10})
    assert legacy.max_streak == 10

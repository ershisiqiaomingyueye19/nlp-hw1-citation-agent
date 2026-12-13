import os

from citation_agent.utils.env import load_env, parse_env_text


def test_parse_handles_comments_quotes_and_export():
    text = """
    # 注释行
    LLM_API_KEY=sk-abc

    export LLM_MODEL="gpt-4o-mini"   # 行尾说明
    S2_API_KEY='s2-xyz'
    不是键值对
    EMPTY=
    """
    parsed = parse_env_text(text)
    assert parsed["LLM_API_KEY"] == "sk-abc"
    assert parsed["LLM_MODEL"] == "gpt-4o-mini"
    assert parsed["S2_API_KEY"] == "s2-xyz"
    assert parsed["EMPTY"] == ""
    assert "不是键值对" not in parsed


def test_load_env_does_not_override_existing_variable(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("S2_API_KEY=from-file\nLLM_MODEL=file-model\n", encoding="utf-8")
    monkeypatch.setenv("S2_API_KEY", "from-shell")
    monkeypatch.delenv("LLM_MODEL", raising=False)

    applied = load_env(tmp_path)

    assert os.environ["S2_API_KEY"] == "from-shell"  # shell 优先
    assert os.environ["LLM_MODEL"] == "file-model"
    assert applied == {"LLM_MODEL": "file-model"}


def test_load_env_without_file_is_noop(tmp_path):
    assert load_env(tmp_path) == {}
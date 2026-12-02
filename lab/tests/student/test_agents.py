from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

import agent_advanced
import agent_baseline
import benchmark
from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import CompactMemoryManager, UserProfileStore


def make_config(tmp_path: Path):
    """TODO CP5: build an isolated config for tests."""

    # Hint:
    # - point `state_dir` into tmp_path
    # - reduce compact threshold so compaction happens quickly in tests
    return replace(load_config(tmp_path), compact_threshold_tokens=100, compact_keep_messages=2)


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    """TODO CP5: verify `User.md` can be created, updated, and edited."""

    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("maker") == ""
    note = "Hải Yến phụ trách xưởng gốm. Hải Yến dạy vào thứ Bảy."
    path = store.write_text("maker", note)
    store.write_text("MAKER", "Một hồ sơ khác.")
    assert path.name == "User.md"
    assert path != store.path_for("MAKER")
    assert store.read_text("maker") == note
    assert store.edit_text("maker", "Hải Yến", "Uyên") is True
    assert store.edit_text("maker", "thứ Hai", "thứ Ba") is False
    updated = "Uyên phụ trách xưởng gốm. Hải Yến dạy vào thứ Bảy."
    assert UserProfileStore(store.root_dir).read_text("maker") == updated
    assert store.read_text("MAKER") == "Một hồ sơ khác."
    assert store.file_size("maker") == len(updated.encode("utf-8"))


def test_compact_trigger(tmp_path: Path) -> None:
    """TODO CP5: verify long threads trigger compaction."""

    config = make_config(tmp_path)
    manager = CompactMemoryManager(config.compact_threshold_tokens, config.compact_keep_messages)
    thread = "ceramics"
    manager.append(thread, "user", "Mình tên là Hải Yến.")
    for index in range(5):
        manager.append(thread, "user", f"Mẻ nung {index} " + "cần giữ nhiệt ổn định và ghi số liệu. " * 8)
    recent = [
        {"role": "assistant", "content": "Mình đã đọc ghi chú về mẻ nung."},
        {"role": "user", "content": "Ngày mai mình sẽ kiểm tra lò."},
    ]
    for item in recent:
        manager.append(thread, item["role"], item["content"])
    context = manager.context(thread)
    assert context["messages"] == recent
    assert context["compactions"] >= 2
    assert "Hải Yến" in context["summary"]
    assert manager.context("another-thread") == {"messages": [], "summary": "", "compactions": 0}
    print(f"Compact {context['compactions']} lần, còn {len(context['messages'])} message gần nhất.")
    print(context["summary"])


def test_cross_session_recall(tmp_path: Path) -> None:
    """TODO CP5: verify advanced remembers across sessions and baseline does not."""

    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    fact = "Mình tên là Hải Yến. Mình đang sống ở Tuy Hòa."
    for agent in (baseline, advanced):
        agent.reply("maker", "learn", fact)
    question = "Mình tên gì và đang ở đâu?"
    same_thread = baseline.reply("maker", "learn", question)["response"]
    fresh_thread = baseline.reply("maker", "recall", question)["response"]
    restarted = AdvancedAgent(config, force_offline=True)
    after_restart = restarted.reply("maker", "recall", question)["response"]
    assert "Hải Yến" in same_thread and "Tuy Hòa" in same_thread
    assert "Hải Yến" not in fresh_thread and "Tuy Hòa" not in fresh_thread
    assert "Hải Yến" in after_restart and "Tuy Hòa" in after_restart


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    """TODO CP5: compare prompt load of baseline vs advanced on a long thread."""

    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for index in range(20):
        message = f"Mẻ nung {index}. " + "Lịch kiểm tra hệ thống thông gió và nhiệt độ trong xưởng. " * 9
        for agent in (baseline, advanced):
            agent.reply("maker", "long", message)
    assert advanced.compaction_count("long") > 0
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")


def test_correction_and_shared_thread_name(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    for agent_type in (BaselineAgent, AdvancedAgent):
        agent = agent_type(config, force_offline=True)
        agent.reply("maker", "shared", "Mình sống ở Tuy Hòa. Mình làm kỹ thuật viên gốm.")
        agent.reply("guest", "shared", "Mình sống ở Cao Bằng. Mình làm nhiếp ảnh gia.")
        agent.reply("maker", "shared", "Mình không còn ở Tuy Hòa, giờ mình chuyển đến sống ở Tam Kỳ.")
        agent.reply("maker", "shared", "Mình đến Bắc Giang đi họp. Làm đầu bếp chỉ là câu đùa.")
        agent.reply("maker", "shared", "Mình sống ở Tuy Hòa phải không?")
        thread = "recall" if agent_type is AdvancedAgent else "shared"
        answer = agent.reply("maker", thread, "Hiện tại mình ở đâu và làm nghề gì?")["response"]
        assert "Tam Kỳ" in answer and "kỹ thuật viên gốm" in answer
        assert all(value not in answer for value in ("Tuy Hòa", "Bắc Giang", "đầu bếp", "Cao Bằng", "nhiếp ảnh gia"))
        assert "Cao Bằng" in agent.reply("guest", "shared", "Mình sống ở đâu?")["response"]
        print(f"{agent_type.__name__} trả lời sau đính chính")
        print(answer)


def test_response_style_retains_independent_preferences(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    agent = AdvancedAgent(config, force_offline=True)
    agent.reply("maker", "learn", "Mình muốn bạn trả lời súc tích và kèm ví dụ về đồ gốm.")
    agent.reply("maker", "learn", "Mình muốn bạn trả lời bằng danh sách đánh số.")
    restarted = AdvancedAgent(config, force_offline=True)
    answer = restarted.reply("maker", "recall", "Nhắc lại cách trả lời mình thích.")["response"]
    assert all(value in answer for value in ("súc tích", "ví dụ về đồ gốm", "danh sách đánh số"))


def test_bonus_confidence(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    tentative = "Có lẽ mình thích uống trà ô long."
    definite = "Mình thích uống trà ô long."
    question = "Đồ uống yêu thích của mình là gì?"
    for case, threshold, statement, should_recall in (
        ("low-threshold", 0.3, tentative, True),
        ("high-threshold", 0.7, tentative, False),
        ("affirmative", 0.7, definite, True),
    ):
        isolated = replace(config, state_dir=tmp_path / case, confidence_threshold=threshold)
        agent = AdvancedAgent(isolated, force_offline=True)
        agent.reply("maker", "learn", statement)
        stored = "trà ô long" in agent.profile_store.read_text("maker")
        answer = AdvancedAgent(isolated, force_offline=True).reply("maker", "recall", question)["response"]
        recalled = "trà ô long" in answer
        assert stored == recalled == should_recall
        print(f"{statement} Ngưỡng {threshold}, ghi hồ sơ {stored}, recall sau restart {recalled}.")


def test_bonus_decay(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    preference = "Đồ uống yêu thích của mình là trà hoa cúc."
    question = "Đồ uống yêu thích của mình là gì?"
    for case, ttl, refresh, should_recall in (
        ("disabled", None, False, True),
        ("expired", 3, False, False),
        ("refreshed", 3, True, True),
    ):
        isolated = replace(config, state_dir=tmp_path / case)
        agent = AdvancedAgent(isolated, force_offline=True)
        agent.preference_ttl_turns = ttl
        agent.reply("maker", "learn", preference)
        agent.reply("maker", "activity", "Chào buổi sáng.")
        agent.reply("maker", "activity", preference if refresh else "Hôm nay xưởng mở cửa.")
        restarted = AdvancedAgent(isolated, force_offline=True)
        restarted.preference_ttl_turns = ttl
        restarted.reply("maker", "activity", "Mình vừa dọn bàn làm việc.")
        answer = restarted.reply("maker", "recall", question)["response"]
        recalled = "trà hoa cúc" in answer
        assert recalled == should_recall
        assert ("trà hoa cúc" in restarted.profile_store.read_text("maker")) == should_recall
        age = 2 if refresh else 4
        print(f"{preference} TTL {ttl}, tuổi fact {age}, xác nhận lại {refresh}, recall sau restart {recalled}.")


def make_live_config(tmp_path: Path):
    config = make_config(tmp_path)
    model = replace(config.model, provider="openai", model_name="fake-model", api_key="test-key-sentinel")
    return replace(config, model=model, live_mode=True)


def test_bonus_live_compares_fresh_threads_and_logs_reported_usage(tmp_path, monkeypatch, capsys) -> None:
    config = make_live_config(tmp_path)
    prompts: list[list[dict[str, str]]] = []

    class FakeChat:
        def invoke(self, messages):
            prompts.append(messages)
            if "?" in messages[-1]["content"] and "- favorite_drink: " in messages[0]["content"]:
                answer = "Bạn thích trà hoa đậu biếc."
            else:
                answer = "Mình chưa có thông tin."
            return SimpleNamespace(
                content=answer,
                response_metadata={"model_name": "fake-model-revision"},
                usage_metadata={"input_tokens": 14, "output_tokens": 6},
            )

    def build_fake(model):
        assert model is config.model
        return FakeChat()

    monkeypatch.setattr(agent_baseline, "build_chat_model", build_fake)
    monkeypatch.setattr(agent_advanced, "build_chat_model", build_fake)
    benchmark.run_bonus_live(config)
    log = capsys.readouterr().out

    assert len(prompts) == 4
    assert [len(prompt) for prompt in prompts] == [2, 2, 2, 2]
    assert prompts[0][-1] == prompts[2][-1] and prompts[1][-1] == prompts[3][-1]
    assert "trà hoa đậu biếc" not in prompts[1][0]["content"]
    assert "- favorite_drink: trà hoa đậu biếc" in prompts[3][0]["content"]
    assert "Tổng lượt gọi model — 4" in log
    assert "fake-model-revision" in log
    assert "Baseline live — Mình chưa có thông tin." in log
    assert "Advanced live — Bạn thích trà hoa đậu biếc." in log
    assert "| 28" in log and "| 12" in log
    assert config.model.api_key not in log
    assert not list(config.state_dir.glob("bonus-live-*"))


def test_benchmark_default_is_offline_with_live_config(tmp_path, monkeypatch, capsys) -> None:
    config = make_live_config(tmp_path)

    def fail_if_built(_config):
        pytest.fail("Default benchmark must not construct a live model")

    monkeypatch.setattr(agent_baseline, "build_chat_model", fail_if_built)
    monkeypatch.setattr(agent_advanced, "build_chat_model", fail_if_built)
    monkeypatch.setattr(benchmark, "load_config", lambda root: replace(config, data_dir=root / "lab/raw-data"))
    monkeypatch.setattr(sys, "argv", ["benchmark.py"])
    benchmark.main()
    log = capsys.readouterr().out
    assert "Standard benchmark" in log and "Long-context stress benchmark" in log


@pytest.mark.parametrize(
    ("status", "expected"), ((401, "xác thực"), (403, "quyền truy cập"), (404, "model"), (429, "quota"))
)
def test_bonus_live_provider_failure_is_reported_without_raw_payload(
    tmp_path, monkeypatch, capsys, status, expected
) -> None:
    config = make_live_config(tmp_path)
    failure = RuntimeError("raw payload with test-key-sentinel")
    failure.status_code = status
    calls = []

    class FailingChat:
        def invoke(self, messages):
            calls.append(messages)
            raise failure

    monkeypatch.setattr(agent_baseline, "build_chat_model", lambda _config: FailingChat())
    monkeypatch.setattr(benchmark, "load_config", lambda _root: config)
    monkeypatch.setattr(sys, "argv", ["benchmark.py", "--bonus-live"])
    with pytest.raises(SystemExit) as exit_info:
        benchmark.main()
    console = capsys.readouterr()
    assert exit_info.value.code == 1
    assert expected in console.err and config.model.api_key not in console.err
    assert console.out == ""
    assert len(calls) == 1


def test_advanced_does_not_commit_a_failed_live_turn(tmp_path, monkeypatch) -> None:
    config = make_live_config(tmp_path)

    class FailingChat:
        def invoke(self, messages):
            raise RuntimeError("Test provider failure")

    monkeypatch.setattr(agent_advanced, "build_chat_model", lambda _config: FailingChat())
    agent = AdvancedAgent(config)
    with pytest.raises(RuntimeError, match="Test provider failure"):
        agent.reply("maker", "learn", "Mình tên là Hải Yến.")
    assert agent.profile_store.read_text("maker") == ""
    assert not agent.compact_memory.state
    assert agent.token_usage("learn") == agent.prompt_token_usage("learn") == 0

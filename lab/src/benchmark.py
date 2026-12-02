from __future__ import annotations

from argparse import ArgumentParser
from dataclasses import dataclass, replace
import json
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
from typing import Any
from unicodedata import normalize

from tabulate import tabulate

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import LabConfig, load_config


class BonusConfigurationError(ValueError):
    pass


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """TODO CP4: read JSON conversations from disk."""

    return json.loads(path.read_text(encoding="utf-8"))


def _matched_facts(answer: str, expected: list[str]) -> int:
    answer_text = normalize("NFC", answer).casefold()
    return sum(normalize("NFC", fact).casefold() in answer_text for fact in expected)


def recall_points(answer: str, expected: list[str]) -> float:
    """TODO CP4: return 0 / 0.5 / 1 depending on how many expected facts appear."""

    matches = _matched_facts(answer, expected)
    if not matches:
        return 0.0
    return 1.0 if matches == len(expected) else 0.5


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """TODO CP4: add a lightweight quality score for offline mode."""

    if not expected:
        return 0.0
    matches = _matched_facts(answer, expected)
    concise = matches > 0 and len(answer.split()) <= 60
    return 4 * matches / len(expected) + int(concise)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """TODO CP4: evaluate one agent over many conversations.

    Pseudocode:
    1. For each conversation: feed its turns, then immediately ask its recall questions.
    2. Track `agent tokens only`.
    3. Track `prompt tokens processed`.
    4. Give EVERY recall question its own fresh thread. Include those turns in token totals.
    5. Compute average recall and quality.
    6. Record memory file growth and compaction count.
    """

    users = {conversation["user_id"] for conversation in conversations}
    initial_size = sum(agent.memory_file_size(user_id) for user_id in users)
    threads = []
    recall_scores = []
    quality_scores = []
    for idx, conversation in enumerate(conversations):
        user_id = conversation["user_id"]
        training_thread = f"training-{idx}"
        threads.append(training_thread)
        for turn in conversation["turns"]:
            agent.reply(user_id, training_thread, turn)
        for question_idx, question in enumerate(conversation["recall_questions"]):
            recall_thread = f"recall-{idx}-{question_idx}"
            threads.append(recall_thread)
            answer = agent.reply(user_id, recall_thread, question["question"])["response"]
            expected = question["expected_contains"]
            recall_scores.append(recall_points(answer, expected))
            quality_scores.append(heuristic_quality(answer, expected))

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(thread) for thread in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(thread) for thread in threads),
        recall_score=fmean(recall_scores) if recall_scores else 0.0,
        response_quality=fmean(quality_scores) if quality_scores else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(user_id) for user_id in users) - initial_size,
        compactions=sum(agent.compaction_count(thread) for thread in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    """TODO CP4: print a markdown table or tabulated output."""

    headers = [
        "Agent",
        "Agent tokens only",
        "Prompt tokens processed",
        "Cross-session recall",
        "Response quality",
        "Memory growth (bytes)",
        "Compactions",
    ]
    values = [
        (
            row.agent_name,
            row.agent_tokens_only,
            row.prompt_tokens_processed,
            row.recall_score,
            row.response_quality,
            row.memory_growth_bytes,
            row.compactions,
        )
        for row in rows
    ]
    return tabulate(values, headers=headers, tablefmt="github", floatfmt=".3f")


def _provider_usage(turns: list[dict[str, Any]], key: str) -> str:
    counts = [turn.get("provider_usage", {}).get(key) for turn in turns]
    reported = [count for count in counts if type(count) is int and count >= 0]
    if not reported:
        return "N/A"
    if len(reported) < len(turns):
        return f"{sum(reported)} ({len(reported)}/{len(turns)} lượt)"
    return str(sum(reported))


def run_bonus_live(config: LabConfig) -> None:
    if config.model.provider != "openai":
        raise BonusConfigurationError("Đặt LLM_PROVIDER=openai để chạy B3.")
    if not config.model.api_key:
        raise BonusConfigurationError("Thiếu OPENAI_API_KEY.")
    if not config.model.model_name.strip():
        raise BonusConfigurationError("Thiếu LLM_MODEL.")
    if not config.live_mode:
        raise BonusConfigurationError("Chế độ live đang tắt. Đặt LAB_FORCE_OFFLINE=0 và LLM_PROVIDER=openai.")

    learning = "Mình thích uống trà hoa đậu biếc."
    question = "Đồ uống yêu thích của mình là gì?"
    expected = ["trà hoa đậu biếc"]
    rows = []
    answers = []
    invocations = 0
    agents = {"Baseline": BaselineAgent, "Advanced": AdvancedAgent}
    for mode in ("offline", "live"):
        for name, agent_type in agents.items():
            with TemporaryDirectory(prefix="bonus-live-", dir=config.state_dir) as state:
                isolated = replace(config, state_dir=Path(state))
                agent = agent_type(isolated, force_offline=mode == "offline")
                turns = [
                    agent.reply("demo", "learn", learning),
                    agent.reply("demo", "recall", question),
                ]
            if any(turn["mode"] != mode for turn in turns):
                raise RuntimeError("The demo used an unexpected mode.")
            calls = len(turns) if mode == "live" else 0
            invocations += calls
            answer = turns[-1]["response"]
            reported_models = sorted({str(turn["provider_model"]) for turn in turns if turn.get("provider_model")})
            rows.append((
                name,
                mode,
                recall_points(answer, expected),
                calls,
                _provider_usage(turns, "input_tokens"),
                _provider_usage(turns, "output_tokens"),
                ", ".join(reported_models) or "N/A",
            ))
            answers.append(f"{name} {mode} — {answer}")

    headers = ["Agent", "Chế độ", "Recall", "Lượt gọi model", "Input tokens", "Output tokens", "Model provider báo"]
    output = "\n".join([
        "Bonus B3 — OpenAI",
        f"Model cấu hình — {config.model.model_name}",
        f"Dữ liệu giả, lượt học — {learning}",
        f"Câu hỏi ở thread mới — {question}",
        f"Tổng lượt gọi model — {invocations}",
        tabulate(rows, headers=headers, tablefmt="github", floatfmt=".1f", disable_numparse=(4, 5)),
        *answers,
    ])
    print(output.replace(config.model.api_key, "[redacted]"))


def _bonus_error(error: Exception) -> str:
    if isinstance(error, BonusConfigurationError):
        return str(error)
    status = getattr(error, "status_code", None)
    code = getattr(error, "code", None)
    if status == 401:
        return "OpenAI từ chối xác thực (HTTP 401). Kiểm tra OPENAI_API_KEY."
    if code == "model_not_found" or status == 404:
        return "Không tìm thấy endpoint hoặc model OpenAI. Kiểm tra LLM_MODEL và OPENAI_BASE_URL nếu có."
    if status == 403:
        return "OpenAI từ chối quyền truy cập (HTTP 403). Kiểm tra quyền của key và model."
    if code == "insufficient_quota" or status == 429:
        return "OpenAI báo hết quota hoặc vượt giới hạn tốc độ. Kiểm tra quota và giới hạn của project."
    if isinstance(error, ImportError):
        return "Thiếu dependency OpenAI. Kiểm tra lab/config/requirements-live.txt trong venv."
    return f"Không hoàn tất được lần chạy ({type(error).__name__}). Kiểm tra cấu hình và kết nối OpenAI."


def main() -> None:
    """TODO CP4: run both benchmark suites.

    Required benchmark sections:
    - Standard benchmark from `lab/raw-data/conversations.json`
    - Long-context stress benchmark from `lab/raw-data/advanced_long_context.json`

    Compare:
    - Baseline
    - Advanced

    Keep the same output columns as listed in README.md:
    - Agent tokens only
    - Prompt tokens processed
    - Cross-session recall
    - Response quality
    - Memory growth (bytes)
    - Compactions
    """

    parser = ArgumentParser(description="Benchmark bộ nhớ agent.")
    parser.add_argument("--bonus-live", action="store_true", help="So sánh offline và OpenAI trên dữ liệu giả.")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if args.bonus_live:
        try:
            run_bonus_live(load_config(root))
        except Exception as error:
            parser.exit(1, f"B3 — {_bonus_error(error)}\n")
        return
    config = load_config(root)

    # TODO CP4:
    # - load both datasets from root/lab/raw-data
    # - use tempfile.TemporaryDirectory and dataclasses.replace for isolated suite state
    # - initialize baseline and advanced agents with force_offline=True
    # - run benchmarks
    # - print comparison tables
    suites = (
        ("Standard benchmark", "conversations.json"),
        ("Long-context stress benchmark", "advanced_long_context.json"),
    )
    for title, dataset in suites:
        conversations = load_conversations(config.data_dir / dataset)
        with TemporaryDirectory(prefix="benchmark-", dir=config.state_dir) as temporary:
            suite_config = replace(config, state_dir=Path(temporary))
            rows = [
                run_agent_benchmark(name, agent_type(suite_config, force_offline=True), conversations, suite_config)
                for name, agent_type in (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent))
            ]
        print(title)
        print(format_rows(rows))
        print()


if __name__ == "__main__":
    main()

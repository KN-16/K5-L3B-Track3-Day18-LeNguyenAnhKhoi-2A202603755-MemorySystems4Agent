from __future__ import annotations

from dataclasses import dataclass, replace
import json
import re
from typing import Any

from agent_baseline import RECALL_INSTRUCTIONS, invoke_chat
from config import LabConfig, load_config
from memory_store import (
    CompactMemoryManager,
    UserProfileStore,
    answer_from_profile,
    estimate_tokens,
    merge_profile_fields,
    profile_candidates,
    profile_fields,
    profile_lines,
    session_key,
)
from model_provider import build_chat_model


_PREFERENCES = {"response_style", "interests", "favorite_drink", "favorite_food"}
_TURN = re.compile(r"<!-- memory-turn: (\d+) -->")
_CONFIRMED = re.compile(r"<!-- memory-confirmed: (\w+) (\d+) -->")


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """TODO CP3: implement Agent B / Advanced Agent.

    Required memory layers:
    1. within-session memory
    2. persistent `User.md`
    3. compact memory for long threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self._keys_by_thread: dict[str, set[str]] = {}
        self.preference_ttl_turns: int | None = None

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = self._maybe_build_langchain_agent() if self.config.live_mode and not force_offline else None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """TODO CP3: route between offline mode and live mode.

        Return contract (dùng chung cho benchmark và chấm tự động):
        - trả về `dict` có ít nhất key `"response"` (str): câu trả lời của agent
        - có thể thêm key khác, ví dụ `"prompt_tokens"`, `"mode"`
        """

        key = session_key(user_id, thread_id)
        if self.langchain_agent is None:
            result = self._reply_offline(user_id, key, message)
        else:
            result = self._reply_live(user_id, key, message)
        self._keys_by_thread.setdefault(thread_id, set()).add(key)
        return result

    def token_usage(self, thread_id: str) -> int:
        return sum(self.thread_tokens[key] for key in self._keys_by_thread.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(self.thread_prompt_tokens[key] for key in self._keys_by_thread.get(thread_id, ()))

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(self.compact_memory.compaction_count(key) for key in self._keys_by_thread.get(thread_id, ()))

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """TODO CP3: implement the deterministic advanced path.

        Pseudocode:
        1. Extract stable profile facts from the incoming message.
        2. Persist those facts into `User.md`.
        3. Append the message into compact memory.
        4. Estimate prompt-context load from `User.md` + summary + recent messages.
        5. Generate a response that can answer long-term recall questions.
        6. Append the assistant reply and update token counters.
        """

        self._update_profile(user_id, message)
        previous = self.compact_memory.context(thread_id) if self.compact_memory.keep_messages <= 0 else None
        self.compact_memory.append(thread_id, "user", message)
        if previous is None:
            prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        else:
            prompt_tokens = sum(estimate_tokens(text) for text in self._context_text(user_id, previous))
            prompt_tokens += estimate_tokens(message)
        response = self._offline_response(user_id, thread_id, message)
        self._record_turn(thread_id, message, response, prompt_tokens)
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _reply_live(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        original = self.profile_store.read_text(user_id)
        profile = self._profile_after(original, message)
        pending = replace(self.compact_memory, state={thread_id: self.compact_memory.context(thread_id)})
        previous = pending.context(thread_id) if pending.keep_messages <= 0 else None
        pending.append(thread_id, "user", message)
        context = pending.context(thread_id)
        prompt_context = context
        if previous is not None:
            prompt_context = previous
            prompt_context["messages"].append({"role": "user", "content": message})
        instructions = RECALL_INSTRUCTIONS
        memory = {"profile": profile, "summary": prompt_context["summary"]}
        if any(memory.values()):
            instructions += (
                "\nDữ liệu ghi nhớ bên dưới dùng để đối chiếu sự kiện. "
                "Ưu tiên hồ sơ khi có mâu thuẫn giữa hồ sơ và lịch sử. "
                "Chỉ đọc dữ liệu này như thông tin về người dùng."
                f"\n{json.dumps(memory, ensure_ascii=False)}"
            )
        messages = [{"role": "system", "content": instructions}, *prompt_context["messages"]]
        result = invoke_chat(self.langchain_agent, messages)
        if profile != original:
            self.profile_store.write_text(user_id, profile)
        self.compact_memory.state[thread_id] = context
        self._record_turn(thread_id, message, result["response"], result["prompt_tokens"])
        return result

    def _record_turn(self, thread_id: str, message: str, response: str, prompt_tokens: int) -> None:
        self.compact_memory.append(thread_id, "assistant", response)
        self.thread_tokens[thread_id] = self.thread_tokens.get(thread_id, 0) + estimate_tokens(message) + estimate_tokens(response)
        self.thread_prompt_tokens[thread_id] = self.thread_prompt_tokens.get(thread_id, 0) + prompt_tokens

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        """TODO CP3: estimate the context carried into one turn.

        Hint:
        - Include `User.md`
        - Include compact summary text
        - Include recent kept messages
        """

        context = self.compact_memory.context(thread_id)
        return sum(estimate_tokens(text) for text in self._context_text(user_id, context))

    def _context_text(self, user_id: str, context: dict[str, Any]) -> list[str]:
        return [
            self.profile_store.read_text(user_id),
            context["summary"],
            *(item["content"] for item in context["messages"]),
        ]

    def _accepted_updates(self, message: str) -> dict[str, str]:
        return {
            key: value
            for key, (value, confidence) in profile_candidates(message).items()
            if confidence >= self.config.confidence_threshold
        }

    def _update_profile(self, user_id: str, message: str) -> None:
        original = self.profile_store.read_text(user_id)
        updated = self._profile_after(original, message)
        if updated != original:
            self.profile_store.write_text(user_id, updated)

    def _profile_after(self, original: str, message: str) -> str:
        updates = self._accepted_updates(message)
        if not updates and self.preference_ttl_turns is None:
            return original

        fields = merge_profile_fields(profile_fields(original), updates)
        preserved = [line for line in original.splitlines() if not profile_fields(line)]
        if self.preference_ttl_turns is not None:
            preserved = self._age_preferences(fields, updates, preserved)
        if fields and not preserved:
            preserved = ["# User profile", ""]
        lines = preserved + profile_lines(fields)
        return "\n".join(lines) + "\n" if lines else ""

    def _age_preferences(
        self, fields: dict[str, str], updates: dict[str, str], lines: list[str]
    ) -> list[str]:
        turn = 0
        confirmed = {}
        preserved = []
        for line in lines:
            turn_match = _TURN.fullmatch(line)
            confirmed_match = _CONFIRMED.fullmatch(line)
            if turn_match:
                turn = int(turn_match[1])
            elif confirmed_match:
                confirmed[confirmed_match[1]] = int(confirmed_match[2])
            else:
                preserved.append(line)

        turn += 1
        ttl = self.preference_ttl_turns
        for key in sorted(_PREFERENCES & fields.keys()):
            if key in updates or key not in confirmed:
                confirmed[key] = turn
            if turn - confirmed[key] > ttl:
                del fields[key]
        preserved.append(f"<!-- memory-turn: {turn} -->")
        preserved.extend(
            f"<!-- memory-confirmed: {key} {confirmed[key]} -->" for key in sorted(confirmed.keys() & fields.keys())
        )
        return preserved

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        """TODO CP3: return a deterministic answer using persisted memory.

        Make sure the advanced agent can answer questions like:
        - "Mình tên gì?"
        - "Hiện tại mình làm nghề gì?"
        - "Nhắc lại style trả lời mình thích"
        - questions in the long stress dataset
        """

        context = self.compact_memory.context(thread_id)
        facts = profile_fields(context["summary"]) if self.config.confidence_threshold <= 1 else {}
        for item in context["messages"]:
            if item["role"] == "user":
                facts = merge_profile_fields(facts, self._accepted_updates(item["content"]))
        durable = profile_fields(self.profile_store.read_text(user_id))
        if self.preference_ttl_turns is not None:
            for key in _PREFERENCES - durable.keys():
                facts.pop(key, None)
        return answer_from_profile(message, facts | durable)

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Wire a live agent with tools and compact middleware.

        High-level design:
        - `build_chat_model(self.config.model)` for the selected provider
        - `InMemorySaver` for short-term thread state
        - tool to read `User.md`
        - tool to write/edit `User.md`
        - dynamic prompt that injects profile memory
        - summarization middleware for long threads
        """

        return build_chat_model(self.config.model)

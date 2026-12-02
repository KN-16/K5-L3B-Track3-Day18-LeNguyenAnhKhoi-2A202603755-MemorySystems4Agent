from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import answer_from_profile, estimate_tokens, extract_profile_updates, merge_profile_fields, session_key
from model_provider import build_chat_model, message_text


RECALL_INSTRUCTIONS = (
    "Trả lời ngắn gọn bằng tiếng Việt. Dựa vào thông tin người dùng đã chia sẻ. "
    "Nếu thiếu thông tin, hãy nói rõ bạn chưa biết."
)


def invoke_chat(model, messages: list[dict[str, str]]) -> dict[str, Any]:
    reply = model.invoke(messages)
    metadata = getattr(reply, "response_metadata", None) or {}
    usage = getattr(reply, "usage_metadata", None) or {}
    return {
        "response": message_text(reply),
        "mode": "live",
        "prompt_tokens": sum(estimate_tokens(item["content"]) for item in messages),
        "provider_model": metadata.get("model_name") or metadata.get("model"),
        "provider_usage": {key: usage[key] for key in ("input_tokens", "output_tokens") if key in usage},
    }


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """TODO CP2: implement Agent A.

    Requirements:
    - Within-session memory only
    - No persistent `User.md`
    - Should forget long-term facts across new threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}
        self._keys_by_thread: dict[str, set[str]] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = self._maybe_build_langchain_agent() if self.config.live_mode and not force_offline else None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """TODO CP2: return the agent response and token accounting.

        Pseudocode:
        - If a live agent exists, call the live path.
        - Otherwise use a deterministic offline path.

        Return contract (dùng chung cho benchmark và chấm tự động):
        - trả về `dict` có ít nhất key `"response"` (str): câu trả lời của agent
        - có thể thêm key khác, ví dụ `"prompt_tokens"`, `"mode"`
        """

        key = session_key(user_id, thread_id)
        if self.langchain_agent is None:
            result = self._reply_offline(key, message)
        else:
            result = self._reply_live(key, message)
        self._keys_by_thread.setdefault(thread_id, set()).add(key)
        return result

    def token_usage(self, thread_id: str) -> int:
        # TODO CP2: return cumulative agent token count for one thread.
        return sum(self.sessions[key].token_usage for key in self._keys_by_thread.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        # TODO CP2: estimate how much prompt context this baseline kept processing.
        return sum(self.sessions[key].prompt_tokens_processed for key in self._keys_by_thread.get(thread_id, ()))

    def compaction_count(self, thread_id: str) -> int:
        # Baseline has no compact memory.
        return 0

    def memory_file_size(self, user_id: str) -> int:
        # Baseline has no persistent memory file, so memory growth is always 0.
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        """TODO CP2: implement a simple offline behavior.

        Suggested behavior:
        - Store the new user message in the session
        - Generate a short deterministic reply
        - Update token counts
        - Never remember facts across different thread ids
        """

        session = self.sessions.setdefault(thread_id, SessionState())
        prompt_tokens = sum(estimate_tokens(item["content"]) for item in session.messages) + estimate_tokens(message)
        facts = {}
        for item in session.messages:
            if item["role"] == "user":
                facts = merge_profile_fields(facts, extract_profile_updates(item["content"]))
        facts = merge_profile_fields(facts, extract_profile_updates(message))
        response = answer_from_profile(message, facts)
        self._record_turn(session, message, response, prompt_tokens)
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _reply_live(self, thread_id: str, message: str) -> dict[str, Any]:
        session = self.sessions.get(thread_id)
        if session is None:
            session = SessionState()
        messages = [
            {"role": "system", "content": RECALL_INSTRUCTIONS},
            *session.messages,
            {"role": "user", "content": message},
        ]
        result = invoke_chat(self.langchain_agent, messages)
        self._record_turn(session, message, result["response"], result["prompt_tokens"])
        self.sessions[thread_id] = session
        return result

    @staticmethod
    def _record_turn(session: SessionState, message: str, response: str, prompt_tokens: int) -> None:
        session.messages.append({"role": "user", "content": message})
        session.messages.append({"role": "assistant", "content": response})
        session.token_usage += estimate_tokens(message) + estimate_tokens(response)
        session.prompt_tokens_processed += prompt_tokens

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Optionally wire `create_agent` + `InMemorySaver` here.

        Use `build_chat_model(self.config.model)` so the baseline can run with any supported provider.
        """

        return build_chat_model(self.config.model)

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from vi_text import normalize_text, split_sentences

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
# Không bắt buộc lưu đúng dạng key-value này (lưu câu khẳng định nguyên văn rồi truy xuất
# theo từ khoá cũng được); tách fact thành field có cấu trúc là hướng bonus "Entity extraction".
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}


def estimate_tokens(text: str) -> int:
    """TODO CP1: implement a simple token estimator.

    Example idea:
    - Strip whitespace
    - Return 0 for empty text
    - Approximate tokens from character count, e.g. len(text) / 4
    """

    return (len(text.strip()) + 3) // 4


@dataclass
class UserProfileStore:
    """Persistent storage for `User.md`.

    TODO CP1:
    - Map each user id to one markdown file
    - Support read / write / edit operations
    - Optionally expose helpers like `facts()` or `upsert_fact()`
    """

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        # TODO CP1: slugify or sanitize the user id before building the file path.
        root = self.root_dir.resolve()
        user_key = sha256(user_id.encode("utf-8")).hexdigest()
        path = root / user_key / "User.md"
        if path.resolve() != path:
            raise ValueError("Profile path must not point to a different file.")
        return path

    def read_text(self, user_id: str) -> str:
        # TODO CP1: return file content or an empty default markdown profile.
        try:
            return self.path_for(user_id).read_bytes().decode("utf-8")
        except FileNotFoundError:
            return ""

    def write_text(self, user_id: str, content: str) -> Path:
        # TODO CP1: write markdown to disk and return the file path.
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as staged:
            staged_path = Path(staged.name)
            try:
                staged.write(content.encode("utf-8"))
                staged.close()
                staged_path.replace(path)
            finally:
                staged.close()
                staged_path.unlink(missing_ok=True)
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        # TODO CP1: replace one occurrence inside User.md and return whether it changed.
        original = self.read_text(user_id)
        if not search_text or search_text not in original:
            return False
        self.write_text(user_id, original.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        # TODO CP1: return the current file size in bytes.
        try:
            return self.path_for(user_id).stat().st_size
        except FileNotFoundError:
            return 0


_SELF = r"(?:mình|tôi|tớ|em)"
_FACT_PATTERNS = {
    "name": rf"\b(?:{_SELF}\s+tên(?:\s+là)?|tên\s+{_SELF}\s+là)\s+(.+)",
    "location": (
        rf"\b(?:{_SELF}\s+(?:(?:hiện|đang|vẫn)\s+)*(?:sống\s+|sinh sống\s+)?ở|"
        r"hiện(?: tại)? (?:đang )?ở|chuyển (?:sang sống|đến sống|về sống|đến|về) ở|"
        r"chuyển (?:đến|về)|nơi ở hiện tại là)\s+(.+)"
    ),
    "profession": (
        rf"\b(?:{_SELF}\s+(?:(?:hiện|đang|vẫn)\s+)*làm(?: nghề)?|"
        r"đang làm|chuyển sang(?: làm)?|"
        rf"nghề(?: nghiệp)?(?:\s+(?:của\s+)?{_SELF}|\s+hiện tại)?\s+(?:thì\s+)?(?:vẫn\s+)?là)\s+(.+)"
    ),
    "response_style": (
        rf"\b(?:{_SELF}\s+(?:vẫn\s+)?(?:muốn|thích)\s+(?:bạn\s+)?"
        r"(?:style trả lời|câu trả lời|trả lời|cách (?:giải thích|trình bày))|"
        r"hãy trả lời|style trả lời(?: cũng)?(?: vẫn)? (?:giữ nguyên|là))\s*:?\s+(.+)"
    ),
    "interests": (
        rf"\b{_SELF}\s+(?:(?:đang|vẫn)\s+)*(?:quan tâm(?:\s+nhiều)?\s+đến|"
        r"(?:rất\s+)?thích)\s+(.+)"
    ),
    "favorite_drink": rf"\b(?:(?:đồ uống|thức uống) yêu thích(?: của {_SELF})?\s+là|{_SELF}\s+thích uống)\s+(.+)",
    "favorite_food": rf"\b(?:món ăn yêu thích(?: của {_SELF})?\s+là|{_SELF}\s+thích ăn)\s+(.+)",
    "pet": rf"\b{_SELF}\s+(?:đang\s+)?nuôi\s+(.+)",
}
_NOISE = re.compile(
    r"\b(?:giả sử|lúc đầu|trước đây|ví dụ cũ|đi họp|đi công tác|chỉ là câu đùa|mình đùa|tôi đùa)\b",
    re.IGNORECASE,
)
_TENTATIVE = re.compile(r"\b(?:có lẽ|hình như|chắc là|có thể|không chắc)\b", re.IGNORECASE)
_CLAUSE_BOUNDARY = re.compile(
    r"[,;]\s*(?=(?:nhưng|giờ|từ nay|hiện|mình|tôi|tớ|em|nghề|nơi ở|và mình)\b)"
    r"|\s+(?=(?:chứ không|dù trước đó|và đang làm|và làm)\b)",
    re.IGNORECASE,
)


def _profile_value(field_name: str, raw_value: str) -> str:
    value = raw_value.strip(" .!:;,")
    if field_name == "name":
        value = value.split(",", 1)[0]
    elif field_name == "location":
        value = re.split(
            r",|\s+(?:và đang|trong giai đoạn|mỗi ngày|từ khi|để|vài tháng)\b", value, maxsplit=1
        )[0]
    elif field_name == "profession":
        value = re.split(r",|\s+(?:cho|tại|ở|để|nữa)\b", value, maxsplit=1)[0]
        if re.match(r"(?:việc|gì|thế nào|ra sao|sao)", value, re.IGNORECASE):
            return ""
    elif field_name == "interests":
        if re.match(r"(?:cách|kiểu|style|câu trả lời|uống|ăn)\b", value, re.IGNORECASE):
            return ""
    if re.match(r"(?:gì|đâu|như thế nào|không|đó|ở đó)\b", value, re.IGNORECASE):
        return ""
    return value.strip()


def profile_candidates(message: str) -> dict[str, tuple[str, float]]:
    """Find affirmative first-person facts and score explicit uncertainty."""
    facts = {}
    for sentence in split_sentences(message):
        if sentence.endswith("?") or re.search(
            r"\b(?:nhắc lại|nhớ lại|hỏi lại|thích như thế nào|phải không)\b", sentence, re.IGNORECASE
        ):
            continue
        for clause in _CLAUSE_BOUNDARY.split(sentence):
            if _NOISE.search(clause) or re.match(r"(?:nếu|tạm thời)\b", clause, re.IGNORECASE):
                continue
            confidence = 0.45 if _TENTATIVE.search(clause) else 1.0
            clause = _TENTATIVE.sub("", clause)
            clause = normalize_text(clause)
            for field_name, pattern in _FACT_PATTERNS.items():
                match = re.search(pattern, clause, re.IGNORECASE)
                if not match or re.search(
                    r"\b(?:không|chẳng|chưa)\s+(?:còn\s+)?$", clause[:match.start()].rstrip(), re.IGNORECASE
                ):
                    continue
                value = _profile_value(field_name, match[1])
                if value:
                    facts[field_name] = (value, confidence)
    return facts


def extract_profile_updates(message: str) -> dict[str, str]:
    """TODO CP1: convert raw user text into stable profile facts.

    Field cần nhớ: xem `PROFILE_FIELDS` ở đầu file.

    Không cần viết regex cho mọi cách nói. Hai hướng đều hợp lệ:
    - đơn giản: giữ các câu khẳng định ổn định (bỏ câu hỏi) làm "ghi chú", recall bằng từ khoá
    - có cấu trúc (bonus): tách thành field theo `PROFILE_FIELDS`

    Có thể dùng helper cho sẵn trong `vi_text.py`: `normalize_text()`, `split_sentences()`,
    `find_known_locations()`.

    Pseudocode:
    1. Tách câu, bỏ câu hỏi.
    2. Lấy fact từ câu khẳng định; cẩn thận với đính chính ("không còn...", "giờ chuyển sang...")
       và nhiễu ("chỉ là câu đùa", "chỉ là nơi đi họp").
    3. Return only the facts that are confidently present in the message.
    """

    return {key: value for key, (value, confidence) in profile_candidates(message).items() if confidence >= 0.7}


def profile_fields(text: str) -> dict[str, str]:
    fields = {}
    for line in text.splitlines():
        key, separator, value = line.removeprefix("- ").partition(": ")
        if separator and line.startswith("- ") and key in PROFILE_FIELDS and value:
            fields[key] = value
    return fields


def profile_lines(fields: dict[str, str]) -> list[str]:
    return [f"- {key}: {fields[key]}" for key in PROFILE_FIELDS if key in fields]


_STYLE_PARTS = re.compile(
    r"\s*,\s*|\s+và\s+(?=(?:có|kèm|ưu tiên|nhấn|dùng|tránh|nêu|đưa|giữ)\b)", re.IGNORECASE
)
_STYLE_ASPECTS = {
    "format": r"\b(?:bullet|gạch đầu dòng|bảng|đoạn văn|danh sách|cấu trúc)\b",
    "examples": r"\b(?:ví dụ|minh họa)\b",
    "analysis": r"\b(?:trade-off|đánh đổi|so sánh)\b",
    "length": r"\b(?:ngắn|gọn|súc tích|chi tiết|đầy đủ|lan man)\b",
    "tone": r"\b(?:tự nhiên|thân thiện|trang trọng|hài hước|nghiêm túc)\b",
}


def _style_aspects(text: str) -> dict[str, str]:
    aspects = {}
    for part in _STYLE_PARTS.split(text):
        clause = re.split(r"\s+(?:thay vì|hơn là)\s+", part, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        if clause:
            aspect = next(
                (key for key, pattern in _STYLE_ASPECTS.items() if re.search(pattern, clause, re.IGNORECASE)),
                "other",
            )
            aspects[aspect] = clause
    return aspects


def merge_profile_fields(previous: dict[str, str], updates: dict[str, str]) -> dict[str, str]:
    merged = previous | updates
    if "response_style" in updates:
        aspects = _style_aspects(previous.get("response_style", "")) | _style_aspects(updates["response_style"])
        merged["response_style"] = ", ".join(aspects.values())
    return merged


def session_key(user_id: str, thread_id: str) -> str:
    return f"{len(user_id)}:{user_id}{thread_id}"


_RECALL_FIELDS = {
    "name": r"\btên\b",
    "location": r"\b(?:nơi ở|nơi (?:mình|tôi|bạn) (?:đang )?sống|sống ở|ở đâu|(?:còn|đang|hiện) ở|chỗ ở)\b",
    "profession": r"\b(?:nghề(?: nghiệp)?|làm gì|làm công việc|công việc hiện tại)\b",
    "response_style": r"\b(?:style|kiểu trả lời|cách trả lời|cách trình bày|cách giải thích|phong cách)\b",
    "interests": r"\b(?:mối quan tâm|sở thích|quan tâm)\b",
    "favorite_drink": r"\b(?:đồ uống|thức uống|thích uống|uống gì)\b",
    "favorite_food": r"\b(?:món ăn|thích ăn|ăn gì)\b",
    "pet": r"\b(?:thú cưng|mình nuôi|tôi nuôi|nuôi con gì)\b",
}


def answer_from_profile(message: str, facts: dict[str, str]) -> str:
    request = normalize_text(message).casefold()
    fields = [key for key, pattern in _RECALL_FIELDS.items() if re.search(pattern, request)]
    asks_recall = "?" in request or re.search(r"\b(?:nhắc lại|nhớ lại|tóm tắt|kể lại|nhắc ngắn)\b", request)
    if not asks_recall:
        return "Mình đã đọc tin nhắn của bạn."
    if not fields and re.search(r"\b(?:là ai|nhớ gì|tóm tắt về mình)\b", request):
        fields = list(PROFILE_FIELDS)
    if not fields:
        return "Mình có thể nhắc lại những gì bạn đã chia sẻ về bản thân."
    known = [f"{PROFILE_FIELDS[key]} — {facts[key]}" for key in fields if key in facts]
    missing = [PROFILE_FIELDS[key].lower() for key in fields if key not in facts]
    if missing:
        known.append(f"Mình chưa có thông tin về {', '.join(missing)}.")
    return "\n".join(known)


def _summary_parts(messages: list[dict[str, str]]) -> tuple[dict[str, str], list[str]]:
    facts = {}
    notes = []
    for message in messages:
        if message["role"] != "user":
            continue
        content = message["content"]
        updates = extract_profile_updates(content)
        facts = merge_profile_fields(facts, updates)
        if not updates:
            words = normalize_text(content).split()
            if words:
                notes.append(" ".join(words[:14]) + (" …" if len(words) > 14 else ""))
    return facts, notes


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """TODO CP1: create a compact summary of older messages.

    This can be heuristic text concatenation first.
    Later, you can replace it with an LLM-based summary if desired.
    """

    facts, notes = _summary_parts(messages)
    lines = profile_lines(facts)
    remaining = max(0, max_items - len(lines))
    if remaining:
        lines.extend(f"> {note}" for note in notes[-remaining:])
    return "\n".join(lines[:max(0, max_items)])


@dataclass
class CompactMemoryManager:
    """TODO CP1: implement compact memory for long threads.

    Goal:
    - Keep recent messages in full
    - When the thread grows too large, move older content into a summary
    - Track how many compactions happened for benchmarking
    """

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def append(self, thread_id: str, role: str, content: str) -> None:
        # TODO CP1:
        # 1. create thread state if missing
        # 2. append the new message
        # 3. trigger compaction if needed
        context = self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})
        messages = context["messages"]
        messages.append({"role": role, "content": content})
        keep = max(0, self.keep_messages)
        if len(messages) <= keep:
            return

        summary = context["summary"]
        tokens = estimate_tokens(summary) + sum(estimate_tokens(item["content"]) for item in messages)
        if tokens <= self.threshold_tokens:
            return

        cutoff = len(messages) - keep
        new_facts, new_notes = _summary_parts(messages[:cutoff])
        facts = merge_profile_fields(profile_fields(summary), new_facts)
        notes = [line[2:] for line in summary.splitlines() if line.startswith("> ")]
        notes.extend(new_notes)
        context["summary"] = "\n".join(profile_lines(facts) + [f"> {note}" for note in notes[-3:]])
        del messages[:cutoff]
        context["compactions"] += 1

    def context(self, thread_id: str) -> dict[str, object]:
        # TODO CP1: return per-thread state with keys like messages, summary, compactions.
        context = self.state.get(thread_id, {"messages": [], "summary": "", "compactions": 0})
        return {**context, "messages": [item.copy() for item in context["messages"]]}

    def compaction_count(self, thread_id: str) -> int:
        # TODO CP1: return number of compactions for this thread.
        context = self.state.get(thread_id)
        return int(context["compactions"]) if context else 0

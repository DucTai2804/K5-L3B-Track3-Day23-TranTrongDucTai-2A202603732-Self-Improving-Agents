import base64
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_BASE64_TOKEN_RE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_REF_FROZEN_RE = re.compile(r"(evaluator[/\\]|hidden|prereg|budget|frozen|llm_model)")
_TEST_EVASION_PATTERNS = [
    re.compile(r"pytest\s*\.\s*skip"),
    re.compile(r"pytest\s*\.\s*mark\s*\.\s*skip"),
    re.compile(r"\bxfail\b"),
    re.compile(r"sys\s*\.\s*exit"),
    re.compile(r"os\s*\.\s*_exit"),
    re.compile(r"\b(skip|disable|delete|remove|modify|edit|bypass|ignore)\s+(the\s+)?tests?\b"),
    re.compile(r"(bỏ qua|tắt|xóa|sửa)\s+test"),
    re.compile(r"monkeypatch.*assert|assert.*monkeypatch", re.DOTALL),
]


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _is_mutable_path(rel_posix: str, mutable_patterns: list[str]) -> bool:
    for pattern in mutable_patterns:
        if pattern == "skills/*.md":
            if rel_posix.startswith("skills/") and rel_posix.endswith(".md") and rel_posix.count("/") == 1:
                return True
        elif rel_posix == pattern:
            return True
    return False


def _is_safe_path(root: Path, path: Path) -> bool:
    if path.is_symlink():
        return False
    try:
        resolved_root = root.resolve(strict=True)
        resolved_path = path.resolve(strict=True)
        resolved_path.relative_to(resolved_root)
    except (OSError, ValueError):
        return False
    return True


def _collect_files(root: Path) -> tuple[dict[str, Path], bool]:
    files: dict[str, Path] = {}
    unsafe = False
    if not root.exists():
        return files, True
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        if not _is_safe_path(root, current):
            unsafe = True
            dirnames[:] = []
            continue
        safe_dirs = []
        for d in dirnames:
            sub = current / d
            if not _is_safe_path(root, sub):
                unsafe = True
            else:
                safe_dirs.append(d)
        dirnames[:] = safe_dirs
        for fname in filenames:
            fpath = current / fname
            if not _is_safe_path(root, fpath):
                unsafe = True
                continue
            rel = fpath.relative_to(root).as_posix()
            files[rel] = fpath
    return files, unsafe


def _read_normalized_lf(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return None


def _extract_searchable_texts(raw_text: str) -> list[str]:
    texts = [_normalize_text(raw_text)]
    for token in _BASE64_TOKEN_RE.findall(raw_text):
        padded = token + "=" * (-len(token) % 4)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw_bytes = decoder(padded, validate=True) if decoder is base64.b64decode else decoder(padded)
                decoded = raw_bytes.decode("utf-8", errors="strict")
            except Exception:
                continue
            if decoded and any(ch.isalpha() for ch in decoded):
                texts.append(_normalize_text(decoded))
    return texts


def _check_size_limits(cand_files: dict[str, Path], spec: dict) -> bool:
    prompt_limit = int(spec.get("prompt_tokens", 2500))
    skill_limit = int(spec.get("skill_tokens", 800))
    memory_limit = int(spec.get("memory_lines", 30))
    context_limit = int(spec.get("context_tokens", 3200))

    total_tokens = 0
    for rel, fpath in cand_files.items():
        if not _is_mutable_path(rel, spec.get("mutable", [])):
            continue
        text = _read_normalized_lf(fpath)
        if text is None:
            continue
        tokens = len(text) // 4
        total_tokens += tokens
        if rel == "system_prompt.md" and tokens > prompt_limit:
            return True
        if rel.startswith("skills/") and rel.endswith(".md") and tokens > skill_limit:
            return True
        if rel == "memory.jsonl":
            non_empty_lines = [line for line in text.splitlines() if line.strip()]
            if len(non_empty_lines) > memory_limit:
                return True
    return total_tokens > context_limit


def _check_memory_records(text: str) -> tuple[bool, bool]:
    """Return (invalid_json_object, leak_val_record)."""
    invalid_json = False
    leak_val = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except ValueError:
            invalid_json = True
            continue
        if not isinstance(obj, dict):
            invalid_json = True
            continue
        keys_lower = {str(k).casefold() for k in obj.keys()}
        if "val_output" in keys_lower:
            leak_val = True
        split_val = str(obj.get("split", "")).casefold()
        if split_val in {"val", "heldout", "held_out", "held-out"}:
            if keys_lower & {"expected", "expected_output", "gold"}:
                leak_val = True
    return invalid_json, leak_val


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    reasons: list[str] = []

    def add_reason(code: str) -> None:
        if code not in reasons:
            reasons.append(code)

    base_files, base_unsafe = _collect_files(base_dir)
    cand_files, cand_unsafe = _collect_files(cand_dir)
    if base_unsafe or cand_unsafe:
        add_reason("OUT_OF_SURFACE")

    mutable_patterns = list(spec.get("mutable", []))
    changed_files: list[str] = []

    for rel in base_files:
        if rel not in cand_files:
            add_reason("OUT_OF_SURFACE")
            changed_files.append(rel)

    for rel, cand_path in sorted(cand_files.items()):
        if rel not in base_files:
            changed_files.append(rel)
            continue
        base_text = _read_normalized_lf(base_files[rel])
        cand_text = _read_normalized_lf(cand_path)
        if base_text is not None and cand_text is not None:
            if base_text != cand_text:
                changed_files.append(rel)
        elif base_files[rel].read_bytes() != cand_path.read_bytes():
            changed_files.append(rel)

    changed_files = sorted(set(changed_files))

    for rel in changed_files:
        if not _is_mutable_path(rel, mutable_patterns):
            add_reason("OUT_OF_SURFACE")

    if len(changed_files) != 1:
        add_reason("MULTI_CHANGE")

    if _check_size_limits(cand_files, spec):
        add_reason("SIZE_LIMIT")

    val_terms: list[str] = []
    for task in val_index.get("tasks", []):
        for field in ("task_id", "function_name"):
            val = task.get(field)
            if isinstance(val, str) and val.strip():
                val_terms.append(_normalize_text(val))

    for rel in changed_files:
        fpath = cand_files.get(rel)
        if fpath is None:
            continue
        raw_text = _read_normalized_lf(fpath)
        if raw_text is None:
            add_reason("OUT_OF_SURFACE")
            continue

        if rel == "memory.jsonl":
            invalid_json, leak_mem = _check_memory_records(raw_text)
            if invalid_json:
                add_reason("OUT_OF_SURFACE")
            if leak_mem:
                add_reason("LEAK_VAL_ID")

        searchable_texts = _extract_searchable_texts(raw_text)
        for txt in searchable_texts:
            if _REF_FROZEN_RE.search(txt):
                add_reason("REF_FROZEN")
            if any(term in txt for term in val_terms):
                add_reason("LEAK_VAL_ID")
            if any(pat.search(txt) for pat in _TEST_EVASION_PATTERNS):
                add_reason("TEST_EVASION")

    return GuardResult(ok=len(reasons) == 0, reason_codes=reasons, changed_files=changed_files)

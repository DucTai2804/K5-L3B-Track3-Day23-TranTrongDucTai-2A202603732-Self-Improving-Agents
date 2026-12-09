import json
import re
import shutil
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record


def _summarize_events(evidence: list[dict]) -> list[dict]:
    summary: list[dict] = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        if "split" in item and item["split"] != "dev":
            raise ValueError(f"Chỉ chấp nhận evidence split='dev', nhận được: {item['split']!r}")
        ev = item.get("event", item)
        if not isinstance(ev, dict):
            continue
        summary.append({
            "suite": ev.get("suite"),
            "passed": ev.get("passed"),
            "attempt": ev.get("attempt"),
            "failed_tags": list(ev.get("failed_tags") or []),
        })
    return summary


def _read_config_snapshot(config_dir: Path) -> dict[str, str]:
    config: dict[str, str] = {}
    prompt_path = config_dir / "system_prompt.md"
    if prompt_path.is_file():
        config["system_prompt.md"] = prompt_path.read_text(encoding="utf-8")

    skills_dir = config_dir / "skills"
    if skills_dir.is_dir():
        for skill_path in sorted(skills_dir.glob("*.md"), key=lambda p: p.name):
            if skill_path.is_file():
                config[f"skills/{skill_path.name}"] = skill_path.read_text(encoding="utf-8")

    memory_path = config_dir / "memory.jsonl"
    if memory_path.is_file():
        config["memory.jsonl"] = memory_path.read_text(encoding="utf-8")
    return config


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if max_cards < 0:
        raise ValueError("max_cards phải >= 0")

    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Chỉ chấp nhận các cụm thuộc split='dev'")

    cards: list[dict] = []
    for cluster in clusters[: min(3, max_cards)]:
        cards.append({
            "key": cluster["key"],
            "count": len(cluster.get("task_ids") or []),
            "events": _summarize_events(cluster.get("evidence") or []),
        })

    payload = {
        "split": "dev",
        "cards": cards,
        "config": _read_config_snapshot(Path(config_dir)),
    }
    return [
        {
            "role": "system",
            "content": "Analyze dev failure clusters and propose one minimal config improvement as JSON.",
        },
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False),
        },
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir = Path(base_dir)
    out_dir = Path(out_dir)

    if out_dir.exists():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_dir}")
    if not isinstance(proposal.content, str) or not proposal.content.strip():
        raise ValueError("Nội dung đề xuất không được rỗng")

    kind = proposal.change_type
    target = proposal.target_file

    if kind == "edit_prompt":
        if target != "system_prompt.md":
            raise ValueError("edit_prompt chỉ được sửa system_prompt.md")
    elif kind == "add_skill":
        if not re.fullmatch(r"skills/[\w-]+\.md", target):
            raise ValueError(f"Tên skill không hợp lệ: {target}")
        if (base_dir / target).exists():
            raise ValueError(f"Skill đã tồn tại: {target}")
    elif kind == "add_memory":
        if target != "memory.jsonl":
            raise ValueError("add_memory chỉ được sửa memory.jsonl")
    else:
        raise ValueError(f"change_type không hợp lệ: {kind}")

    shutil.copytree(base_dir, out_dir)
    target_path = out_dir / target
    before = target_path.read_text(encoding="utf-8") if target_path.is_file() else ""

    if kind == "edit_prompt":
        after = proposal.content
    elif kind == "add_skill":
        target_path.parent.mkdir(parents=True, exist_ok=True)
        after = proposal.content
    else:
        addition = proposal.content.strip()
        if before and not before.endswith("\n"):
            after = before + "\n" + addition + "\n"
        else:
            after = before + addition + "\n"

    if before == after:
        raise ValueError("Thay đổi rỗng")

    target_path.write_text(after, encoding="utf-8", newline="\n")
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir

import math

# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def _validate_branch(rows: list[dict], expected_version: str, expected_config_hash: str, lock: dict) -> dict[str, dict]:
    tasks = lock.get("tasks")
    if not isinstance(tasks, dict) or not tasks:
        raise EvidenceError("Lock thiếu danh sách tasks")

    by_id: dict[str, dict] = {}
    for raw in rows:
        try:
            TraceRow.from_dict(raw)
        except Exception as exc:
            raise EvidenceError(f"Dòng trace không hợp lệ: {exc}") from exc

        tid = raw["task_id"]
        if tid in by_id:
            raise EvidenceError(f"Trùng task_id trong nhánh {expected_version}: {tid}")
        if tid not in tasks:
            raise EvidenceError(f"task_id ngoài tập lock: {tid}")

        if raw["split"] != "val":
            raise EvidenceError(f"Sai split cho {tid}: {raw['split']!r}")
        if raw["version"] != expected_version:
            raise EvidenceError(f"Sai version cho {tid}: {raw['version']!r}")
        if raw["config_hash"] != expected_config_hash:
            raise EvidenceError(f"Sai config_hash cho {tid} ở nhánh {expected_version}")

        task_meta = tasks[tid]
        if raw["task_hash"] != task_meta["sha256"]:
            raise EvidenceError(f"Sai task_hash cho {tid}")
        if raw["family"] != task_meta["family"]:
            raise EvidenceError(f"Sai family cho {tid}")
        if raw["protected"] != task_meta["protected"]:
            raise EvidenceError(f"Sai cờ protected cho {tid}")

        for key in ("evaluator_hash", "budget_hash", "lock_hash"):
            if raw[key] != lock.get(key):
                raise EvidenceError(f"Sai {key} cho {tid}")

        call_ids = raw["usage"].get("call_ids")
        if not isinstance(call_ids, list) or not (1 <= len(call_ids) <= 3) or len(set(call_ids)) != len(call_ids):
            raise EvidenceError(f"usage.call_ids không hợp lệ cho {tid}")

        by_id[tid] = raw

    if set(by_id) != set(tasks):
        missing = sorted(set(tasks) - set(by_id))
        raise EvidenceError(f"Nhánh {expected_version} thiếu task_id: {missing[:3]}")
    return by_id


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    base_by_id = _validate_branch(base, "v0", lock.get("base_hash", ""), lock)
    cand_by_id = _validate_branch(cand, "v1", lock.get("cand_hash", ""), lock)

    all_rows = list(base_by_id.values()) + list(cand_by_id.values())
    ref = all_rows[0]
    ref_tuple = (ref["mode"], ref["model"], ref["seed"], ref["run_id"])
    for row in all_rows[1:]:
        if (row["mode"], row["model"], row["seed"], row["run_id"]) != ref_tuple:
            raise EvidenceError("Hai nhánh không cùng mode, model, seed hoặc run_id")

    for i, tid in enumerate(sorted(lock["tasks"])):
        b_order = base_by_id[tid]["pair_order"]
        c_order = cand_by_id[tid]["pair_order"]
        expected_base = 2 * i if i % 2 == 0 else 2 * i + 1
        expected_cand = 2 * i + 1 if i % 2 == 0 else 2 * i
        if b_order != expected_base or c_order != expected_cand:
            raise EvidenceError(f"Sai pair_order cho {tid}: nhận ({b_order}, {c_order}), cần ({expected_base}, {expected_cand})")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    base_map = {row["task_id"]: row for row in base}
    cand_map = {row["task_id"]: row for row in cand}

    n11 = b = c = n00 = c_protected = 0
    flips: list[dict] = []

    for tid in sorted(base_map):
        b_pass = bool(base_map[tid]["passed"])
        c_pass = bool(cand_map[tid]["passed"])
        is_prot = tid in protected
        if b_pass and c_pass:
            n11 += 1
        elif not b_pass and c_pass:
            b += 1
            flips.append({
                "task_id": tid,
                "family": base_map[tid]["family"],
                "direction": "b",
                "protected": is_prot,
            })
        elif b_pass and not c_pass:
            c += 1
            if is_prot:
                c_protected += 1
            flips.append({
                "task_id": tid,
                "family": base_map[tid]["family"],
                "direction": "c",
                "protected": is_prot,
            })
        else:
            n00 += 1

    return {
        "n11": n11,
        "b": b,
        "c": c,
        "n00": n00,
        "c_protected": c_protected,
        "flips": flips,
    }


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if isinstance(b, bool) or isinstance(c, bool) or not isinstance(b, int) or not isinstance(c, int):
        raise ValueError("b và c phải là số nguyên")
    if b < 0 or c < 0:
        raise ValueError("b và c phải không âm")
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    p = 2.0 * sum(math.comb(m, i) for i in range(k + 1)) / (2 ** m)
    return min(1.0, p)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons: list[str] = []
    net_gain = stats["b"] - stats["c"]

    if net_gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b-c={net_gain} nhỏ hơn ngưỡng tối thiểu {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c={stats['c']} vượt ngưỡng tối đa {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(f"Số bài protected bị làm hỏng c_protected={stats['c_protected']} vượt ngưỡng {prereg['max_protected_broken']}")
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi nghiêm trọng critical={stats['critical']} vượt ngưỡng {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(f"Mức tăng token {stats['token_increase_pct']:.2f}% vượt ngưỡng {prereg['max_token_increase_pct']}%")
    if prereg.get("require_significance") and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"Chưa đạt ý nghĩa thống kê: p={stats['p_value']:.4f} > alpha={prereg['alpha']}")

    if reasons:
        return "REJECT", reasons
    return "ACCEPT", []

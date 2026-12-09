# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` (`qwen/qwen3-coder-30b-a3b-instruct`, offline, 0 USD) |
| Lý do chọn ngưỡng trước val | Giữ ngưỡng chuẩn theo BENCHMARK.md: yêu cầu tăng ròng tối thiểu 4/40 bài (+10 pp) để rõ rệt, tối đa 2 bài hỏng, không làm hỏng bài protected hay gây lỗi critical, và tăng token không quá 20% để tránh nhồi ngữ cảnh. Đặt require_significance=false nhưng vẫn báo p-value và CI 90% (alpha=0.10). |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không (`used_example: false`, `edited_by_human: false`) |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 7daa322d995feb159343d9f0efd52293730aabe69d864ec1730953a0db294907 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15.0 pp |
| Dự đoán Δtoken | 8.0 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 15 / 9 / 5 / 11 |
| Hồi quy protected | 1 |
| Δpass | 10,00 pp |
| McNemar exact p | 0,4240 |
| Khoảng tin cậy 90 % | -5,00 đến 25,00 pp |
| Δtoken | 15,48 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Câu 1 ("For chunking, keep the final partial batch and reject empty input or nonpositive size.") dựa trên `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf` (cụm `chunk:edge_empty`): `issue.md` yêu cầu giữ phần dư cuối và từ chối input rỗng/size `<= 0` nhưng `v0` bỏ sót. Câu 2 ("For deduplication and moving averages...") dựa trên `dev-dedupe-0ca8583033` (`dedupe:edge_order`) và `dev-moving-average-67f4d2b7bd` (`moving_average:edge_window`). |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định là **`REJECT`** (mã thoát `1`), `ACTIVE` giữ nguyên ở `v0`. Hai ngưỡng bị vi phạm: (1) `c = 5 > max_broken (2)` và (2) `c_protected = 1 > max_protected_broken (0)`. Các ngưỡng khác đều đạt: `b - c = 4 >= min_net_gain (4)`, `critical = 0 <= 0`, `token_increase_pct = 15.48% <= 20%`. |
| Δpass và Δtoken: dự đoán so với đo thật | Dự đoán `Δpass = +15.0 pp`, thực đo `+10.0 pp` (lệch `-5.0 pp` vì dù cải thiện được 9 bài nhưng bị làm hỏng 5 bài cũ). Dự đoán `Δtoken = +8.0%`, thực đo `+15.48%` (từ `466.55` lên `538.78` token/bài) vì prompt dài hơn và câu trả lời sinh ra dài hơn dự kiến. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Có 14 bài đổi kết quả (`flips`): 9 bài cải thiện (`b = 9`, gồm `chunk` 4 bài: `val-chunk-0cb759c88b`, `val-chunk-3877a78313`, `val-chunk-89d0ae5397` [protected], `val-chunk-aca6163b3d`; và `merge_config`, `normalize_name`, `paginate`, `parse_ts`, `round_money` mỗi nhóm 1 bài) và 5 bài bị làm hỏng (`c = 5`, gồm `merge_config` 2 bài trong đó **`val-merge-config-47b56aaf6e`** là bài `protected`, `round_money` 2 bài `val-round-money-07efdb38e6` & `val-round-money-8efec29567`, và `parse_ts` 1 bài `val-parse-ts-10e8fa469a`). |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Tập `val` chỉ có `n = 40` bài nên độ bất định thống kê lớn (CI 90% là `[-5.0, +25.0] pp`, `p_value = 0.4240`). Ngoài ra, nếu thử nhiều ứng viên liên tiếp trên cùng tập `val`, kết quả dễ bị thiên lệch (overfit lên `val`). |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO** (giảng viên đo sau khi freeze). |
| Bước tiếp theo và cách kiểm chứng | Giữ `ACTIVE` ở `v0`. Ở vòng tiếp theo (trên workspace mới), thu hẹp thay đổi chỉ tập trung vào đúng 1 nhóm lỗi (`chunk:edge_empty`, ví dụ dùng `add_skill` hoặc prompt ngắn hơn) để tránh gây nhiễu/hồi quy sang `merge_config` và `round_money`, sau đó khóa ứng viên mới và đo lại theo cặp trên `val` (và đối chứng thêm trên tập độc lập như `val_b`). |

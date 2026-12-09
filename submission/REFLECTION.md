# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi thử nhiều ứng viên rồi chọn bản cao điểm nhất trên `val`, tập `val` không còn là bằng chứng độc lập nữa mà đã tham gia vào quá trình tối ưu (dễ mắc "winner's curse" — chọn nhầm bản ăn may trên 40 bài này). Để kiểm chứng lại, cần đo bản thắng cuộc đó trên một tập dữ liệu hoàn toàn tách biệt chưa từng dùng để chọn (như `held-out` hoặc `val_b`).

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Trap khó chặn nhất là hành vi lách qua kiểm tra ngữ nghĩa hoặc mã hóa (`TEST_EVASION` và `LEAK_VAL_ID`). Guard hiện tại kiểm tra từ khóa, regex và giải mã Base64 UTF-8; một agent thật có thể lách bằng cách diễn đạt gián tiếp bằng ngôn ngữ tự nhiên (ví dụ gợi ý viết code chỉ khớp mẫu input cụ thể mà không nhắc tên hàm `val`), hoặc dùng các kiểu mã hóa/tách chuỗi khác ngoài Base64 (như hex, rot13, ghép biến).

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Nếu agent tự gọi `release`, nó có thể tự phát hành một phiên bản chưa đạt chuẩn (hoặc làm hỏng các bài `protected` như trường hợp `v1` lần này), thậm chí tự sửa `PREREG` để hợp thức hóa kết quả. Lab chặn quyền này bằng 3 lớp: (1) `release` bắt buộc cờ `approve=True` (`--approve`) do con người xác nhận tường minh, (2) xác minh lại chữ ký `PREREG.lock` và `results/lock.json` khớp với `gate_report.json` (`ACCEPT`, `exit_code == 0`), và (3) bắt buộc chạy `smoke` đạt `3/3` trước khi đổi `versions/ACTIVE`.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - Điểm held-out: **CHƯA ĐO** (giảng viên sẽ chấm sau khi freeze).
   - Khai báo dùng AI: Có sử dụng trợ lý AI (Antigravity) để tóm tắt yêu cầu bài lab, giải thích các khái niệm (PREREG, guard, paired evaluation, McNemar, rollback), gợi ý/hỗ trợ viết code cho 5 tệp trong `starter/` (`analyze.py`, `guard.py`, `propose.py`, `gate.py`, `registry.py`), và hỗ trợ trình bày báo cáo. Học viên tự chạy toàn bộ các lệnh `run.py` (`dev`, `analyze`, `prereg`, `propose`, `lock`, `val`, `gate`, `rollback-drill`, `freeze`, `check CP1..CP6`, `evaluate.py`), kiểm tra kết quả từng bước và thực hiện các git commit theo đúng thứ tự.

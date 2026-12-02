# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Lê Nguyễn Anh Khôi
- MSSV: 2A202603755
- Link repo và commit code đã chạy: `783fb8af01c0c41c869cf05e87bd07dda21f9265`. [Repo GitHub](https://github.com/KN-16/K5-L3B-Track3-Day18-LeNguyenAnhKhoi-2A202603755-MemorySystems4Agent) · [Commit code](https://github.com/KN-16/K5-L3B-Track3-Day18-LeNguyenAnhKhoi-2A202603755-MemorySystems4Agent/commit/783fb8af01c0c41c869cf05e87bd07dda21f9265)
- Python, hệ điều hành, lệnh cài đặt và chạy: Python 3.13.12 trong `.venv`, pytest 8.4.2, Windows 11 build 26300 và PowerShell. Các lệnh cài đặt và chạy ở dưới.

#### 1. Cài và chạy offline như thế nào?

Chạy các lệnh offline từ thư mục gốc của repo. Trên Windows, kiểm tra `python --version` đạt từ 3.11 trở lên. Nếu chưa có `.venv`, tạo môi trường bằng `python -m venv .venv`.

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
$env:LAB_FORCE_OFFLINE = '1'
& $python -X utf8 -m pip install -r lab/config/requirements.txt
& $python -X utf8 lab/tools/check_frozen.py
& $python -X utf8 lab/tools/test_lab.py lab/tests/autograder -q
& $python -X utf8 lab/tools/test_lab.py lab/tests/student -q
& $python -X utf8 lab/tools/test_lab.py lab/tests/student -k "bonus_confidence or bonus_decay" -v -s
& $python -X utf8 lab/src/benchmark.py
& $python -X utf8 lab/src/benchmark.py
& $python -X utf8 lab/tools/test_lab.py -q
```

Phần offline chạy được khi chưa có `.env` hay API key. Trên bản sao sạch, toàn bộ 62 test đều pass và benchmark cho kết quả khớp từng byte với log nộp. Kiểm tra `$LASTEXITCODE` ngay sau mỗi lệnh Python để xác nhận lệnh hoàn thành với mã 0.

#### 2. Tái hiện B3 như thế nào?

Cài dependency live trong cùng `.venv`, tạo `.env` từ mẫu và điền `OPENAI_API_KEY` cục bộ. Lần chạy ghi trong log gọi trực tiếp `run_bonus_live()`. Tùy chọn `--bonus-live` trong commit trên gọi cùng hàm. [Mẫu cấu hình](../../lab/config/env.example)

```powershell
& $python -X utf8 -m pip install -r lab/config/requirements-live.txt
$env:LAB_FORCE_OFFLINE = '0'
$env:LLM_PROVIDER = 'openai'
$env:LLM_MODEL = 'gpt-4.1-mini-2025-04-14'
$env:LLM_TEMPERATURE = '0'
& $python -X utf8 lab/src/benchmark.py --bonus-live
```

## Thiết kế CP1–CP3

#### 1. Short-term, `User.md` và compact lưu gì?

| Lớp nhớ | Agent | Dữ liệu và phạm vi |
|---|---|---|
| Short-term | Baseline và Advanced | Tin nhắn trong RAM theo từng cặp user/thread. Baseline giữ lịch sử của thread. Advanced giữ các tin nhắn gần nhất khi lịch sử được nén. |
| `User.md` | Advanced | Các fact hiện hành của từng user, lưu trên đĩa để đọc lại ở thread mới hoặc khi tạo instance mới. |
| Compact | Advanced | Bản tóm tắt lịch sử cũ trong RAM theo thread. Thông tin từ lần nén trước được hợp nhất với phần lịch sử vừa nén. |

[BaselineAgent](../../lab/src/agent_baseline.py#L37) · [AdvancedAgent](../../lab/src/agent_advanced.py#L90) · [CompactMemoryManager](../../lab/src/memory_store.py#L327)

#### 2. Hai agent ước lượng token ra sao?

Cả hai dùng `(len(text.strip()) + 3) // 4`. Công thức bỏ khoảng trắng đầu và cuối, chia số ký tự cho 4 rồi làm tròn lên. Chuỗi trống hoặc toàn khoảng trắng cho 0. [estimate_tokens](../../lab/src/memory_store.py#L26)

#### 3. Khi nào compact chạy và giữ lại phần nào?

Khi tổng token ước lượng của bản tóm tắt và tin nhắn vượt ngưỡng, manager nén lịch sử cũ, hợp nhất fact và giữ tối đa ba ghi chú ngắn trong bản tóm tắt. Nội dung và thứ tự các tin nhắn gần nhất được giữ nguyên. Bộ đếm tăng khi có lịch sử thực sự được nén. Mặc định, ngưỡng kích hoạt là 600 token và giữ 4 tin nhắn gần nhất. [CompactMemoryManager.append](../../lab/src/memory_store.py#L327) · [Cấu hình mặc định](../../lab/src/config.py#L34)

#### 4. Hồ sơ có định dạng gì và cập nhật thế nào?

`User.md` là tệp UTF-8. Mỗi fact được lưu dưới dạng `- field: value`. `write_text()` ghi vào một tệp tạm cùng thư mục rồi thay tệp đích. `edit_text()` thay lần xuất hiện đầu tiên và trả `False` nếu thiếu chuỗi tìm. Test thay “Hải Yến” lần đầu bằng “Uyên” và kiểm lần xuất hiện thứ hai vẫn là “Hải Yến”. [UserProfileStore](../../lab/src/memory_store.py#L39) · [Test CRUD](../../lab/tests/student/test_agents.py#L28)

#### 5. Khi có đính chính hoặc dữ liệu nhiễu, agent xử lý thế nào?

Advanced trích fact đủ độ tin cậy và cập nhật hồ sơ trước khi trả lời. Giá trị mới thay giá trị cũ của cùng trường. Với sở thích về cách trả lời, code gộp các yêu cầu độc lập như độ dài, ví dụ và định dạng. Bộ trích bỏ qua câu hỏi và các tín hiệu như địa điểm đi họp hoặc câu đùa. Khi ngữ cảnh gần hoặc bản tóm tắt mâu thuẫn với hồ sơ, câu trả lời ưu tiên hồ sơ hiện hành. [Trích fact](../../lab/src/memory_store.py#L155) · [Hợp nhất fact](../../lab/src/memory_store.py#L241) · [AdvancedAgent._reply_offline](../../lab/src/agent_advanced.py#L90)

#### 6. Hai người dùng có cùng thread ID được tách thế nào? Đường dẫn hồ sơ được bảo vệ ra sao?

`session_key()` ghép user ID và thread ID, kèm độ dài user ID để xác định ranh giới. Mỗi user có một đường dẫn `profiles/<SHA-256 của user ID>/User.md`. `path_for()` từ chối đường dẫn nếu sau khi resolve nó trỏ sang vị trí khác, chẳng hạn qua liên kết. [session_key](../../lab/src/memory_store.py#L249) · [UserProfileStore.path_for](../../lab/src/memory_store.py#L50)

## Hai bảng benchmark CP4

#### 1. Kết quả Standard là gì?

Standard gồm 10 hội thoại, 101 lượt học và 14 câu recall.

| Agent    |   Agent tokens only |   Prompt tokens processed |   Cross-session recall |   Response quality |   Memory growth (bytes) |   Compactions |
|----------|---------------------|---------------------------|------------------------|--------------------|-------------------------|---------------|
| Baseline |                2759 |                     12233 |                  0.000 |              0.000 |                       0 |             0 |
| Advanced |                2834 |                     20819 |                  1.000 |              5.000 |                     437 |             0 |

#### 2. Kết quả Stress là gì?

Stress gồm 1 hội thoại, 16 lượt học và 3 câu recall. Hai bảng lấy từ cùng tệp log của commit ghi ở đầu báo cáo. [Log benchmark](../../lab/results/benchmark.txt)

| Agent    |   Agent tokens only |   Prompt tokens processed |   Cross-session recall |   Response quality |   Memory growth (bytes) |   Compactions |
|----------|---------------------|---------------------------|------------------------|--------------------|-------------------------|---------------|
| Baseline |                2626 |                     21596 |                  0.000 |              0.000 |                       0 |             0 |
| Advanced |                2670 |                      8809 |                  1.000 |              5.000 |                     467 |             8 |

#### 3. Quality 0–5 được tính thế nào?

Điểm mỗi câu là `4 × số fact khớp / số fact kỳ vọng`, cộng 1 nếu câu trả lời dài tối đa 60 từ và khớp ít nhất một fact. Danh sách kỳ vọng rỗng cho 0. Điểm trong bảng là trung bình trên các câu recall. [heuristic_quality](../../lab/src/benchmark.py#L54)

#### 4. Recall được chuẩn hóa và chấm thế nào?

Bộ chấm áp dụng NFC và `casefold()` cho câu trả lời lẫn các chuỗi kỳ vọng. Khớp toàn bộ được 1, khớp một phần được 0,5, không khớp hoặc danh sách kỳ vọng rỗng được 0. Chỉ bộ chấm đọc `expected_contains`. Recall trong bảng là trung bình theo câu. [recall_points](../../lab/src/benchmark.py#L45)

#### 5. Counter token, prompt, compact và kích thước hồ sơ tính trên phạm vi nào?

| Chỉ số | Phạm vi |
|---|---|
| Agent tokens only | Cộng token ước lượng của tin nhắn người dùng và phản hồi mới đúng một lần ở mỗi lượt. Tính cả thread học và thread recall. |
| Prompt tokens processed | Cộng token ước lượng của ngữ cảnh ở từng lượt, gồm lịch sử hoặc tin nhắn gần nhất, bản tóm tắt và hồ sơ khi có. Tin nhắn hiện tại được tính đúng một lần. Tính cả thread học và thread recall. |
| Compactions | Cộng số lần nén trên tất cả thread học và thread recall. |
| Memory growth (bytes) | Tổng kích thước hồ sơ của mọi user cuối suite trừ tổng kích thước đầu suite. Baseline tăng 0 byte vì dùng RAM. |

[Runner CP4](../../lab/src/benchmark.py#L64)

#### 6. State được cách ly thế nào và hai lần chạy có lặp lại không?

Mỗi suite khởi tạo agent và thư mục state mới. Hai agent nhận các hội thoại theo cùng thứ tự. Ngay sau mỗi hội thoại, runner hỏi từng câu recall trên một thread mới, còn Advanced giữ hồ sơ xuyên suốt suite. Hai lần chạy độc lập cho output khớp từng byte với log nộp. [Cách ly state](../../lab/src/benchmark.py#L261) · [Runner CP4](../../lab/src/benchmark.py#L64)

## Phân tích và test CP5

#### 1. Vì sao Advanced nhớ được sau khi tạo instance mới?

Instance mới đọc `User.md` theo cùng user ID và thư mục state. Trong test, Baseline trả được “Hải Yến” và “Tuy Hòa” ở thread đã học rồi quên ở thread mới. Advanced trả được cả hai fact ở thread mới sau khi khởi tạo lại. [Test recall sau restart](../../lab/tests/student/test_agents.py#L71)

#### 2. Vì sao Advanced có thể tốn nhiều prompt token hơn khi hội thoại ngắn?

Advanced đưa hồ sơ vào ngữ cảnh mỗi lượt. Ở Standard, cả hai agent đều có 0 lần nén, nên Advanced xử lý thêm **8.586 token ngữ cảnh** (20.819 so với 12.233).

#### 3. Khi thread dài, compact thay đổi prompt load thế nào

Advanced thay phần lịch sử cũ bằng bản tóm tắt và giữ các tin nhắn gần nhất. Ở Stress, 8 lần nén giúp giảm từ **21.596 xuống 8.809 token ngữ cảnh**, giảm **59,2%**. Tổng `Agent tokens only` vẫn gần nhau vì chỉ đếm tin nhắn và phản hồi mới ở mỗi lượt. [Log benchmark](../../lab/results/benchmark.txt)

#### 4. Hồ sơ tăng bao nhiêu và do đâu

Advanced tăng **437 byte** ở Standard và **467 byte** ở Stress. Cập nhật theo trường chỉ lưu giá trị hiện hành, nên nhắc lại cùng fact không tạo thêm một mục. Fact dài hơn và số user lớn hơn có thể làm tổng kích thước hồ sơ tăng.

#### 5. Fact sai, bản tóm tắt và phép so khớp chuỗi có giới hạn gì?

- **Fact lưu sai** có thể xuất hiện ở nhiều thread vì Advanced đọc lại hồ sơ trên đĩa.
- **Bản tóm tắt** giữ một phần thông tin từ lịch sử cũ nên có thể bỏ mất điều kiện hoặc chi tiết cần để diễn giải đúng.
- **So khớp chuỗi** có thể cho điểm khi câu trả lời chứa đúng từ nhưng sai ý, hoặc bỏ sót cách diễn đạt đồng nghĩa. Kết quả Advanced khớp **17/17 câu recall** áp dụng cho hai bộ dữ liệu của đề.

#### 6. Bốn test cá nhân

| Test cá nhân gốc | Hành vi được kiểm |
|---|---|
| `test_user_markdown_read_write_edit` | Tạo, đọc, edit một lần, không sửa khi thiếu chuỗi, kiểm byte UTF‑8 và tách user ID khác hoa/thường. |
| `test_compact_trigger` | Nén nhiều lần, giữ tên Hải Yến trong summary, giữ đúng hai message recent và cách ly thread. |
| `test_cross_session_recall` | Baseline nhớ trong cùng thread. Advanced nhớ tên và nơi ở sau restart qua hồ sơ. |
| `test_compact_reduces_prompt_load_on_long_thread` | Dùng 20 lượt về xưởng gốm để kiểm Advanced thực sự compact và xử lý ít prompt token hơn Baseline. |

#### 7. Ca ngoài dataset

- **Đính chính và tách người dùng.** Hai user dùng cùng ID thread. Một người chuyển từ Tuy Hòa đến Tam Kỳ. Sau khi thêm địa điểm đi họp, câu đùa về nghề và một câu hỏi chứa nơi ở cũ, phản hồi vẫn có “Tam Kỳ” và “kỹ thuật viên gốm”. Test cũng kiểm phản hồi loại các giá trị cũ, nhiễu và fact của người kia. [Test correction và cách ly](../../lab/tests/student/test_agents.py#L104)
- **Cách diễn đạt nơi ở.** Hai user mới học lần lượt “Mình sống ở Sa Đéc.” và “Mình sống tại Sa Đéc.”. Cùng câu hỏi “Mình sống ở đâu?” sau khi tạo lại Advanced chỉ tìm được “Sa Đéc” ở trường hợp “sống ở”. Mẫu trích fact hiện bỏ sót “sống tại”. [Mẫu trích nơi ở](../../lab/src/memory_store.py#L100)

#### 8. Lỗi được phát hiện

| Bước | Kết quả |
|---|---|
| Phát hiện | Lần chạy CP3 đầu tiên fail 1/6 test. Câu “Tên mình và nơi mình đang sống là gì?” chỉ trả tên và thiếu nơi ở. |
| Sửa | Bổ sung mẫu “nơi mình đang sống” cho bộ định tuyến câu hỏi, bên cạnh “nơi ở” và “ở đâu”. Codex hỗ trợ chẩn đoán và sửa. |
| Kiểm lại | CP3 đạt **6/6 test**. Commit dùng để nộp đạt **27/27 autograder**, **15/15 test trong bộ cá nhân** và **62/62 toàn bộ**. FROZEN khớp **39/39**. |

[Test CP3](../../lab/tests/autograder/test_lab.py#L106) · [Log autograder](../../lab/results/pytest-core.txt) · [Log test cá nhân](../../lab/results/pytest-student.txt)

## Bonus và tự đánh giá

#### 1. Các bonus đã làm

| Bonus | Tính năng và đối chứng | Lợi ích và rủi ro |
|---|---|---|
| B1 — Confidence | “Có lẽ mình thích uống trà ô long” có độ tin cậy 0,45. Với ngưỡng 0,3, agent ghi hồ sơ và nhớ sau restart. Với ngưỡng 0,7, câu dè dặt bị bỏ qua còn câu khẳng định trực tiếp vẫn được lưu và nhớ. | Ngưỡng cao giảm nguy cơ lưu phỏng đoán. Nó cũng có thể bỏ sót fact đúng khi user diễn đạt dè dặt. |
| B2 — Decay | Test hỏi lại trên thread mới sau khi tạo lại agent. Tắt decay thì fact được nhớ ở tuổi bốn lượt. Với TTL ba lượt, fact ở tuổi bốn bị loại. Nếu xác nhận lại trước hạn, tuổi fact tại lúc hỏi là hai lượt và agent vẫn nhớ. | Decay giúp bỏ sở thích lâu chưa được xác nhận và có thể xóa cả sở thích còn đúng. |
| B3 — OpenAI | Tôi chạy `gpt-4.1-mini-2025-04-14` với cùng lượt học và câu recall giả lập cho mỗi agent. B3 dùng cấu hình provider và state riêng. Trong cả offline và live, Baseline báo chưa có thông tin và Advanced trả đúng “trà hoa đậu biếc”. | Ca live kiểm chứng hồ sơ hỗ trợ recall khi dùng model thật. Kết quả còn phụ thuộc quyền truy cập model và ngữ cảnh đưa vào. |

[Log B1/B2](../../lab/results/bonus-offline.txt) · [Logic cập nhật tuổi preference](../../lab/src/agent_advanced.py#L193) · [Run B3](../../lab/src/benchmark.py#L143) · [Log B3 đã lọc thông tin xác thực](../../lab/results/bonus-live.txt)

#### 2. Kết quả live và chi phí B3

| Agent | Recall offline | Recall live | Lượt gọi live | Input token live | Output token live |
|---|---:|---:|---:|---:|---:|
| Baseline | 0,0 | 0,0 | 2 | 111 | 50 |
| Advanced | 1,0 | 1,0 | 2 | 257 | 40 |
| Tổng lượt live và usage | | | 4 | 368 | 90 |

Advanced gửi thêm 146 input token vì ngữ cảnh có hồ sơ. Theo giá Standard tra cứu ngày **02/12/2026**, chi phí ước tính cho bốn lượt thành công là `(368 × 0,40 + 90 × 1,60) / 1.000.000 = 0,0002912 USD`. Phép tính dùng đơn giá input không cache và usage trong log. [Giá GPT‑4.1 mini](https://developers.openai.com/api/docs/models/gpt-4.1-mini)

#### 3. Phần nào chưa được kiểm chứng

B3 chỉ đo một câu recall cho mỗi agent. Chưa đo độ ổn định khi đổi câu hỏi, độ trễ live hoặc số tiền trên hóa đơn thực. OpenAI dự kiến ngừng snapshot đã dùng ngày **14/01/2027**. Phần core chạy offline với fixture chặn mạng. [Lịch ngừng model](https://developers.openai.com/api/docs/deprecations)

#### 4. Tự chấm phần bắt buộc C1–C10

Điểm dưới đây là mức tự chấm theo rubric và các bằng chứng kỹ thuật.

| Mục | Điểm dự kiến | Bằng chứng |
|---|---:|---|
| C1 | 5/5 | Estimator dùng chung và ca input rỗng. |
| C2 | 10/10 | CRUD, edit một lần, kiểm đường dẫn và tách user. |
| C3 | 15/15 | Test giữ recent, lặp compact, kiểm giảm prompt ở Stress. |
| C4 | 10/10 | Test nhớ theo thread và kiểm hai counter. |
| C5 | 15/15 | Hồ sơ bền vững, test restart, prompt có profile, summary và recent. |
| C6 | 10/10 | Test đính chính, nhiễu và user trùng tên thread. |
| C7 | 10/10 | Hai bảng, sáu chỉ số và công thức chấm. |
| C8 | 10/10 | State sạch, hỏi recall ngay và test spy đối chiếu giao thức. |
| C9 | 5/5 | Bốn test trong scaffold có assertion kiểm hành vi. Bộ test có thêm ca ngoài dataset. |
| C10 | 10/10 | Báo cáo, SHA code, mô tả trade-off và log. |
| **Bắt buộc** | **100/100** | |

#### 5. Tự chấm phần bonus B1–B3

| Mục | Điểm dự kiến | Bằng chứng |
|---|---:|---|
| B1 | 3/3 | So hai ngưỡng và câu khẳng định đối chứng. |
| B2 | 3/3 | So tắt decay, quá hạn và xác nhận lại. |
| B3 | 4/4 | Log live thật, đối chiếu offline/live và usage. |
| **Bonus** | **10/10** | |

## AI, tài liệu tham khảo và khó khăn

#### 1. Dùng AI

Dùng **OpenAI Codex** để hỗ trợ đối chiếu log và soạn báo cáo. Tôi tự commit phiên bản code đã chọn và trực tiếp chạy benchmark B3 bằng API key của project. [Quy định sử dụng AI](../../docs/RULES.md)

#### 2. Kết quả được kiểm chứng bằng cách nào

Bản kiểm offline dùng cùng commit, kiểm FROZEN, chạy autograder và test cá nhân, rồi đối chiếu hai lần chạy benchmark. Với B3, tôi kiểm model provider trả về và kết quả recall của hai agent trong output. Số liệu trong báo cáo lấy từ các log thực tế. [Log benchmark](../../lab/results/benchmark.txt) · [Log B3](../../lab/results/bonus-live.txt)

#### 3. Khó khăn

Lần chạy live bằng alias `gpt-4.1-mini` báo lỗi không tìm thấy model hoặc endpoint. Tôi giữ mốc code `783fb8a`, chọn snapshot `gpt-4.1-mini-2025-04-14` qua cấu hình và lần chạy lại hoàn thành với mã thoát 0. Tên snapshot do provider trả về khớp với tên đã chọn. [Log B3 thành công](../../lab/results/bonus-live.txt)

#### 4. Giải thích quyết định thiết kế

- Chọn lưu fact hiện hành vào `User.md` để nhớ qua lần khởi tạo mới. Mỗi lượt dùng hồ sơ cần thêm token ngữ cảnh.
- Chọn nén lịch sử cũ và giữ nguyên tin nhắn gần nhất. Cách này giảm prompt load khi thread dài, với đánh đổi là bản tóm tắt có thể mất chi tiết.

#### 5. Nguồn tham khảo

- Yêu cầu CP1–CP5, cách đo và checklist nộp bài. [Checkpoint](../../docs/CHECKPOINTS.md) · [Hợp đồng phép đo](../../docs/contracts.md) · [Hướng dẫn nộp](../../docs/SUBMISSION.md)
- Snapshot và đơn giá dùng để ước tính chi phí B3. [Tài liệu model OpenAI](https://developers.openai.com/api/docs/models/gpt-4.1-mini)

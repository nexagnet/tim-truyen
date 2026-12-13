# CI/CD và phát hành

## Tóm tắt

```
push/merge vào master
   └─ "Verify and build" (ci-cd.yml): test + coverage ≥80%, ruff, pip-audit, build image và chạy thử web/worker
         └─ xanh → "Deploy production" (deploy.yml) tự chạy
               ├─ Render (tim-truyen.win, bản đang chạy thật)   khi ENABLE_RENDER_CD=true
               │     sao lưu Neon → deploy đúng commit → chờ web báo commit mới → kiểm tra công khai → tự quay về nếu hỏng
               └─ Oracle VM (đường tự host, chưa dựng)          khi ENABLE_ORACLE_CD=true và ENABLE_GHCR_PUBLISH=true
```

Chưa bật biến nào thì workflow deploy chỉ chọn release rồi dừng: merge PR này **không** tự deploy gì.

## Pipeline kiểm tra (`ci-cd.yml`)

Chạy cho PR/push `main`/`master` và thủ công:

1. Python3.12 + Node22, cài dependencies từ lock có hash, build CSS/JS cục bộ.
2. Ruff kiểm tra lỗi cú pháp/undefined names; pytest unit/integration với DB tạm và credentials giả; **coverage ứng dụng tối thiểu80%**. Không lấy DeepSeek secret production vào test.
3. `pip-audit` kiểm tra dependency runtime. Lỗi audit/test làm dừng phát hành; không dùng `continue-on-error`.
4. Build image thật (mang `RELEASE_SHA` = commit), chạy container web/worker với volume rỗng riêng, kiểm tra readiness, `/health/live` báo đúng commit, admin không public, uid không root, `.env` không trong image, heartbeat và restart worker.
5. Publish GHCR chỉ khi push lên **nhánh mặc định** (master), không phải PR, và repository variable `ENABLE_GHCR_PUBLISH=true`. Image mang **full commit SHA**, AMD64/ARM64; không publish `latest`. (Trước đây điều kiện ghi cứng `main` nên publish không bao giờ chạy trên repo này.)

## Tự động deploy (`deploy.yml`)

**Khi nào chạy.** Khi lượt "Verify and build" của một **push** vào nhánh mặc định kết thúc **thành công**. Lượt chạy của PR, của fork, lượt đỏ hoặc bị huỷ không deploy. Nếu master đã có commit mới hơn, commit cũ bị bỏ qua (lượt CI của commit mới sẽ tự deploy). Mỗi lúc chỉ một lượt deploy (`concurrency: production-deploy`, không huỷ lượt đang chạy dở). Nếu master có commit mới mà CI đỏ, không có gì được deploy cho tới khi sửa xanh.

**Render (production hiện tại).** Job `render`, environment `render-production`:

1. Đọc commit đang chạy qua `https://tim-truyen.win/health/live` (trường `release`; Render tự đặt `RENDER_GIT_COMMIT`). Lần đầu đọc có thể đánh thức dịch vụ free đang ngủ.
2. Nếu so với bản đang chạy chỉ đổi `docs/`, `tests/`, `.github/`, `edge/`, `.agents/` hoặc file `.md` ở gốc repo thì không deploy (không tốn phút build của Render). Chạy tay với `force` để ép.
3. **Sao lưu Neon**: tạo nhánh `predeploy-YYYYMMDD-HHMMSS-<sha12>` từ nhánh mặc định của project, không gắn compute (không tốn giờ tính toán). Chỉ giữ `NEON_BACKUP_KEEP` (mặc định 3) nhánh loại này; script chỉ xoá nhánh do chính nó đặt tên, không bao giờ đụng nhánh chính, nhánh protected hay nhánh tạo tay như `truoc-deploy-pr9-2026-12-13`. Gói Neon Free giới hạn 10 nhánh/project.
4. Gọi Render deploy hook với `ref=<sha>` để Render build **đúng commit đã qua CI**.
5. Chờ tới khi `/health/live` báo commit mới (mặc định tối đa 25 phút). Có `RENDER_API_KEY` thì thấy ngay khi Render báo build/deploy lỗi. Render chỉ chuyển lưu lượng sang bản mới khi bản mới qua health check, nên bản hỏng lúc khởi động (kể cả migration lỗi) **không** thay bản cũ.
6. Kiểm tra công khai: `/health/ready` trả `ready` (đọc được DB), trang chủ 200, `/admin` không mở cho khách.
7. Kiểm tra hỏng sau khi bản mới đã lên: có `RENDER_API_KEY` thì gọi Render rollback về deploy trước đó và chờ web báo lại commit cũ; không có thì job đỏ kèm hướng dẫn rollback trong bản tóm tắt.

Migration chạy lúc ứng dụng khởi động (`init_db`) và chỉ thêm cột/bảng, nên bản cũ vẫn chạy được trên schema mới khi quay về. Không có bước nào tự hạ schema hay tự khôi phục DB.

**Khôi phục dữ liệu từ nhánh sao lưu** (chỉ khi dữ liệu hỏng, không phải khi code hỏng): trong Neon Console, mở nhánh `predeploy-…` của lần deploy đó, thêm compute cho nó và kiểm tra dữ liệu; rồi hoặc trỏ `DATABASE_URL` của Render và PC sang nhánh đó, hoặc dùng tính năng *Restore* của Neon để đưa nhánh chính về trạng thái của nhánh sao lưu. Mất mọi ghi sau thời điểm sao lưu (bình luận, tài khoản, chương PC nạp), nên chỉ làm khi chủ hệ thống đồng ý. Sao lưu `pg_dump` ra ngoài Neon vẫn là việc riêng, xem [BACKUP.md](BACKUP.md).

**Oracle (đường tự host).** Job `oracle` gọi lại `deploy-oracle.yml` với commit vừa qua CI. Máy chủ tự pull image GHCR, snapshot SQLite trước migration, chờ healthcheck, dừng worker nếu hỏng (`scripts/deploy_oracle.sh`). Đặt `ORACLE_PUBLIC_URL` để workflow kiểm tra thêm web công khai báo đúng commit. Cần `ENABLE_GHCR_PUBLISH=true` vì máy chủ kéo image đã publish.

**Ngoài phạm vi CD.** Máy PC nạp/dịch chạy `docker compose` từ bản clone trên máy: sau khi deploy, cập nhật bằng `git pull` rồi `docker compose build && docker compose up -d` (template nằm trong image). Cloudflare Worker (`edge/`) và trang tĩnh xuất sẵn vẫn deploy bằng tay theo [CLOUDFLARE.md](CLOUDFLARE.md).

### Deploy tay (đường dự phòng)

- **Render, chọn commit**: Actions → *Deploy production* → *Run workflow*, nhập full SHA của một commit trên master có CI xanh (để trống = commit mới nhất). Dùng để deploy lại hoặc quay về bản cũ có kiểm soát (vẫn sao lưu Neon và kiểm tra công khai). Workflow từ chối commit không nằm trên master hoặc chưa có CI xanh.
- **Render, không qua GitHub**: Render Dashboard → service → *Manual Deploy* hoặc *Rollback* ở deploy trước. Rollback trên Dashboard tự tắt Auto-Deploy của Render, việc này không ảnh hưởng CD vì CD gọi deploy hook.
- **Oracle**: Actions → *Deploy approved Oracle release* → nhập SHA; hoặc trên VM `bash scripts/deploy_oracle.sh ghcr.io/OWNER/REPO:SHA` (xem [DEPLOYMENT.md](DEPLOYMENT.md)).

### Bật CD: việc chủ repo làm (phiên tự động không làm được)

Render:

1. **Render → service → Settings → Build & Deploy → Auto-Deploy = Off.** Nếu để *On Commit*, Render deploy ngay khi có commit, trước CI và trước bản sao lưu. Workflow phát hiện trường hợp này (web đã chạy commit trước khi gọi hook) và ghi cảnh báo. Nếu service được quản lý bằng Blueprint, thêm `autoDeployTrigger: off` vào `render.yaml` thay cho bước trên (repo không tự ghi vì chưa rõ service có dùng Blueprint không).
2. Render → service → Settings → *Deploy Hook* → chép URL.
3. GitHub → Settings → Environments → **New environment** `render-production`. Deployment branches: chỉ `master`. Muốn người duyệt mỗi lần deploy thì thêm *Required reviewers*; để trống là tự động hoàn toàn.
4. Trong environment đó, thêm **secrets**:
   - `RENDER_DEPLOY_HOOK_URL`: URL hook ở bước 2 (là mật khẩu, lộ thì *Regenerate hook*).
   - `NEON_API_KEY`: Neon Console → Account settings → API keys (hoặc khoá của organization/project).
   - Tuỳ chọn `RENDER_API_KEY`: Render → Account Settings → API Keys, chỉ quyền **Deploys: Run** nếu được chọn. Có khoá này thì thấy lỗi build ngay và tự rollback.
5. Thêm **variables** (repository hoặc environment):
   - `NEON_PROJECT_ID`: mã project Neon (Neon Console → Settings → General).
   - `RENDER_SERVICE_ID` (đi cùng `RENDER_API_KEY`): dạng `srv-…`, có trong URL dashboard của service.
   - Tuỳ chọn: `PRODUCTION_URL` (mặc định `https://tim-truyen.win`; nếu Cloudflare chặn máy GitHub Actions thì đặt địa chỉ `https://….onrender.com`), `NEON_BACKUP_KEEP` (mặc định 3), `RENDER_DEPLOY_TIMEOUT_MINUTES` (mặc định 25), `NEON_PREDEPLOY_BACKUP=off` để bỏ sao lưu (không khuyến nghị).
6. Cuối cùng thêm repository variable **`ENABLE_RENDER_CD=true`**. Muốn tạm dừng CD: đổi thành `false`.
7. Nên bật **branch protection** cho `master` (Settings → Branches/Rulesets): bắt buộc PR, bắt buộc check `test` và `container-smoke` xanh, cấm force-push. Như vậy chỉ code đã review và xanh mới tới được bước deploy.

Thử lần đầu: sau khi làm các bước trên, chạy tay *Deploy production* (để trống SHA). Lần đầu chưa có trường `release` trên web nên workflow luôn deploy.

Oracle (chỉ khi đã dựng VM theo [ORACLE_ALWAYS_FREE.md](ORACLE_ALWAYS_FREE.md)): `ENABLE_GHCR_PUBLISH=true`, environment `oracle-production` với 4 secret SSH ở bảng dưới, rồi `ENABLE_ORACLE_CD=true`; tuỳ chọn `ORACLE_PUBLIC_URL`.

## Dependencies

`requirements.in`: dependencies runtime. `requirements-dev.in`: test/lint/audit/browser; Docker chỉ cài runtime. Lock bao gồm transitive pins + hash, giải cho Python3.12 đa nền tảng:

```bash
uv pip compile requirements.in --python-version 3.12 --universal --generate-hashes --output-file requirements.txt
uv pip compile requirements-dev.in --python-version 3.12 --universal --generate-hashes --output-file requirements-dev.txt
python -m pip install --require-hashes -r requirements-dev.txt
npm ci --ignore-scripts
npm run build
python -m pytest tests --cov=app --cov-report=term-missing --cov-fail-under=80
python -m ruff check --select E9,F63,F7,F82 app scripts tests
python -m pip_audit -r requirements.txt --disable-pip
```

Commit cả `.in` và lock, review thay đổi dependency. Base images và Actions còn dùng version tag; cần kiểm thử cập nhật và ghim digest theo chính sách release nếu yêu cầu tái tạo từng byte. Không đánh đồng lock dependency với image bất biến hoàn toàn.

## Bật phát hành GHCR

Thiết lập branch protection yêu cầu test/container-smoke, review trước merge. Bật variable `ENABLE_GHCR_PUBLISH=true` chỉ khi chủ repo cho phép publish. `GITHUB_TOKEN` có quyền packages:write chỉ ở publish job.

GHCR private cần login trên VM bằng credential chỉ có quyền đọc package; không gửi secret vào lệnh shell/history. Public image chỉ bật sau khi kiểm tra không có secrets hoặc dữ liệu. Artifact runtime chỉ copy `app` và backup script từ allowlist; `.env`, `data`, `.oci`, docs và Git không được gửi vào build context.

## Deploy Oracle có phê duyệt

`.github/workflows/deploy-oracle.yml` chạy tay (`workflow_dispatch`) hoặc được `deploy.yml` gọi (`workflow_call`), chỉ từ nhánh mặc định, input full SHA của image đã kiểm thử/publish. Tạo GitHub environment **oracle-production**; muốn duyệt từng lần thì cấu hình required reviewers, deployment branch `master`, không cho tự approve nếu gói GitHub hỗ trợ. [GitHub deployment reviews](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/review-deployments).

Nếu tài khoản/repo không hỗ trợ environment protection, giữ workflow chưa cấu hình secrets và chạy script thủ công trên VM sau phê duyệt. File YAML không thể tự bắt buộc reviewer trong repository settings.

Secrets đặt trong environment:

| Tên | Giá trị |
|---|---|
| ORACLE_SSH_HOST | Hostname/IPv4 VM |
| ORACLE_SSH_USER | Tài khoản deploy đã giới hạn |
| ORACLE_SSH_KEY | SSH private key dành riêng cho deploy |
| ORACLE_SSH_KNOWN_HOSTS | Host key đã xác minh qua Console/kênh tin cậy |

Không dùng `StrictHostKeyChecking=no`, không tin `ssh-keyscan` vừa lấy qua cùng đường mạng mà chưa xác minh fingerprint. Không lưu OCI login token hoặc DeepSeek key trong các secrets này. Worker đọc DeepSeek key từ `.env` riêng trên VM.

Workflow dùng SSH đến `/opt/truyen/scripts/deploy_oracle.sh`; bản script/config trên host phải được cập nhật từ release đã review trước. Host tự pull image, snapshot DB, đợi healthcheck. Workflow không tự đăng nhập OCI/tạo VM/sửa DNS. Tài khoản deploy có Docker quyền tương đương root nên dùng SSH key riêng, hạn chế IP hoặc bastion nếu có; runner hosted không có IP cố định thì cân nhắc self-hosted runner trên mạng quản trị thay vì mở SSH rộng.

## Release gate

Workflow tự chặn deploy khi CI chưa xanh. Ngoài ra không bật CD/không deploy tay nếu chưa diễn tập khôi phục (Neon branch hoặc snapshot SQLite), credentials chưa xoay sau nghi lộ, hoặc quota/chi phí (Render, Neon, Oracle) chưa xác nhận. Rollback quy trình trong [Deployment](DEPLOYMENT.md): không tự downgrade schema; script dừng worker khi health thất bại và giữ snapshot. Sau deploy kiểm tra HTTPS, login, read/download và heartbeat; job dịch thật cần ngân sách được cho phép.

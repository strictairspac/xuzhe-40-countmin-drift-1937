# 珀陶棋社·棋具借还归因码高频复核

基础设施 / 数据库 · Count-Min Sketch 分柜并表与高频增量复核 · 小型纯后端服务

珀陶棋社 5 人器材组在周赛后核对围棋和象棋设备借还的异常归因码。各借还柜当班记录缺子、错盒和棋钟电量等归因码。旧表格需要逐柜合并，容易重复导入一张单、把碰撞后的粗略频次当作真实数量，或把原本就常见的归因误判为新突增。

## 模块

1. 分柜借还归因流水
2. 窗口草图构建与并表
3. 高频候选与碰撞复核
4. 器材维护交接单
5. 到期凭单清理

## 核心机制

每柜按 BLAKE2s 固定种子构建正计数 Count-Min 草图，MySQL 按同窗口和桶号逐格求和。对已知归因码取各行最小计数，高频入选使用本期的上界，精确核对当前数量和相比基线的整数增量。再与独立 SQL 全量结果核对可交接项，无遗漏才导出。

每批最多 12 个柜台窗口和 64 项归因码，原始输入和结果由普通业务表留存。草图桶及凭单对照表在运行连接内隔离。仅接受正权重，两个窗口的持续时间由上游统一。当前报告按件数增量判定，没有归一化为借还率。

## 月底凭单清理

保存批次时即按柜台、窗口和归因码冻结一份合计台账（`batch_aggregates`）。批次创建满 `RECEIPT_RETENTION_MS`（默认 30 天）后到期，管理员可调用 `POST /api/retention/purge` 清理单个批次或全部到期批次：

- 清理前先在行锁事务内把冻结台账与当前流水逐格对账。有出入的批次返回 `status=retained` 与 `conflict=reconciliation_mismatch`，原凭单原样保留。
- 对账一致才把原始凭单压缩成按柜台窗口的归因码合计（`compacted: true`），并在同一事务写入清理记录与审计事件。清理后不再保留原凭单。
- 压缩前后的合计完全一致，旧批次仍可用新的件数与增量门槛重查：在 `POST /api/runs` 里传 `minimum_count`、`minimum_increase` 即可覆盖快照内的门槛，复核报出的归因码和精确件数与清理前按同样门槛查得的一致。
- 清理与复核并发时，复核在临时表内一次性读全基准和本期流水，不受清理事务影响。
- 清理按批次主键行锁并以 `batch_purges` 标记幂等：中断后重试返回 `status=already_compacted`，不会重复扣除或累计件数。旧交接结果保存在 `run_evidence`，清理从不改写，照常可查可导出。

`GET /api/retention` 列出已到期待清理的批次（仅管理员）。

## 启动

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18279`。直接后端端口为 `19279`，数据库端口为 `17779`。
查看 `/health`、`/api/profile` 和 `/openapi.json`。各端口默认仅监听本地回环地址。

| 服务 | 职责 |
|---|---|
| gateway | NGINX API 反向代理 |
| backend | Python 3.11、FastAPI、Pydantic、SQLAlchemy |
| worker | SQL 持久队列、业务执行和运行证据 |
| db | MySQL 8.0 / 输入、任务、证据和审计 |
| redis | Worker 心跳与依赖健康 |

## 演示权限

三个账户共用本地演示密码 `Xuzhe-lab-2026`。关闭 `SEED_DEMO` 后启动时跳过演示种子。
如需接入其他客户端，使用实际配置覆盖示例签名密钥及数据库口令。

| 账户 | 能力 |
|---|---|
| `viewer@demo.local` | 读取输入、任务和下载已完成证据 |
| `operator@demo.local` | 读取并提交输入和执行任务 |
| `admin@demo.local` | 以上权限及读取审计记录、执行月底凭单清理 |

## 业务交班剧本

1. 访问 `http://127.0.0.1:18279/health`，确认数据库与 worker 就绪。
2. POST `/api/auth/login` 取得操作员 JWT。随后的鉴权请求使用 `Authorization: Bearer <access_token>`。
3. GET `/api/batches` 获取交班样本 ID，再 GET `/api/batches/{id}` 读取输入和校验和。
4. POST `/api/batches` 保存这次交班快照，请求示例如下。
5. POST `/api/runs` 携带 `{"input_id":"<新批次 ID>"}` 创建后台执行。
6. GET `/api/runs/{id}` 直到状态为 `succeeded`。分柜汇总当前 27 条和基准 13 条，复查 MISSING-STONE 从 4 升到 13、碰撞提名 LOOSE-LID 的真实计数仅为 2。
7. GET `/api/runs/{id}/export` 下载 JSON。管理员可以从 `/api/audit` 查到创建、排队和完成记录。
8. 月底清理：管理员 POST `/api/retention/purge` 携带 `{"input_id":"<到期批次 ID>"}`（或 `{"all_expired":true}`）。清理后用同一 `minimum_count`/`minimum_increase` 重新提交运行，交接项的归因码与精确件数应与清理前一致。

```json
{
  "label": "交班验证",
  "data": {
    "width": 2,
    "depth": 1,
    "hash_seed": 77,
    "minimum_count": 10,
    "minimum_increase": 4,
    "cohorts": [
      {
        "period": "baseline",
        "desk": "EAST",
        "receipts": [
          {
            "receipt_id": "B-01",
            "reason": "MISSING-STONE",
            "quantity": 4
          },
          {
            "receipt_id": "B-02",
            "reason": "MIXED-BOX",
            "quantity": 9
          }
        ]
      },
      {
        "period": "current",
        "desk": "EAST",
        "receipts": [
          {
            "receipt_id": "C-01",
            "reason": "MISSING-STONE",
            "quantity": 7
          },
          {
            "receipt_id": "C-02",
            "reason": "LOOSE-LID",
            "quantity": 2
          },
          {
            "receipt_id": "C-03",
            "reason": "MIXED-BOX",
            "quantity": 10
          }
        ]
      },
      {
        "period": "current",
        "desk": "WEST",
        "receipts": [
          {
            "receipt_id": "C-04",
            "reason": "MISSING-STONE",
            "quantity": 6
          },
          {
            "receipt_id": "C-05",
            "reason": "CRACKED-BOARD",
            "quantity": 2
          }
        ]
      }
    ]
  }
}
```

## 目录与配置

- `backend/src/domain/` 包含业务规格、输入、样本和机制实现。
- `backend/src/routes/`、`services/`、`repositories/` 对应接口、执行和存取。
- `backend/src/models.py` 定义用户、批次、任务、运行证据、到期合计台账与清理记录表，以及审计表。
- `backend/src/constants.py` 和 OpenAPI 定义角色与运行状态。任务状态依次为 queued、running、succeeded 或 failed。
- `.env.example` 包含回环端口、数据库驱动、Redis 地址、JWT、seed 与凭单保留期配置。
- 开发时可以用 `docker compose up -d --build backend worker` 单独迭代 Python 服务。BI 或其他下游可读取导出的 JSON。
- 停止并清除本次演示数据使用 `docker compose down -v --remove-orphans`。

## 许可证

本批项目使用 MIT License，见 LICENSE。

# 弦线剧场·对讲接头台架复检

根据无故障标签的正常台架参考，筛出应重插复测、回查供电或查屏蔽的接头。

## 业务背景

弦线剧场设备轮值组，6 人，负责巡演后 4 线有线对讲接头的回收与下次出库。

返库工程师在台架用固定测试负载记录 4 个通道，人工逐件对照过去的典型读数，取最异常一组安排复测。

- 停用故障样件没有统一标注。
- 各通道单位与尺度差别大，逐项阈值漏掉组合偏离。
- 复测人员需要按屏蔽、接触与供电分台拿件。

- 上游输入为读入相同工作台与负载条件下的正常参考件、独立正常留出件和本批待检件的 CSV。
- 下游交付为交接接头编号、异常程度和复检台架。现场复测仍需确认故障，模型不定位电路根因。

## 算法与数据口径

**RobustScaler + RBF 单类 SVM 与独立留出经验尾阈值**

只在正常参考件上拟合每通道的中位数/IQR 及 RBF 单类边界。独立正常留出组用于从决策函数低尾分位取阈值。待检件分数低于此阈值进入返检，再用相对正常参考的最大绝对稳健偏差分派台架。分数代表正常参考相似程度，通道归因是台架分派线索。参考样本不足、常量通道或缺待检记录时终止。

### 误差表与放行判定

台架误差表按通道给出读数误差范围（`low`/`high` 为向下/向上容差，单位同该通道）。每个读数量测值因此只确定在一个容差盒内，而不是一个点。模型分数在容差盒内的上下界由 RBF 核相对各支持向量的最远/最近距离给出：正权重项取最小核值得下界、取最大核值得上界，负权重项相反。各支持向量的极值点不必重合，因此边界保守但绝不漏判——盒内任一读数组合的真实分数都落在 `[分数下界, 分数上界]` 之间。

放行判定：

- **可放行**：下界不低于返检阈值，即整个误差范围内分数都不低于返检线。
- **返检**：上界仍低于返检阈值，任何读数组合都会触发返检。
- **待复测**：区间跨越返检线，现有读数与误差表不足以证明可放行。

大批量按批次处理，每批限定十秒；某批无法在限时内完成判定的，该批整批标待复测，其余批次照常出结果。签发只接受“可放行”的接头；待复测与返检接头不能签发放行，须标待复测。误差表更新与签发同时提交时，由数据库行锁串行化：签发单固定签发当刻生效的版本，并在交接单中写入该版本与分数界限。结果 CSV 与交接单均带 `score_lower`/`score_upper`/`release_status`，交接单另带 `error_table_version`/`error_table_label`/`score_threshold`。

种子文件名为 `弦线_IC-B26_对讲台架记录.csv`。CSV 按下表顺序提供字段，最多 5,000 行。样本编号在同一数据版本内唯一。服务用规范化行内容的 SHA-256 对导入去重并保留实际计算所用的输入版本。

| 列 | 用途 | 类型 | 范围或选项 |
|---|---|---|---|
| `sample_id` | 台架记录号 | text | 见业务口径 |
| `split` | 用途 | text | `reference`、`validation`、`pending` |
| `batch` | 架位批次 | text | 见业务口径 |
| `contact_milliohm` | 触点电阻 mΩ | number | 0 至 400 |
| `ripple_mv` | 负载纹波 mV | number | 0 至 120 |
| `dropout_ms` | 摇插瞬断 ms | number | 0 至 25 |
| `shield_milliohm` | 屏蔽连续性 mΩ | number | 0 至 600 |

计算参数为 **正常留出低尾百分位**，取值 2 至 25，默认 10。在 `POST /api/runs` 的 JSON 中使用 `parameter` 字段传入。

## 一次当班交接

1. 08:40 返库员交来弦线_IC-B26_对讲台架记录.csv。
2. 08:50 分析员核对 110 条正常参考和 40 条独立留出，并确认 8 件待检接头。
3. 09:05 提交正常低尾百分位 10 的计算单。
4. 09:10 查 IC-P01 的屏蔽偏差和 IC-P03 的触点偏差，IC-P08 分数贴着返检线，等复测。
5. 09:15 下载全部接头评分与分数上下界；复核员只对已证实可放行的接头签发交接，待复测件另行标记。
6. 09:25 台架工程师按已签发接头编号重测并补记实际故障。

## 快速启动

在本项目根目录执行。复制示例环境前先检查是否已有 `.env`。示例中的连接口令供本机演示，部署时为每个项目设置独立的 JWT 密钥和数据库口令。

```sh
test -e .env || cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://127.0.0.1:19459/healthz
```

API 使用 `http://127.0.0.1:19459`，接口定义为 `/openapi.json`。数据库端口为 `127.0.0.1:17959`。Nginx 网关、FastAPI、Python worker、MySQL 8.0 和 Redis 组成完整服务。数据库、队列缓存和 CSV 文件使用各自的命名卷。

| 演示账号 | 权限 |
|---|---|
| `analyst@demo.local` | 读取，导入 CSV，提交计算 |
| `reviewer@demo.local` | 读取，签发或暂缓交接 |
| `viewer@demo.local` | 只读，下载结果和已签发的交接单 |

演示账号共用密码 `Yangfan-demo-2026`。关闭自动初始化可设 `SEED_DEMO=false`，也可以执行上述 seed 命令手动初始化。已有数据和账号保留原有内容。

## API 流程

| 操作 | 接口 | 要点 |
|---|---|---|
| 获取 JWT | `POST /api/auth/login` | JSON 包含 `email` 和 `password`。后续请求传 `Authorization: Bearer <token>` |
| 查看数据 | `GET /api/datasets` | 返回数据版本与校验和。附加 `/{dataset_id}/csv` 下载有效 CSV 样板 |
| 导入数据 | `POST /api/datasets` | JSON 包含 `name` 与完整 CSV 字符串 `csv` |
| 创建计算 | `POST /api/runs` | JSON 包含 `dataset_id`、`label`、`parameter`，返回计算 ID |
| 取结果 | `GET /api/runs/{run_id}` | 等待 `succeeded` 或 `failed`，完成后附加 `/csv` 下载结果 |
| 查业务交接建议 | `GET /api/domain/bench-routing/{run_id}` | 返回返检队列、可放行样本、待复测样本与所用误差表 |
| 按当前误差表复核 | `POST /api/domain/bench-routing/{run_id}/recheck` | 用此刻生效的误差表重算分数上下界与放行判定，供签发前预览 |
| 查看误差表 | `GET /api/error-tables` | 返回当前生效版本与全部历史版本 |
| 更新误差表 | `POST /api/error-tables` | JSON 包含 `label` 与 `tolerances`（按通道的 `low`/`high`），每次生成新版本，仅分析员 |
| 签审 | `POST /api/runs/{run_id}/review` | JSON 包含 `decision`、`samples`、`note`。`approve` 只接受可放行样本，以签发当刻误差表判定 |
| 查看签发记录 | `GET /api/runs/{run_id}/handoff` | 返回固定的误差表版本、阈值与逐样本上下界 |
| 下载交接单 | `GET /api/runs/{run_id}/handoff.csv` | 签发后可下载，含选中样本、误差表版本与分数界限 |
| 查审计 | `GET /api/audit` | 最近 100 条业务变更 |

可用 Python 标准库解析登录返回的 JWT：

```sh
API=http://127.0.0.1:19459
TOKEN=$(curl -fsS "$API/api/auth/login" -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -fsS "$API/api/datasets" -H "Authorization: Bearer $TOKEN"
```

## 开发与运行

- `backend/src/business` 实现本项目的输入、算法和业务交接，主要模块为 `algorithm.py`, `boundary.py`, `demo.py`, `error_tables.py`, `features.py`, `handoff.py`, `profile.py`, `recommendations.py`, `routes.py`, `uncertainty.py`。`uncertainty.py` 负责容差盒、分数上下界与分批限时判定，`error_tables.py` 负责误差表默认值与校验。
- `backend/src/routes`、`controllers`、`services` 处理 HTTP、数据版本、异步执行、签审、导出和审计。
- `backend/src/models`、`schemas` 定义持久化和接口数据。角色 `analyst/reviewer/viewer`、任务状态 `queued/running/succeeded/failed`、决定 `approve/hold` 定义在 `backend/src/constants/workflow.py`，被路由、worker、请求模型和数据模型使用。
- `backend/migrations/bootstrap.py` 初始化数据库表。修改代码后可执行 `docker compose up -d --build --wait` 重新装载。
- 离线自检：`cd backend && PYTHONPATH=. python3 -m unittest discover -s tests -v`，覆盖分数上下界包含性、蒙特卡洛盒内采样、放行三态、分批确定性与超时整批待复测，无需数据库或 Redis。
- 本地开发可以先用 Compose 单独启动 `db` 和 `redis`，再在 `backend` 中按 `requirements.txt` 安装 Python 3.11 依赖。通过 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`JWT_ISSUER` 和可写的 `ARTIFACTS_DIR` 配置进程，运行 `uvicorn src.main:app --port 8000` 与 `python -m src.worker`。开发机的 Redis 可使用本地实例或为容器配置临时回环端口。
- `docker compose down` 停止本项目服务并保留数据卷。需要清空模拟数据时手动执行 `docker compose down -v --remove-orphans`。
- 业务示例均为模拟数据。模型输出供交接与现场复核。项目授权沿用工作区及交付方约定。

[验收记录](../../test-artifacts/yangfan-20-intercom-bench/TESTING.md)

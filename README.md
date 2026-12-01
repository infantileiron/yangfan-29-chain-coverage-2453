# 踏林骑服·自行车链条润滑覆盖抽验

根据相机掩膜覆盖比例，核对历史润滑工艺并生成试润批的盲样抽验卡。

踏林骑服翻新组 · 9 人，负责两种润滑工艺下的租赁车换新链条。清洗员把链条挂入标有批号和序位的挂架。蜡基点涂和油基滴注后，质检员从不同链条各拍一张固定部位的荧光检测图，把有效像素和润滑像素计数导成 CSV。

- 喷头未触发时可能出现完全无覆盖，优质试件也可能达到掩膜的完全覆盖，两端的真实计数需要单列。
- 普通对称核会把临近满覆盖的平滑概率移到 100% 以外，班组因而难以比较润滑工艺的低覆盖尾部。
- 同一链条的重拍容易被误当成多个独立样本，复抽时也容易重复挑到已经拍过的序位。

**上游** 导入固定光照与分割版本下的链条涂层计数、挂架序位、工艺与历史或试润批号。

**下游** 将隔离批、盲抽编号及可签入库的批次交给清洗、质检和备件班。

## 业务接口

| 模块 | 接口 |
|---|---|
| 链条覆盖测次 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 试润批验算 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 抽验决定 | `GET /api/domain/chain-inspection/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 绑批取样卡 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回记录 |

## 模型与输入

**有界 Beta 核密度、端点概率质量和分层盲抽的序贯试润抽验**

按工艺以历史批建模。像素比例精确为 0 和 1 的样本各计独立概率质量，内点 x 用 Beta(1+x/h, 1+(1-x)/h) 核平滑，h 固定为 0.012。每个内点核的积分权重为 1/历史样本总数，用正规化不完全 Beta 函数得到严格低于阈值的历史累计概率。

试润批每条链只计一张图；同一链条的重拍以首份合格测次为准，不重复计入样本。每轮先按批号和序位（`SHA-256(lot_id, chain_no)`）的固定排序，从未测链条中盲抽发卡；卡上测次**收齐后**才判定一次，未收齐则为 `待收卡`，不提前判定。追加数按无放回复抽且剩余低覆盖率至少 20% 时发现至少一条的概率不低于 95% 计算，连续卡片依次消耗同一排列，故重发不换卡、也不会挑到已测序位。

判定不重复使用单轮固定区间。两向误判总风险 10% 平分给隔离与入库（各 5%），Lan-DeMets Pocock 函数 `a(t)=0.05·ln(1+(e−1)t)` 按已测比例 `t=已测/总数` 分配累计风险，单轮只可用相对上一轮信息量的增量；精确 p 值取超几何尾概率（可接受总体 `floor(0.15N)` 条低覆盖链）。各轮增量之和不超过单向 5%、两向合计不超过 10%，与轮次数和判定时点无关。首次写入某测次的判定即为准：重试或并发回传不重复计入测次、不重复消耗风险，也不更改决定。发现完全未覆盖链条立即隔离；全部链条检完则直接按实测比例判断。历史与试润批严格分离，拍摄口径和抽样应保持一致。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 图样编号 | text |
| `lot_id` | 挂架批号 | text |
| `stage` | 批次用途 | 历史 / 试润 |
| `recipe` | 润滑工艺 | 蜡基点涂 / 油基滴注 |
| `lot_size` | 挂架链条总数 | 1–1000 |
| `chain_no` | 链条挂架序位 | 1–1000 |
| `inspected_pixels` | 有效像素计数 | 100–1000000 |
| `lubed_pixels` | 润滑像素计数 | 0–1000000 |

运行参数 `coverage_floor` 默认 0.9，范围 0.75–0.99。单件覆盖严格低于该阈值时计入低覆盖。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19508/healthz
```

API `http://127.0.0.1:19508`，OpenAPI 入口 `/docs`，数据库端口 `18008`（loopback）。
网关、FastAPI、计算 worker、PostgreSQL 16、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19508/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `踏林_双工艺链条润滑抽验_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 08:20 导入踏林_双工艺链条润滑抽验_2026-11-29.csv。
2. 08:35 核实两道工艺各有 4 个历史批，合计 192 条历史图样，另有 4 个独立试润批。
3. 08:45 将覆盖线设为 90%，查看两工艺的端点概率与低覆盖尾部。
4. 09:00 一并核对 TL-PO02 的无润滑样本与 TL-PW04 的低覆盖测次，暂扣两批。
5. 09:10 按盲抽卡从 TL-PO03 的未测挂架序位补取独立链条，收齐整卡后重算，只看一轮。
6. 09:25 复核员勾选并签发 TL-PW01，备件班核对签发状态后办理入库。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- `backend/src/business` 存放数据生成、核心算法和业务交接，`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。

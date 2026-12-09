# 浮尺 · 非遗木偶头部涂层遮色余度测定

竹河木偶工坊的三名技师给补修木偶头做涂层试样。过去卡着灯光看整张脸，容易把左颊一点渗色看成底色不足，也容易忽略不断补涂会顶住有活动间隙的接口。系统接收每个角度和脸区的标定反射值，将整体偏移与局部漏色分开，开回样单，只把合格配方交给头样档案。反射值和厚度是合成演示值。

| 环节 | 工作 |
|---|---|
| 头版与八个分区 | 核对木头或纸胎、接缝余厚及各区目标反射；拒绝错误基材。 |
| 空样校准 | 每班换灯前、后各登记一次空样；沾灰脸区按单区掩膜，偏移取有效空样逐格中位差。 |
| 试样读值 | 登记配方、涂层层数和五角度、八区域矩阵。任务拆出背景和局部漂移。 |
| 回样单 | 整体超界全重涂，局部超界补指定部位。重新扫描后留存原单和子试样。 |
| 留样 | 独立档案员选择通过分解和阈值的涂层试样，每个头版只有一份归档。 |

```sh
cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18483`，FastAPI `19483`，PostgreSQL `17983`。`GET /openapi.json` 提供请求格式；`POST /auth/login` 返回 JWT。viewer、operator、admin 的密码为 `viewer-hexin-demo`、`operator-hexin-demo`、`admin-hexin-demo`。viewer 查档，operator 报送试样和回样，admin 留样和审计。

## 试样日

1. 08:30 领取木胎 `PUPPET-H5`，接缝余厚 0.32 mm，使用每层 0.10 mm 的木底柔光配方。
2. 09:00 从 `puppet-full-scan.csv` 录入满脸 0.49 的数据。相比目标 0.60，偏移约 0.11，发全重涂单。
3. 09:20 将另一试样换到统一 0.59。只在第三个角度的左颊点出现 0.31 的读数，开局部单。
4. 09:45 填错补色部位或改成一层都会被拦。回样单明确左颊，局部修复保持原两层配方。
5. 10:15 回样扫描 `puppet-left-cheek-refinish.csv` 各点为 0.598，记录成一张可独立查阅的新试样。
6. 11:10 留样人核对厚度、分解和回样关联，选择该配方。头版接受唯一的归档。

## 分解与数据口径

扫描固定五个角度，每行按头版的八个区域次序登记。同一班的试样先按该班空样校准：空样分班前（pre）和换灯后（mid）两次读数，有效空样的逐格中位差即该班光影偏移，原始读数保持不改写，回读时再加偏移。空样整区沾灰时只掩掉那一区，用同角度其余区补位；两区以上沾灰的空样不参与。偏差矩阵为目标减（原始读数 + 空样偏移）。稳健 PCA 采用非精确增广拉格朗日乘子，在约束 `D = L + S` 下最小化低秩矩阵核范数和稀疏矩阵 L1 范数，稀疏正则为 `1/√max(行列)`。SVD 的奇异值收缩得到背景，逐点软阈值取得局部偏离。背景用各区低秩均值，局部用该区最大绝对异常。分解相对残差超过 0.0001 或背景超限，全重涂；只有稀疏项超界则按区补色。参数、扫描和空样固定时可重算；同一扫描重试命中同一条记录，重读结果按 `analysis_signature` 判重，未改输入不新增历史版本。已签回样单、子试样和留样档案不再重读，回看保留原单、各版本分析与回样单修订。

API 提供 `GET /head-patterns`、`GET /coating-recipes`、`POST /head-patterns/{id}/samples`、`POST /head-patterns/{id}/samples/batch`、`POST /head-patterns/{id}/blanks`、`GET /head-patterns/{id}/blanks?shift_code=`、`POST /head-patterns/{id}/recalibrate`、`POST /coating-samples/{id}/recalibrate`、`GET /coating-samples/{id}`、`GET /coat-rework/{id}`、`POST /coat-rework/{id}/rescan`、`POST /coating-samples/{id}/select`。角色见 `core/access.py`、`migrations/001_core.sql` 和各路由。基材、样片、回样状态分别见 `migrations/010_puppet_profiles.sql`、`020_sample_cards.sql`、`030_rework_orders.sql`、`050_lighting_calibration.sql` 及领域实现。

五个 Docker 服务为 Nginx API 网关、FastAPI 后端、Python/NumPy worker、PostgreSQL、Redis。领域代码分布在 `backend/domain/`，数据库脚本在 `backend/migrations/`。开发配置见 `.env.example`；机外部署使用独立密钥。重建用 `docker compose up -d --build --wait`，重置本机演示数据用 `docker compose down -v --remove-orphans`。MIT License。

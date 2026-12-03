# CS2 战术分析平台 · Mid-Round

> 把 CS2 比赛 demo 变成**可量化的战术结论**：从原始 `.dem` 解析出结构化数据，做走位/交火热力图、失守区域定位、经济节奏分析，最终产出机器生成的战术画像报告。

**一句话**：给出"这个队伍在 de_ancient 上哪个区域反复先掉人、丢分率多高、经济怎么滚起来的"，而不是只给一张花哨的图。

<p>
  <img src="docs/images/kills-heatmap-ancient.png" width="46%" alt="击杀位置热力图">
  <img src="docs/images/lost-zones-ancient.png" width="46%" alt="首死区域分布">
</p>

<p align="center">
  <img src="docs/images/movement-heatmap-ancient-CT.png" width="55%" alt="CT 走位热力图">
</p>

*左：职业比赛（NaVi vs Falcons · de_ancient · 154 次真人击杀）的击杀位置 KDE 热力图，可见 A 点、中路、B 点三条主要交火轴。
右：同场的首死区域分布，用于定位"最先掉人的危险区"。
下：CT 走位热力图（已剔除冻结时间/买入阶段，避免出生点假热斑）。*

| 项目状态 | |
|---|---|
| 数据规模 | 4 场对局· 76 个回合 · **10.4 万帧**快照 · 549 次击杀 |
| 结构化产物 | 每场 11 张 Parquet 表（解析 10 张 + 经济分类 1 张） |
| 测试 | **72 个测试用例**（pytest） |
| 代码规模 | `src/` 1954 行 · `tests/` 1129 行 · 18 次提交 |

---

## 目录

- [为什么做这个](#为什么做这个)
- [核心结果](#核心结果)
- [已实现 / 计划中](#已实现--计划中)
- [系统架构](#系统架构)
- [快速开始](#快速开始)
- [关键设计决策](#关键设计决策)
- [评估方式](#评估方式)
- [已知局限](#已知局限)
- [目录结构](#目录结构)
- [路线图](#路线图)

---

## 为什么做这个

现有的 CS2 分析工具（Leetify / Scope.gg）以**描述性统计**为主——告诉你"你的评分是多少"。但玩家真正想知道的是**归因**：我在哪个位置反复死？这个位置在我这个经济状态下还值得守吗？

这类问题本质上是**时空数据挖掘**问题，而 demo 恰好提供了高质量的时空序列数据（每秒 10 人 × 坐标/朝向/装备/生命值）。所以这个项目做了两件事：

1. **把模糊经验变成可量化指标**——"我总觉得守 B 老丢人" → "B 通道 (3,2) 区域首死 2 次，丢分率 100%"
2. **把结构化分析交回给模型**——数值 → 自然语言战术报告

顺带，这也是一条完整的**数据工程 → 特征工程 → 建模 → 大模型落地**的实践链路。

---

## 核心结果

### 示例 1：失守区域定位

`natus-vincere-vs-falcons · de_ancient · 24 回合`，12×12 网格：

| 区域网格 | 首死数 | 丢分/首死 | 丢分率 | CT 首死 | T 首死 |
|---|---|---|---|---|---|
| (3,2) | 2 | 2/2 | **100%** | 0 | 2 |
| (5,4) | 2 | 2/2 | **100%** | 2 | 0 |
| (6,5) | 2 | 2/2 | **100%** | 2 | 0 |
| (5,5) | 2 | 1/2 | 50% | 2 | 0 |
| (7,5) | 3 | 1/3 | 33% | 0 | 3 |

> **读法**：(3,2) 在 T 侧 2 次首死且两次都输掉回合——这是一个明确的"进攻起点陷阱"。而 (5,5) 虽然首死 2 次，但总死亡数达 11 次，说明是高频交火区而非孤立失误。

### 示例 2：经济节奏刻画

同一场比赛（双方共 48 个回合方的经济状态）：

| 分类 | 回合方数 | 占比 | 人均装备均值 |
|---|---|---|---|
| eco（攒钱/保枪） | 5 | 10% | 792 |
| force（劣势强起） | 2 | 4% | 2630 |
| full（长枪买满） | 37 | 77% | 5034 |
| pistol（手枪局） | 4 | 8% | 910 |

分阵营看：CT 的 full 占比 83% / eco 8%，T 的 full 占比 71% / eco 12%——T 侧经济更脆弱。

---

## 已实现 / 计划中

| 模块 | 状态 | 产物 |
|---|---|---|
| demo 解析（awpy 3.x → Polars） | ✅ 完成 | 10 张 Parquet + `manifest.json` |
| bot / 观战者识别与剔除 | ✅ 完成 | `bots.json` |
| 武器名规整（剥离涂装前缀） | ✅ 完成 | `weapon` 列就地改写 |
| 位置 / 交火 KDE 热力图 | ✅ 完成 | `figures/heatmap_*.png` |
| 失守区域分析（首死 + 丢分率） | ✅ 完成 | `figures/lost_zones_*.png`、`.csv` |
| 经济局分类（eco/force/full/pistol） | ✅ 完成 | `round_economy_v2.parquet` |
| 战术画像报告（多模块串联） | ✅ 完成 | `reports/tactical_profile.md` |
| 冻结帧剔除（走位分布去偏） | ✅ 完成 | — |
| 站位热点聚类（DBSCAN 守点聚类） | ✅ 完成 | `reports/hotspots.csv`、`figures/hotspots.png` |
| 开局节奏（time-to-first-kill） | ✅ 完成 | `reports/opening_tempo.csv` |
| 战术模式挖掘（开局路线 / 序列特征） | 🚧 进行中 | — |
| 个性化站位推荐（CF + LTR） | 📋 计划 | — |
| LLM 战术报告生成 | 📋 计划 | — |
| FastAPI / Streamlit 服务 | 📋 计划 | — |

---

## 系统架构

```
数据源（个人 demo / HLTV 职业 demo）
        │
        ▼
解析层    awpy 3.x ──► Polars DataFrame ──► bot/观战者剔除、武器名规整
        │
        ▼
存储层    Parquet（每场 11 张表）+ manifest.json 记录解析元信息
        │
        ▼
分析层    ┌── 热力图（snapshots / kills）
          ├── 失守区域（首死 + 丢分率）
          ├── 经济分类（门槛随"可用资金 + 对手装备"动态判定）
          ├── 站位热点聚类（DBSCAN 守点聚类 → 阵营占比 / 装备画像）
          ├── 开局节奏（每回合 time-to-first-kill）
          └── 战术画像报告（串联以上模块 → Markdown）
        │
        ▼
（规划中）特征层 → 战术聚类 → 站位推荐 → LLM 报告 → API 服务
```

---

## 快速开始

### 环境

```bash
conda create -n cs-analytics python=3.12 -y
conda activate cs-analytics
python -m pip install -r requirements.txt
```

> Windows 上请用 `python -m pip`，直接 `pip` 可能报 Permission denied。
>
> ⚠️ **awpy 的 Rust 扩展可能被 Windows「智能应用控制」（Smart App Control，WDAC）拦截**：
> `_awpy.cp312-win_amd64.pyd` 未签名，不满足 WDAC 的 Enterprise 签名级别，报错
> `ImportError: DLL load failed ... 应用程序控制策略已阻止此文件`。
> 这**不是** mark-of-the-web，也不是普通 Defender 病毒扫描——在 Windows 安全中心加
> 排除项**无效**。可行方案（详见 `docs/评估与验证报告.md` §6）：
>
> 1. 关闭 Smart App Control（Windows 安全中心 → 应用和浏览器控制 → 智能应用控制 → 关闭；单向操作，关后无法恢复，需重装系统才能重开）；
> 2. 用 **WSL（Linux 子系统）** 跑本项目，Linux 环境不受 Smart App Control 约束；
> 3. 换一台未开启 Smart App Control 的机器 / 虚拟机。
>
> 不依赖 awpy 的分析模块（economy / tactics）与全部 72 个测试不受此影响。

### 在 WSL 里跑（本机推荐，绕过 Smart App Control）

Smart App Control 只作用于 Windows；WSL 里的 Linux 环境不受它约束，awpy 的 Rust 扩展能正常加载。项目目录在 `/mnt/c/...`（即 Windows 的 `C:\...`），两边共享同一份代码与数据。

```bash
# 1. 进入 WSL（默认 Ubuntu 24.04）
wsl

# 2. 安装 Miniconda（无需 sudo）
cd ~
curl -sL -o miniconda.sh https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh
bash miniconda.sh -b -p $HOME/miniconda3
~/miniconda3/bin/conda tos accept --override-channels --channel https://repo.anaconda.com/pkgs/main
~/miniconda3/bin/conda tos accept --override-channels --channel https://repo.anaconda.com/pkgs/r
~/miniconda3/bin/conda create -n cs-analytics python=3.12 -y

# 3. 装依赖（项目在 Windows 磁盘，WSL 通过 /mnt/c 直接访问）
cd /mnt/c/<Windows用户名>/Desktop/cs-demo-analytics
~/miniconda3/envs/cs-analytics/bin/pip install -r requirements.txt

# 4. 复制 awpy 地图数据缓存（GitHub 被墙时必需，否则画图报 Connection refused）
#    先确保 Windows 侧已有 ~/.awpy/<版本>/（以前成功画过热力图就会有）
cp -r /mnt/c/<Windows用户名>/.awpy/* ~/.awpy/

# 5. 装中文字体（否则图里的中文会变成方框□□□，且不报错）
#    无需 sudo：把 Windows 雅黑拷到用户字体目录并刷新缓存
mkdir -p ~/.fonts
cp /mnt/c/Windows/Fonts/msyh.ttc ~/.fonts/
fc-cache -f ~/.fonts

# 6. 跑
~/miniconda3/envs/cs-analytics/bin/pytest -q
~/miniconda3/envs/cs-analytics/bin/python scripts/run_all.py --all-processed
```

> 第 4 步是**关键**：awpy 画图需要从 GitHub 下载雷达底图/地图数据，若网络无法访问
> GitHub（Connection refused），把 Windows 上已缓存的地图数据（`~/.awpy/`）复制进
> WSL 即可离线使用。
>
> 第 5 步同样容易踩坑：WSL 默认不带中文字体，matplotlib 会把中文**静默**画成方框。
> 代码已做兼容（`common.setup_cjk_font()` 探测 + `lbl()` 自动回退英文标签），
> 所以即使不装字体也能出图（只是标签变英文）；装了字体则保持中文。

### 跑通一条最简链路

```bash
# 1. 解析 demo（生成 10 张 Parquet）
python -m src.parser.parse "data/demos/my demo/2026-11-16_de_dust2_1.dem" -o data/processed

# 2. 击杀位置热力图
python -m src.analysis.heatmap --data data/processed/2026-11-16_de_dust2_1 \
    --table kills --role attacker

# 3. 失守区域
python -m src.analysis.lost_zones --data data/processed/2026-11-16_de_dust2_1

# 4. 一键生成完整战术报告
python -m src.analysis.tactical_report --data data/processed/2026-11-16_de_dust2_1

# 5. 站位热点聚类 + 开局节奏（阶段 3，不依赖 awpy）
python -m src.analysis.tactics --data data/processed/2026-11-16_de_dust2_1

# 6. 一键跑某个 demo 的全部分析产物（或 --all-processed 跑全部）
python scripts/run_all.py --data data/processed/2026-11-16_de_dust2_1
python scripts/summary.py   # 复现 README 的数据规模数字
python scripts/verify_score.py --all   # 重算比分，与 HLTV 官方记录比对
```

### 常用参数

```bash
# 走位热力图：按阵营 / 按玩家
python -m src.analysis.heatmap --data <dir> --side CT
python -m src.analysis.heatmap --data <dir> --player NiKo

# 默认剔除冻结时间（买枪阶段）的站位，如需保留：
python -m src.analysis.heatmap --data <dir> --include-freeze

# 调整失守区域网格粒度与最少样本数
python -m src.analysis.lost_zones --data <dir> --grid 12 --min-samples 2
```

### 跑测试

```bash
pytest -v                                  # 全部 72 个用例
pytest tests/test_freeze_filter.py -v      # 单独跑冻结帧逻辑
```

> 全部测试均不依赖 awpy（awpy 已延迟导入），在未安装/未解锁 awpy Rust 扩展的
> 环境下也能跑通。

---

## 关键设计决策

这一节记录几个**做错会静默失真**的点。这些问题不报错，但会污染结论。

### 1. 走位热力图必须剔除冻结时间

按固定间隔采样快照时，**买枪阶段 10 名玩家都站在出生点不动**。如果原样统计，出生点会形成一个与战术完全无关的巨大热斑，把真正的战术走位稀释掉。

实测：某场 24 回合的比赛里，冻结帧占总帧数的 **35%**（34420 → 22380）。剔除后热力图才呈现出真实的战术分布。

实现见 `src/analysis/common.py::drop_freeze_frames`，判据是"归到某回合且 `freeze_end_tick <= tick < end_tick`"，不属于任何回合的帧（热身、赛后）一并丢弃。已由 7 个单元测试覆盖边界情况。

### 2. bot 与 GOTV 观战者的 `steamid` 都是 0，必须剔除

玩家中途掉线后由 bot 接管是常态（示例 demo 里的 `Darryl` 就是 bot）。bot 的购买花费、装备价值都不可信，会直接扭曲经济统计。所有分析默认 `steamid != 0`。

### 3. 不用 awpy 自带的 `round_economy.buy_type`

awpy 的 `buy_type` 只看**全队装备总价值**的绝对阈值，不做上下文判断，结果会把"赢下手枪局后第二回合买满"误判成 force。

本项目的分类同时考虑 **人均实际花费**（可用资金）和 **对手装备强弱**，并把手枪局单独成类。另有 22 个测试覆盖手枪局判定、换边检测、保枪局识别。

### 4. 手枪局不能靠"装备价值低"判定

最直觉的写法是"全员带入装备值只剩免费手枪 → 手枪局"。但这会把**纯 eco 局**（上回合没人带枪回来）一并误判。

可靠信号是**半场换边**：demo 第一回合 + 出现大规模阵营互换的回合。实现见 `common.py::pistol_round_numbers`。

### 5. 第三方平台的武器字符串带涂装前缀

5E / 完美 / Faceit 的 demo 里武器名形如 `5e_2023pass1_ak47`。解析时**就地规整成 `ak47` 写回 `weapon` 列**（而不是新增一列），保证后续所有按武器分组的统计无需额外适配。

### 6. DBSCAN 站位聚类必须剔除移动帧

走位快照是**连续轨迹**，玩家赶路时会把一条走廊填满点。若对全部帧直接做 DBSCAN，
密度沿道路连通，整张地图会被串成一个巨簇（实测 de_ancient 全帧 → 1 个簇、噪声 0%）。

所以默认只对 `velocity <= 20` 的**静止守点**帧聚类，得到的是"玩家反复站住的位置"
（守点 anchor），而不是赶路路径。该阈值按速度大小过滤，与 `is_walking`（是否静步）无关。

---

## 评估方式

| 模块 | 评估指标 |
|---|---|
| 解析层 | 各表行数一致性、比分与 HLTV 官方记录核对、bots.json 与人工抽查一致 |
| 经济分类 | 22 个单元/集成测试覆盖手枪局、换边、保枪、force 判定 |
| 热力图 | 目视 + 与已知战术常识对照（如 A 点爆点回合的守方站位集中度） |
| 失守区域 | 丢分率 = 该区域首死后该方输回合的比例；设 `min_samples` 避免单样本噪声 |
| 站位热点聚类 | 簇数、噪声占比目视抽查；`velocity <= 20` 守点帧避免走廊串簇 |
| 开局节奏 | 首杀方胜率与"首杀有优势"这一公认经验对照（当前样本 60.9%） |
| 推荐系统（规划中） | 离线评估 NDCG@k / precision@k；无法在线 A/B |

---

## 已知局限

- **样本量小**：目前只有 4 场对局、76 个回合，区域级统计（12×12 网格 → 每场 16–24 回合）非常稀疏，单个格子往往只有 1–2 个样本。结论只能作为**个案观察**，不能推广为队伍风格。
- **推荐系统无法在线验证**：离线评估只能证明"推荐结果与历史高胜率站位一致"，不能证明真的能提升胜率。
- **awpy 3.x 仅支持 CS2（Source 2）**，不支持 CS:GO（Source 1）demo。
- **区域离散化偏粗**：12×12 均匀网格与地图实际结构（通道、包点）不对齐。后续应按地图标注 zone 替代均匀网格。
- **未使用 NavMesh / VisibilityChecker**：awpy 提供的寻路与视野判断能力尚未接入，"站位是否被架住"这类判断还做不了。
- **丢分率存在因果风险**：首死与输回合高度相关，但首死是结果而非原因；当前做法只做描述，不做因果推断。

---

## 目录结构

```
cs-demo-analytics/
├── src/
│   ├── parser/          # demo 解析（awpy → Parquet）
│   ├── storage/         # 落库与查询（规划中）
│   ├── features/        # zone 离散化、打法向量（规划中）
│   ├── analysis/
│   │   ├── common.py         # 共用的读表 / 剔除 bot / 冻结帧剔除 / 手枪局判定
│   │   ├── heatmap.py        # 位置与交火热力图
│   │   ├── lost_zones.py     # 失守区域（首死 + 丢分率）
│   │   ├── economy.py        # 经济局分类
│   │   ├── tactical_report.py# 战术画像报告（串联以上模块）
│   │   └── tactics.py        # 站位热点聚类（DBSCAN）+ 开局节奏
│   ├── recsys/          # 站位推荐（规划中）
│   ├── llm/             # LLM 报告生成（规划中）
│   └── api/             # FastAPI 服务（规划中）
├── scripts/
│   ├── run_all.py      # 一键跑某个/全部 demo 的全部分析产物
│   ├── summary.py      # 汇总数据规模（复现 README 的帧/击杀/回合数）
│   └── verify_score.py # 重算比分，与 HLTV 官方记录留痕比对
├── tests/               # 72 个 pytest 用例（均不依赖 awpy）
├── docs/
│   ├── 数据字典.md        # 各表的字段与语义
│   ├── 架构设计.md        # 分层架构与模块职责
│   ├── 评估与验证报告.md    # 结论可信度 + 验证方法 + 待补项
│   ├── 比分核对记录.md      # 解析比分与官方记录的留痕
│   ├── 项目计划书.md
│   └── images/          # README 用图
├── data/
│   ├── demos/           # 原始 demo（不入库）
│   └── processed/       # 解析产物（不入库）
└── requirements.txt
```

> `data/` 下的 demo 与 Parquet 均被 `.gitignore` 排除（demo 文件通常数十 MB）。
> 复现方式见上方「快速开始」。

---

## 路线图

| 阶段 | 内容 | 状态 |
|---|---|---|
| 0 | 解析管道跑通（awpy → 10 张 Parquet） | ✅ |
| 1 | 位置 / 交火热力图 | ✅ |
| 2 | 失守区域、经济分类、战术画像报告 | ✅ |
| 3 | 战术模式挖掘（站位热点聚类 + 开局节奏） | ✅ 部分（开局路线 / 序列特征待做） |
| 4 | 个性化站位推荐（统计基线 → CF → LTR） | 📋 |
| 5 | LLM 战术报告生成 | 📋 |
| 6 | API / 前端服务化 | 📋 |

**推荐系统设计草图**——把"站位建议"形式化为推荐问题：

| 推荐系统术语 | 本项目映射 |
|---|---|
| User | 队伍 / 玩家（角色 + 打法特征） |
| Item | 候选站位（zone / anchor 点） |
| Context | 地图、阵营、回合类型、回合阶段、人数差、经济 |
| Rating | 该站位在相似情境下的历史表现（胜率贡献、生存率、击杀交换比） |

---

## 数据来源

- 个人比赛 demo（官方匹配 / Faceit，需开启 demo 下载）
- [HLTV](https://www.hltv.org/) 职业比赛 demo（作为"高水平基准"）

## License

MIT

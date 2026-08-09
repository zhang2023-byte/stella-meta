# Stella Meta 讲师操作手册

## 课前准备

- 确认 Python 3.11+、Git、`jsonschema` 和一个可用 coding agent。
- 完成本地测试与 skill 校验。
- 预开三个全新 Agent 会话，但不要向其发送上下文。
- 保留 `assets/demo-hvs/fallback/` 作为超时回退；明确说明它是合成输出。
- 如需展示第二模型，提前获得授权并完成可用性预检；否则展示
  `precomputed/secondary-model-status.json` 的 `not_run`，不要替换模型名称。

## 60 分钟课程结构

- 0–10 分钟：HVS 现状、AI-ready 数据缺口、为什么需要 harness。
- 10–50 分钟：以下 40 分钟构建演示。
- 50–60 分钟：L0/L1/L2、迁移到材料学、正式 benchmark 的专家门槛。

## 40 分钟构建演示

### 0–6 分钟：冻结科学问题

调用 `$stella-meta`，逐个回答实体、纳入、排除、身份、core、evidence。
用 Fast-B 和 RV-C 说明“快”不自动等于“非束缚”。展示并确认最终
`project.json`。

### 6–11 分钟：初始化最小目录

```bash
python scripts/init.py \
  --target /tmp/ai4s-hvs-harness \
  --project assets/demo-hvs/project.json
```

展示 `project.json`、生成的 `schema.json`/`rules.md`、对象目录与 Git 状态。

### 11–15 分钟：获取数据

展示但不依赖实时命令：

```bash
python scripts/fetch.py search --query "hypervelocity unbound star" --output /tmp/arxiv-search.json
```

解释 Atom 元数据、三秒请求间隔、源码包哈希和安全解包。主线直接使用
`assets/demo-hvs/paper.tex`。

如需完全离线展示源码 manifest，可加 `source --fallback <缓存包> --offline`；
该模式不会先尝试网络。项目默认提交 `source_manifest.json`，忽略源码包和
解包目录。

### 15–21 分钟：检查合同

对照 `project.json` 和 `rules.md`，强调语义最小记录是 `id + core`，可信
最小记录还需要两类直接 evidence。不要在这一阶段让 Agent 修改专家规则。

### 21–25 分钟：准备三组实验

```bash
python scripts/prepare.py \
  --project-root /tmp/ai4s-hvs-harness \
  --paper assets/demo-hvs/paper.tex \
  --paper-id demo-hvs \
  --experiment-id live-v1 \
  --runtime YOUR_RUNTIME \
  --runtime-version EXACT_VERSION \
  --model EXACT_MODEL_ID
```

检查 A0/A1/A2 的 `task.md` 和 `input_manifest.json`，确认无 gold、旧输出或
其他论文。

### 25–33 分钟：三个 fresh session

分别只发送：

> Read task.md in this bundle and complete the task. Do not read outside the bundle.

若现场响应超时，把对应 `fallback/a0.json`、`a1.json`、`a2.json` 复制到
bundle 的 `output/prediction.json`，并明确标注为教学回退。

### 33–38 分钟：校验、一次修复、评分

依次运行 `check.py`。A1 的合成回退会展示“身份正确但 core evidence 不足”；
A2 使用正确 evidence 通过。经人工查看后才对 A2 使用 `--promote`。

对每个 arm 运行：

```bash
python scripts/score.py \
  --bundle /tmp/ai4s-hvs-harness/experiments/live-v1/A2 \
  --prediction /tmp/ai4s-hvs-harness/experiments/live-v1/A2/output/prediction.json \
  --gold assets/demo-hvs/gold.json \
  --output /tmp/ai4s-hvs-harness/scores/live-v1-a2.json
```

并列解释 L0、L1、L2，不说“总准确率”。

### 38–40 分钟：迁移与模型因子

展示材料学样本只替换 `project.json` 与论文内容，脚本不变。展示已授权的
第二模型 A2；若未运行，就展示 `not_run`，不伪造结果。

## 课后

学员把空白模板改成自己的领域，先只选一个 core field。创建 GitHub 远程
仓库或 push 前必须由用户确认登录、仓库可见性和数据许可。真实专家 gold
不得放进 extraction bundle。

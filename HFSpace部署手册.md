# HuggingFace Space 部署手册

> 将 `tg-bot-server` 一键部署到 HuggingFace Docker Space。

---

## 前置准备

### 1. 获取 HuggingFace Token

1. 登录 https://huggingface.co/settings/tokens
2. 点击 **New Token**，类型选择 **Write**（Fine-grained 亦可，需 `repo.write` 权限）
3. 复制生成的 Token

### 2. 配置环境变量

```bash
cd /workspace/tg-bot-server
cp .env.example .env
```

编辑 `.env` 填入真实值：

| 变量名 | 必填 | 说明 |
|---|---|---|
| `HF_TOKEN` | ✅ | HuggingFace Write Token |
| `TELEGRAM_API_ID` | ✅ | https://my.telegram.org/apps |
| `TELEGRAM_API_HASH` | ✅ | https://my.telegram.org/apps |
| `TELEGRAM_BOT_TOKEN` | ✅ | @BotFather 创建 |
| `PORT` | ❌ | 默认 7860，一般无需修改 |

### 3. 安装依赖

```bash
pip install huggingface_hub
# 可选但推荐
pip install python-dotenv
```

---

## 部署目标

| 项目 | 值 |
|---|---|
| Space ID | `shadaileng/TGFile` |
| SDK 类型 | `docker` |
| 对外端口 | `7860` |
| 容器进程 | supervisord 管理 FastAPI + telegram-bot-api |

---

## 一键部署

```bash
cd /workspace/tg-bot-server
python scripts/deploy.py
```

脚本自动完成以下步骤：

1. 从 `.env` 读取全部配置
2. 校验 4 项必需变量（缺一中断并给出提示）
3. 创建 / 确认 HuggingFace Space（`exist_ok=True`，已存在不报错）
4. 上传项目文件（自动排除 `.env`、`.git`、`.dockerignore` 中声明的路径）
5. 写入 Space Secrets（`TELEGRAM_API_ID`、`TELEGRAM_API_HASH`、`TELEGRAM_BOT_TOKEN`）
6. 重启 Space 触发 Docker 构建

---

## 验证流程

### 1. 查看构建状态

打开 https://huggingface.co/spaces/shadaileng/TGFile

- 页面顶部出现 **Building...** 状态条 → 正在构建
- 首次构建约 3–6 分钟
- 构建成功 → 显示 **Running** 及容器日志

### 2. 健康检查

```bash
# 对外端口固定 7860
curl -i https://shadaileng-tgfile.hf.space/health
```

预期返回 `200 OK`。

### 3. DNS / Bot API 诊断

容器内含 `curl` + `ca-certificates`，若 API 调用异常可进入 Space 容器查看日志。

### 4. 排查清单

| 症状 | 可能原因 | 解决 |
|---|---|---|
| `create_repo` 403 | Token 无 Write 权限 | 重新生成 Token，勾选 Write |
| 构建日志中 `telegram-bot-api` 报错 | API ID/Hash 不正确 | 重新设置 Space Secrets |
| 页面一直 Loading | supervisord 未同时拉起两个进程 | 检查 supervisord.conf，重启 Space |
| `ENV` 变量未注入 | `.env` 未被脚本读取 | 确认 `python-dotenv` 已安装，`.env` 在项目根目录 |

---

## 注意事项

- **Token 安全性**：`.env` 不会被上传到 Space（已在 `.dockerignore` 中排除）；Secrets 写入后 HuggingFace 侧不可读，仅运行时注入
- **构建时间**：Dockerfile 需下载 telegram-bot-api 二进制 (~15MB) 并安装 Python 依赖，首次构建可能较慢
- **Secrets 更新**：修改令牌后需重新运行 `deploy.py` 或手动更新 Space Settings → Secrets
- **成本**：HuggingFace Docker Space 免费额度通常足够，注意不要滥用 Bot API

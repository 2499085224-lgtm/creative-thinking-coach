# Railway 部署指南

本文档用适合初学者的中文，说明如何把“科学问题创造性思维训练智能体”部署到 Railway，生成一个固定链接发给老师体验。

---

## 一、前置准备

1. **GitHub 账号**（免费即可）。
2. **Railway 账号**：打开 https://railway.app，使用 GitHub 账号登录。
3. **DeepSeek API Key**：在 https://platform.deepseek.com 注册后获取。

> Railway 提供免费试用额度，之后按用量计费。适合预览演示，不适合正式大规模学生实验。

---

## 二、上传项目到 GitHub

### 1. 哪些文件不能上传

以下文件必须被 `.gitignore` 忽略，**绝对不要提交到 GitHub**：

| 文件 | 原因 |
|---|---|
| `.env` | 可能包含真实 API Key |
| `.streamlit/secrets.toml` | Streamlit 密钥文件 |
| `.venv/`、`venv/` | 本地虚拟环境，体积大 |
| `__pycache__/`、`*.pyc` | Python 缓存文件 |
| `data/*.db` | 本地 SQLite 数据库 |
| `.pytest_cache/` | 测试缓存 |
| `test_results.txt` | 测试输出 |

### 2. 可以上传的文件

以下文件是项目正常运行必需的，**必须提交**：

- `app.py` — 应用入口
- `requirements.txt` — 依赖列表
- `railway.json` — Railway 部署配置
- `src/` — 全部源代码
- `materials/scenarios/` — 情境数据
- `tests/` — 测试代码
- `.streamlit/config.toml` — Streamlit 配置
- `.env.example` — 环境变量示例（不含真实密钥）
- `.gitignore` — Git 忽略规则
- `README.md`、`README_RAILWAY.md` — 文档

### 3. 推送到 GitHub

```bash
git init
git add .
git status   # 再次确认 .env 不在列表中
git commit -m "准备 Railway 预览部署"
git branch -M main
git remote add origin https://github.com/你的用户名/creative-thinking-coach.git
git push -u origin main
```

---

## 三、在 Railway 创建应用

### 1. 登录 Railway

1. 打开 https://railway.app。
2. 点击 **Login**，选择 **Login with GitHub**。
3. 授权 Railway 访问你的 GitHub 仓库。

### 2. 部署项目

1. 点击 **New Project**（新建项目）。
2. 选择 **Deploy from GitHub repo**。
3. 选择你刚推送的 `creative-thinking-coach` 仓库。
4. Railway 会自动检测 `railway.json` 配置并开始构建。

> 如果 Railway 没有自动检测到配置，手动确认启动命令为：
> ```
> python -m streamlit run app.py --server.address 0.0.0.0 --server.port $PORT --server.headless true
> ```

---

## 四、添加环境变量

### 1. 进入变量设置页面

1. 在 Railway 项目面板中，点击你的服务（通常是项目名称）。
2. 切换到 **Variables** 标签页。

### 2. 添加以下变量

| 变量名 | 值 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | `sk-你的真实密钥` | DeepSeek API 密钥 |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | API 地址 |
| `DEEPSEEK_MODEL` | `deepseek-v4-flash` | 模型名称 |
| `PREVIEW_MODE` | `true` | 启用预览模式 |
| `PERSIST_TRAINING_DATA` | `false` | 不使用数据库持久化 |
| `RESEARCHER_EXPORT_ENABLED` | `false` | 隐藏研究数据导出 |
| `APP_ENV` | `production` | 生产环境 |

3. 每添加一个变量，Railway 会自动保存。
4. 添加完所有变量后，Railway 会自动重新部署。

> **重要**：`DEEPSEEK_API_KEY` 是唯一需要填写的密钥，不要在代码或 `railway.json` 中填写。

---

## 五、Railway 的启动命令

`railway.json` 中已配置启动命令：

```
python -m streamlit run app.py --server.address 0.0.0.0 --server.port $PORT --server.headless true
```

- `--server.address 0.0.0.0`：监听所有网络接口（Railway 要求）。
- `--server.port $PORT`：使用 Railway 提供的端口号。
- `--server.headless true`：无头模式，不自动打开浏览器。

你不需要手动修改这个命令，Railway 会自动读取 `railway.json`。

---

## 六、生成公开域名

### 1. 生成域名

1. 在 Railway 项目面板中，点击你的服务。
2. 切换到 **Settings** 标签页。
3. 找到 **Networking** 区域。
4. 点击 **Generate Domain**。
5. Railway 会生成一个类似 `creative-thinking-coach-production.up.railway.app` 的域名。

### 2. 访问应用

用浏览器打开生成的域名，即可看到应用首页。

### 3. 关闭 Serverless（推荐）

Railway 默认可能在空闲时休眠服务。为确保老师随时可以访问：

1. 在 **Settings** 标签页中。
2. 找到 **Sleep** 或 **Serverless** 选项。
3. 关闭 Serverless（如果可用），确保服务持续运行。

> 关闭 Serverless 会增加用量费用，但体验更好。如果预算有限，可以保持开启，老师首次访问时会自动唤醒（可能等待 10-30 秒）。

---

## 七、查看部署日志

1. 在 Railway 项目面板中，点击你的服务。
2. 切换到 **Deployments** 标签页。
3. 点击最新一次部署。
4. 切换到 **Logs** 标签页，可以看到构建和运行日志。

如果部署失败，日志会显示具体错误信息。

---

## 八、重新部署

### 方式一：代码更新自动部署

1. 本地修改代码。
2. `git push` 到 GitHub。
3. Railway 会自动检测到新提交并重新部署。

### 方式二：手动重新部署

1. 在 Railway 项目面板中，点击你的服务。
2. 切换到 **Deployments** 标签页。
3. 点击最新部署旁的 **⋮** 菜单。
4. 选择 **Redeploy**。

### 方式三：修改变量后自动部署

在 **Variables** 标签页中修改任何变量，Railway 会自动触发重新部署。

---

## 九、常见问题处理

### 问题1：ModuleNotFoundError

**症状**：部署日志显示 `ModuleNotFoundError: No module named 'xxx'`

**原因**：`requirements.txt` 中缺少依赖。

**解决**：
1. 检查 `requirements.txt` 是否包含 `streamlit`、`openai`、`python-dotenv`。
2. 在本地运行 `pip install -r requirements.txt` 确认能安装成功。
3. 推送更新后的 `requirements.txt` 到 GitHub。

### 问题2：502 Bad Gateway

**症状**：访问域名时显示 502 错误。

**原因**：应用启动失败或健康检查未通过。

**解决**：
1. 查看 **Logs** 标签页，确认应用是否正常启动。
2. 检查启动命令是否包含 `--server.address 0.0.0.0` 和 `--server.port $PORT`。
3. 检查健康检查路径 `/_stcore/health` 是否可访问。
4. 如果启动时间较长，增加 `healthcheckTimeout`（当前为 300 秒）。

### 问题3：API 认证错误

**症状**：页面显示“模型服务尚未配置”或 API 调用返回 401。

**原因**：`DEEPSEEK_API_KEY` 未配置或配置错误。

**解决**：
1. 在 Railway 的 **Variables** 标签页中确认 `DEEPSEEK_API_KEY` 已填写。
2. 确认 Key 以 `sk-` 开头，没有多余空格。
3. 在 DeepSeek 平台确认 Key 仍然有效且有余额。
4. 修改变量后等待 Railway 自动重新部署。

### 问题4：应用启动但无法访问

**症状**：日志显示应用已启动，但访问域名显示连接被拒绝。

**解决**：
1. 确认已点击 **Generate Domain** 生成域名。
2. 确认启动命令中包含 `--server.address 0.0.0.0`。
3. 确认 `--server.port $PORT` 使用了 Railway 的端口变量。

---

## 十、预览版为什么不长期保存训练数据

当前预览版设置 `PERSIST_TRAINING_DATA=false`，原因如下：

1. **Railway 文件系统是临时的**：每次重新部署后，文件系统会重置，写入的 SQLite 文件会丢失。
2. **预览版不需要研究数据**：预览版面向老师体验，不需要收集和导出数据。
3. **简化部署**：不依赖数据库文件，避免初始化失败导致应用无法启动。
4. **隐私保护**：不在服务器上留存任何用户作答数据。

如果需要长期保存研究数据，请使用本地部署或自建服务器（如阿里云），并设置 `PERSIST_TRAINING_DATA=true`。

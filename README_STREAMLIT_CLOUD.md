# Streamlit Community Cloud 部署指南

本文档说明如何把“科学问题创造性思维训练智能体”部署到 Streamlit Community Cloud，生成一个可以发给老师体验的 streamlit.app 链接。

---

## 一、前置准备

1. 一个 GitHub 账号（免费即可）。
2. 一个 Streamlit Community Cloud 账号（使用 GitHub 账号登录 https://share.streamlit.io）。
3. 一个 DeepSeek API Key（在 https://platform.deepseek.com 注册后获取）。

> Streamlit Community Cloud 免费提供 1 GB 内存和有限计算资源，适合预览演示，不适合正式大规模学生实验。

---

## 二、上传项目到 GitHub

### 1. 确认禁止上传的文件

以下文件必须被 `.gitignore` 忽略，**不要提交到 GitHub**：

- `.env`（包含真实 API Key）
- `.streamlit/secrets.toml`（Streamlit 密钥文件）
- `.venv/`（本地虚拟环境）
- `__pycache__/`、`*.pyc`（Python 缓存）
- `data/*.db`（本地 SQLite 数据库）
- `test_results.txt`（测试输出）

确认 `.gitignore` 已包含以上条目后再推送。

### 2. 推送到 GitHub

在项目根目录执行：

```bash
git init
git add .
git status   # 再次确认 .env 不在列表中
git commit -m "准备 Streamlit Cloud 预览部署"
git branch -M main
git remote add origin https://github.com/你的用户名/creative-thinking-coach.git
git push -u origin main
```

---

## 三、在 Streamlit Community Cloud 创建应用

1. 打开 https://share.streamlit.io，点击 **New app**。
2. 选择以下配置：
   - **Repository**：选择你刚推送的 `creative-thinking-coach` 仓库。
   - **Branch**：`main`。
   - **Main file path**：`app.py`（项目根目录）。
   - **App URL**：会自动生成 `你的用户名-creative-thinking-coach.streamlit.app`。
3. 点击 **Deploy**，等待构建完成。

> 如果构建失败，请查看日志（见下方“查看日志”部分）。

---

## 四、配置 Secrets

Streamlit Cloud 不使用 `.env` 文件，而是使用 **Secrets** 管理敏感配置。

1. 在应用页面右下角点击 **⋮** 菜单，选择 **Settings**。
2. 切换到 **Secrets** 标签页。
3. 粘贴以下内容（替换为你的真实 Key）：

```toml
DEEPSEEK_API_KEY = "sk-你的真实密钥"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-v4-flash"
PREVIEW_MODE = "true"
PERSIST_TRAINING_DATA = "false"
RESEARCHER_EXPORT_ENABLED = "false"
```

4. 点击 **Save**。

配置说明：

| Secret | 作用 | 推荐值 |
|---|---|---|
| `DEEPSEEK_API_KEY` | DeepSeek API 密钥 | 你的真实 Key |
| `DEEPSEEK_BASE_URL` | API 地址 | `https://api.deepseek.com` |
| `DEEPSEEK_MODEL` | 模型名称 | `deepseek-v4-flash` |
| `PREVIEW_MODE` | 预览模式开关 | `true` |
| `PERSIST_TRAINING_DATA` | 是否保存到数据库 | `false` |
| `RESEARCHER_EXPORT_ENABLED` | 研究数据导出 | `false` |

> `PREVIEW_MODE = "true"` 时，老师无需填写匿名编号即可直接体验。  
> `PERSIST_TRAINING_DATA = "false"` 时，训练数据只存在内存中，不写 SQLite，适合预览。

配置读取优先顺序：环境变量 → st.secrets → .env → 安全默认值。

---

## 五、获取 streamlit.app 链接

部署成功后，页面会显示你的应用 URL，格式为：

```
https://你的用户名-creative-thinking-coach.streamlit.app
```

将此链接发给老师即可直接体验，无需登录。

---

## 六、重新部署

当代码更新后：

1. 本地修改代码并 `git push` 到 GitHub。
2. Streamlit Cloud 会自动检测到新提交并重新部署。
3. 也可以在应用页面点击 **⋮ → Reboot** 手动重启。

如果只修改了 Secrets（不改代码），保存后应用会自动重启。

---

## 七、查看日志

1. 在应用页面右下角点击 **⋮ → Settings**。
2. 切换到 **Logs** 标签页。
3. 可以看到 Streamlit 应用的运行日志，包括报错信息。

如果应用无法启动，日志会显示具体错误（如缺少依赖、导入失败等）。

---

## 八、应用休眠与唤醒

Streamlit Community Cloud 的免费应用在一段时间无访问后会自动休眠。

- **唤醒方式**：直接访问你的 streamlit.app 链接，应用会在几秒到几十秒内自动唤醒。
- **首次唤醒**可能稍慢，之后访问会更快。

> 休眠不影响 Secrets 配置，唤醒后配置仍然有效。

---

## 九、关于 SQLite 数据

当前预览版设置 `PERSIST_TRAINING_DATA = "false"`：

- 训练数据只保存在 `st.session_state`（内存）中。
- 刷新页面或应用休眠后，本次体验记录会消失。
- Streamlit Cloud 的文件系统是临时的，即使写入 SQLite 也可能在重新部署后丢失。

如果需要长期保存研究数据，请使用本地部署或阿里云服务器，不要依赖 Streamlit Cloud 的文件系统。

---

## 十、常见问题

### Q：部署后页面显示“模型服务尚未配置”

检查 Secrets 中 `DEEPSEEK_API_KEY` 是否填写正确，保存后等待应用重启。

### Q：API 调用超时

DeepSeek API 偶尔会超时。预览版有备用提示，学生输入不会丢失，可以重试。

### Q：构建失败提示找不到模块

确认 `requirements.txt` 在仓库根目录，且包含 `streamlit`、`openai`、`python-dotenv`。

### Q：如何切换回标准模式（需要匿名编号）

在 Secrets 中设置 `PREVIEW_MODE = "false"` 和 `PERSIST_TRAINING_DATA = "true"`。

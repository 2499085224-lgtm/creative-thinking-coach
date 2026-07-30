# 科学问题创造性思维训练智能体

这是一个面向初中生的创造性思维训练原型。项目参考《基于科学问题提出的创造性思维测量和研究》，计划围绕三个连续阶段开展训练：

1. 概念联想：从多个角度激活与科学情境有关的知识；
2. 逻辑链推演：组织概念并建立清晰的因果关系；
3. 科学问题提出：形成具体、新颖、可以验证的科学问题。

本项目当前完成开发第 4 阶段：在保留 Streamlit 首页、DeepSeek 安全配置和侧边栏连接测试的基础上，同时开放第 1 关“概念联想”和第 2 关“逻辑链推演”。学生先围绕“切开的苹果逐渐变色”独立联想，再把自己写出的内容组织成 3～10 步的逻辑链；两关都只提供过程反馈和一级提示，并支持修改后查看变化。

当前反馈只用于支持一次学习过程，不给创造力分数，也不属于正式的心理测量或创造力鉴定。第 3 关“科学问题提出”尚未开发。

## 当前完成内容

- Streamlit 中文首页；
- 三阶段学习路径介绍；
- 侧边栏 API 配置状态和本地环境信息；
- DeepSeek 环境变量安全读取；
- 独立的 OpenAI 兼容客户端和最小连接测试；
- 认证、余额、频率、网络、超时和模型错误的中文脱敏提示；
- “苹果切面变色”概念联想训练情境；
- 独立作答、一级开放提示、修改答案和过程反馈四步流程；
- 可从首页或第 1 关完成页进入的逻辑链推演训练；
- 支持箭头、换行和连续编号写法的本地逻辑链解析；
- 对空步骤、连续箭头、重复步骤、可能的循环、步骤数量和输入长度进行本地检查；
- 逻辑链的初次分析、一级提示、修改和前后变化反馈；
- DeepSeek JSON Output 调用、严格结构校验和固定安全回退；
- 对空白、纯标点、超长、索要答案、索要密钥和脚本输入的本地拦截；
- 对模型虚构概念和疑似答案泄露内容的后端过滤；
- 单次 Streamlit 会话状态保存和重复请求保护；
- 后续 SQLite 数据目录占位；
- 不访问真实 API 的配置、客户端、训练服务和页面交互测试；
- Git 忽略规则，避免把本地密钥和数据库提交到仓库。

侧边栏连接测试只发送固定测试文字，不发送论文或学生答案。训练流程只有在学生主动提交时，才会把当前科学情境和本次匿名作答发送给 DeepSeek 生成过程反馈。请不要在作答中填写姓名、学校、联系方式或其他个人信息。当前没有自由聊天、学生账号、评分、正式数据库或教师后台。

## 项目结构

```text
creative-thinking-coach/
├── app.py                 # Streamlit 首页、侧栏和训练页面编排
├── requirements.txt       # Python 依赖
├── .env.example           # 环境变量示例（不含真实密钥）
├── .gitignore             # Git 忽略规则
├── README.md              # 项目说明与运行指南
├── materials/
│   ├── README.md          # 研究材料目录说明
│   └── scenarios/
│       └── apple_browning.json
│                           # 苹果切面变色情境（不含参考答案）
├── data/
│   └── .gitkeep           # 保留空的数据目录
├── src/
│   ├── __init__.py
│   ├── config.py          # DeepSeek 配置读取模块
│   ├── deepseek_client.py # 独立客户端与安全错误处理
│   ├── convergent_training.py
│   │                       # 逻辑链推演训练服务与安全回退
│   ├── divergent_training.py
│   │                       # 概念联想训练服务与输出过滤
│   ├── logic_chain_parser.py
│   │                       # 逻辑链本地解析、规范化和结构检查
│   ├── prompts.py         # 初始/修改分析提示词
│   ├── response_models.py # JSON 响应结构和白名单校验
│   └── scenario_loader.py # 情境加载和校验
└── tests/
    ├── __init__.py
    ├── test_app.py        # 首页、连接和完整训练流程测试
    ├── test_config.py     # 配置读取与密钥保护测试
    ├── test_convergent_response_models.py
    ├── test_convergent_training.py
    ├── test_deepseek_client.py
    ├── test_divergent_training.py
    ├── test_logic_chain_parser.py
    ├── test_response_models.py
    └── test_scenario_loader.py
                            # 以上测试均不连接真实 API
```

## Windows 安装与运行

以下命令优先适用于 Windows PowerShell。先进入项目目录：

```powershell
cd "E:\26暑期项目\chuang\creative-thinking-coach"
```

### 1. 检查 Python

推荐使用 Python 3.11 或更新的稳定版本：

```powershell
py --version
```

如果系统没有 `py` 命令，也可以尝试：

```powershell
python --version
```

### 2. 创建虚拟环境

如果已经安装 Python 3.11：

```powershell
py -3.11 -m venv .venv
```

如果只有 `python` 命令：

```powershell
python -m venv .venv
```

激活虚拟环境：

```powershell
.\.venv\Scripts\Activate.ps1
```

命令行开头出现 `(.venv)`，通常表示激活成功。

### 3. 安装依赖

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 4. 配置 DeepSeek API

在项目根目录复制示例文件：

```powershell
Copy-Item .env.example .env
```

用记事本打开 `.env`：

```powershell
notepad .env
```

把第一行的示例文字替换为自己的 API Key，并保持另外两项配置不变：

```dotenv
DEEPSEEK_API_KEY=请在这里填写你的API密钥
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash
```

保存文件后，停止并重新启动 Streamlit，使新配置生效。打开网页侧边栏，确认显示“DeepSeek API：已配置”，再点击“测试DeepSeek连接”。

真实密钥只能保存在本机 `.env` 中。不要公开、截图、上传或提交 `.env`，也不要把密钥写进 Python、README 或测试文件。调用 DeepSeek API 可能产生费用，请留意账户余额和服务计费规则。

没有 API Key 时首页和科学情境仍能正常查看，连接测试按钮会被禁用；提交训练答案时，页面会提醒先完成配置，并保留已经输入的文字。

### 5. 启动网页

```powershell
python -m streamlit run app.py
```

程序通常会自动打开浏览器。如果没有自动打开，请访问：

```text
http://localhost:8501
```

### 6. 停止程序

回到正在运行 Streamlit 的 PowerShell 窗口，按：

```text
Ctrl + C
```

### 7. 运行基础测试

```powershell
python -m unittest discover -s tests -v
```

自动化测试全部使用模拟客户端，不会连接 DeepSeek，也不会消耗 API 余额。

只运行第 2 关新增的本地解析、响应校验和训练服务测试：

```powershell
python -m unittest tests.test_logic_chain_parser tests.test_convergent_response_models tests.test_convergent_training -v
```

## 概念联想训练模块

启动网页后，在首页点击“开始训练”，再按页面提示完成：

1. 阅读“切开的苹果为什么会变色”情境；
2. 先独立写下联想到的科学概念或知识；
3. 查看系统从原文中识别出的内容、一个优点、一个扩展方向和一个一级提示；
4. 根据提示修改原回答；
5. 查看两版回答和能够从原文核实的新增内容。

先独立作答是为了让页面记录学生自己的第一反应，避免参考答案替代真实联想。系统只提供一个开放提示，不直接列出具体答案；这样学生仍需要自己转换角度并建立新的联系。

模型返回内容会先经过 JSON 结构校验和安全过滤。若返回为空、格式错误或包含无法从学生原文核实的概念，页面会丢弃相应内容，并在必要时使用固定的开放式备用提示。页面不会展示原始模型响应、内部提示词或请求参数。

训练数据当前只保存在本次 Streamlit 会话的 `session_state` 中，不写入 SQLite。普通页面交互和 API 报错后会尽量保留草稿，但关闭网页、关闭程序、打开新会话或某些页面刷新操作后，记录仍可能丢失。请勿把这一原型当作长期档案系统。

这是一份学习过程反馈，不是正式的心理测量或创造力鉴定结果。

## 逻辑链推演训练

### 训练目标与入口

第 2 关训练学生把自己在概念联想阶段写下的零散内容，按照因果关系或先后顺序组织成一条清楚的逻辑链。目标是练习检查“这一步为什么能连接到下一步”，不是背诵苹果变色的标准解释。

启动网页后，可以从首页直接进入第 2 关，也可以先完成第 1 关，再从第一关完成页继续进入。无论从哪个入口进入，第 2 关都使用同一个公开科学情境；系统不会在进入时展示参考答案。

### 如何输入逻辑链

推荐用 `→` 连接每一步，例如下面的纯格式示例：

```text
条件A → 过程B → 变化C → 结果D
```

也可以使用 `->`、`=>`、`>`、`＞`、`—>`、`⟶`，或每行填写一步。连续编号的多行文字也能被识别。每条逻辑链至少填写 3 个非空步骤、最多 10 个步骤；每一步只表达一个清楚的条件、过程、变化或结果。示例中的 A、B、C、D 只是格式占位符，不是本情境的答案。

### 本地解析与 DeepSeek 的分工

提交后，`src/logic_chain_parser.py` 会先在本机把输入当作普通文字处理，识别多种箭头、拆分步骤并检查空步骤、连续箭头、重复步骤、可能的循环、步骤数量、输入长度以及 HTML 或脚本标签。解析器不会执行学生输入中的代码，也不会连接外部服务。空白、纯标点、超长、超出步骤上限、脚本、索要答案或内部信息等无效输入不会发送给 DeepSeek；少于两个非空步骤时也只返回本地提示。已经形成相邻连接但带有结构提醒的链条，提醒会随本地解析结果一起进入受约束分析。

本地检查通过并由学生主动提交后，`src/convergent_training.py` 才会把公开情境、本地解析结果和本次匿名作答交给 DeepSeek，请它观察学生已经写出的步骤和相邻连接。DeepSeek 只负责生成受结构约束的过程反馈；本地代码还会校验响应中的步骤索引、字段和前后变化，不能核实的内容会被丢弃或改用安全回退文字。

每轮只给一个一级提示，通常聚焦于学生现有逻辑链中的一个连接，帮助学生自己检查关系。系统不生成完整逻辑链，不补充标准答案中的具体概念，也不把反馈作为科学结论。

### 修改、会话保存与使用边界

学生可以根据一级提示修改逻辑链，再查看能够从修改前后原文核实的变化。初始逻辑链、提示、修改稿和反馈当前只保存在本次 Streamlit `session_state` 会话中，不写入 SQLite。关闭网页或程序、打开新会话或某些刷新操作后，记录可能丢失，因此当前版本不能作为长期学习档案。

第 2 关反馈和第 1 关一样，只用于支持一次学习过程，不给创造力分数，不判断学生能力高低，也不属于心理测量、创造力鉴定或正式教学评价。

### 第 2 关测试与常见错误

运行第 2 关相关的无网络测试：

```powershell
python -m unittest tests.test_logic_chain_parser tests.test_convergent_response_models tests.test_convergent_training -v
```

如果页面提示步骤不足、超过 10 步、存在空步骤或连续箭头，请使用上面的箭头写法补齐或精简；如果提示重复步骤或可能形成循环，请检查是否把同一步写了多次，或让后面的步骤又回到了前面的步骤。输入过长时请保留关键关系；出现 HTML 或脚本提示时，请改用普通文字。被本地安全规则直接阻止的输入不会消耗 API 额度；已经形成相邻连接的链条在学生主动提交后可能调用 API。

如果提示 API Key 未配置，页面会保留当前输入，请先按“配置 DeepSeek API”章节完成本机配置并重新启动程序。认证失败、余额不足、请求过于频繁、网络中断、超时或模型不可用时，页面会显示脱敏的中文错误；请按页面提示检查配置或稍后重试，不要连续点击提交。自动化测试只验证模拟响应和错误处理，不代表已经对真实 API 完成连通性或费用验证。

## 配置说明

项目使用 OpenAI Python SDK 作为 DeepSeek 的兼容客户端。配置由 `src/config.py` 从项目根目录的 `.env` 读取：

- `DEEPSEEK_API_KEY`：个人 API Key；
- `DEEPSEEK_BASE_URL`：默认 `https://api.deepseek.com`；
- `DEEPSEEK_MODEL`：默认 `deepseek-v4-flash`。

配置对象不会在字符串表示中显示 API Key。客户端创建和脱敏错误处理集中在 `src/deepseek_client.py`；概念联想和逻辑链推演的训练调用分别集中在 `src/divergent_training.py` 与 `src/convergent_training.py`；提示词和结构校验集中在 `src/prompts.py`、`src/response_models.py`；`app.py` 只负责页面和会话流程编排。

训练请求使用低温度、有限输出长度和 JSON Output，并设置超时。第 1 关在接口明确不支持 JSON Output 参数时，可移除该参数安全重试一次；第 2 关则直接改用本地安全回退。第 2 关只会为空响应或 500/503 临时服务器错误自动重试一次；认证、余额、限流、超时、非法 JSON 或普通参数错误都不会自动重复调用。当前没有建立 SQLite 数据表。

## 研究材料放在哪里

请把原始论文放到 `materials/` 文件夹中，例如：

```text
materials/基于科学问题提出的创造性思维测量和研究.docx
```

后续的科学情境题库、评价标准、分级提示规则和示例学生答案也放在该目录下，并按内容继续建立子文件夹。不要把含有真实学生姓名、学校、联系方式或其他隐私的信息提交到公开仓库。

本阶段的公开训练情境保存在：

```text
materials/scenarios/apple_browning.json
```

该文件只包含公开情境、两关任务、逻辑链格式占位符、步骤限制和基本元数据，不包含完整参考答案或教师隐藏逻辑链。

## 常见问题

### PowerShell 提示无法运行脚本

只为当前 PowerShell 窗口临时放宽策略，然后重新激活虚拟环境：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 找不到 `streamlit` 或出现 `ModuleNotFoundError`

确认已经激活 `.venv`，再重新安装依赖：

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

### 8501 端口被占用

改用另一个端口：

```powershell
python -m streamlit run app.py --server.port 8502
```

然后访问 `http://localhost:8502`。

### 没有 `py` 或 `python` 命令

请从 Python 官方安装程序安装 Python 3.11 或更新的稳定版本，并在安装时勾选“Add Python to PATH”，安装完成后重新打开 PowerShell。

### 没有 API Key

这是允许的正常状态，不影响首页运行。请按照“配置 DeepSeek API”章节在本机创建 `.env`，不要为了消除提示而把真实密钥写进代码或网页输入框。

### 出现 401 或“认证失败”

检查 `.env` 中的 `DEEPSEEK_API_KEY` 是否填写正确，等号两侧不要添加多余引号或空格。保存后完全停止并重新启动 Streamlit。

### 提示余额或额度不足

登录 DeepSeek 平台检查账户余额和可用额度。充值或额度恢复后，再点击连接测试。连接测试虽然很短，但仍可能产生少量费用。

### 请求过于频繁

等待一段时间后再测试，不要连续快速点击按钮。

### 请求超时或网络连接失败

确认电脑可以访问互联网，检查代理、防火墙或校园网络限制，然后重新测试。如果服务暂时繁忙，也可以稍后再试。

### 模型名称错误或不可用

确认 `.env` 中保持：

```dotenv
DEEPSEEK_MODEL=deepseek-v4-flash
```

不要使用已经停用的 `deepseek-chat` 或 `deepseek-reasoner`。

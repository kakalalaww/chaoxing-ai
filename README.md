# 超星学习通自动化 + WorkBuddy AI 答题（完整版）

Windows 下可直接运行的超星学习通自动刷课 / AI 答题项目。

仓库已经包含运行所需的全部程序：

- `chaoxing.exe`：上游 `Samueli924/chaoxing` v3.1.4
- `run_ai.exe`：本地 AI 答题适配器（预编译，无需 Python）
- `workbuddy/wb2api.exe`：内置 WorkBuddy2API，不再依赖 `D:\workbuddy2api`
- `workbuddy/auths/`：WorkBuddy 账号凭证
- `workbuddy/config.json`：内置 WorkBuddy 配置（仅监听 `127.0.0.1:7863`）

不需要再单独下载或启动其他项目。

## 特点

- 自动处理视频、文档、章节测验等任务
- 内置 WorkBuddy2API，没有外部 7863 服务时自动启动
- 本地答题适配代理 `127.0.0.1:7864`
  - 给答题请求追加严格的“只输出选项字母”规则
  - 把模型答案转换成“唯一选项文本”，兼容旧版 `chaoxing.exe`
  - 修复旧版把 `C` 误匹配成 `A`、多选题出现 `AABBCCDD` 的问题
- 单窗口同时处理刷课和答题，`jobs=4` 时最多 4 个章节并发
- `run_ai.exe` 已打包 Python 运行时，直接双击 `start.bat` 即可

## 目录结构

```text
.
├─ chaoxing.exe                 # 上游刷课程序（已包含）
├─ run_ai.exe                   # AI 答题适配器（已编译，推荐）
├─ run_ai.py                    # 适配器源码（可选，便于修改）
├─ start.bat                    # 启动全部服务
├─ stop.bat                     # 停止代理和刷课进程
├─ config.ini                   # 本地配置（不提交，含账号信息）
├─ config.example.ini           # 配置模板（已脱敏）
├─ cookies.txt                  # 可选 Cookie 登录（不提交）
├─ workbuddy/
│  ├─ wb2api.exe                # 内置 WorkBuddy2API
│  ├─ config.json               # 监听 127.0.0.1:7863，api_key 为空
│  ├─ auths/                    # WorkBuddy 账号凭证（敏感）
│  └─ README.md
├─ third_party/
│  ├─ chaoxing-LICENSE          # 上游 GPLv3
│  └─ NOTICE.md
├─ download_chaoxing.ps1        # 可选：更新上游 chaoxing.exe
├─ cache.json / chaoxing.log    # 运行时文件（不提交）
└─ README.md
```

## 前置条件

- Windows 10/11
- 不需要安装 Python（直接运行 `run_ai.exe`）
- 需要有效的学习通账号，以及仓库内 `workbuddy/auths/` 中可用的 WorkBuddy 账号

## 快速开始

### 1. 创建配置

```powershell
copy config.example.ini config.ini
```

编辑 `config.ini`：

- `[common]`
  - 填 `username` / `password`
  - 或设置 `use_cookies=true`，并把浏览器 Cookie 保存为 `cookies.txt`
  - `course_list` 填课程 ID，英文逗号分隔；留空会进入交互输入
  - `speed=2`、`jobs=4` 按需调整
- `[tiku]`
  - `provider=AI`
  - `endpoint=http://127.0.0.1:7864/v1`（保持本地适配代理，不要改成 7863）
  - `key=`：使用内置 WorkBuddy 时留空即可；如果改用外部 WorkBuddy，填它的 API Key
  - `model=cn:deepseek-v4-pro`（推荐，也可换其他模型）
  - `submit=true`、`cover_rate=0.9` 按需调整
  - `min_interval_seconds=3`

### 2. 启动

双击 `start.bat`，或在终端执行：

```powershell
.\start.bat
```

`start.bat` 会自动：

1. 检查 `127.0.0.1:7863`；没有可用 WorkBuddy 时启动内置 `workbuddy/wb2api.exe`
2. 启动本地答题代理 `127.0.0.1:7864`
3. 启动 `chaoxing.exe -c config.ini`
4. 遇到视频刷视频，遇到测验调用 AI 答题

进度看 `chaoxing.log`。

### 3. 停止

双击 `stop.bat`，或关闭 `start.bat` 窗口。`run_ai.exe` 退出时会自动停止它启动的内置 WorkBuddy。

## 单实例说明

- 不要同时开两个 `start.bat`：第二个会因为 `7864` 被占用而退出。
- 不要同一账号、同一课程开两个窗口：会抢 `cache.json`、`cookies.txt`、`chaoxing.log`，还可能重复提交。
- 一个窗口本身就会同时处理视频和答题；`jobs=4` 已经在并发章节。
- 需要并行时，只能按课程拆分目录/配置，并且只运行一个 AI 代理。

## 旧版 exe 的匹配修复

`chaoxing.exe` v3.1.4 的单选题校验会把带标点的 AI 答案判为“类型不符”并随机选；多选题又会把同一答案匹配到多个选项，出现 `AABBCCDD`。

`run_ai.py` 的处理方式：

1. 在 system 消息后追加答题规则，强制模型输出选项字母
2. 把模型答案映射到正确选项
3. 从正确选项中选出“只属于该选项”的短文本片段
4. 旧版 `is_subsequence` 只会命中唯一选项，从而正确回填 A/B/C/D

如果旧答案已经写入 `cache.json`，可能出现明显错误。停止程序后删除 `cache.json`，再重新启动即可。

## 常见问题

**7864 被占用 / 启动后立即退出**

已经有一个 `run_ai.exe` 在运行。执行 `stop.bat`，或结束占用 7864 的进程后再启动。

**7863 被占用但 WorkBuddy 不可用**

说明本机有旧的 WorkBuddy 服务占用端口但账号状态异常。先停止旧服务，或修复它的账号状态；`run_ai.exe` 不会强行抢占 7863。

**提示内置 WorkBuddy 启动失败**

检查 `workbuddy/config.json` 是否存在、`workbuddy/auths/` 是否有账号凭证。也可以手动运行：

```powershell
cd workbuddy
.\wb2api.exe
```

然后访问 `http://127.0.0.1:7863/panel/` 检查账号。

**AI 答题失败 / 随机选择**

检查 `chaoxing.log` 是否有 `类型与题目类型不符` 或 `无法解析大模型输出`；确认 WorkBuddy 账号未限流，并清理旧 `cache.json`。

**视频能刷，答题不动**

确认 `config.ini` 的 `provider=AI`，并且 `endpoint` 是 `http://127.0.0.1:7864/v1`，不是 `7863`。

## 安全

以下文件不要提交到公开仓库：

- `config.ini`（账号密码、API Key）
- `cookies.txt`
- `cache.json`
- `chaoxing.log`
- `workbuddy/auths/`（WorkBuddy 账号凭证）

本仓库是私有仓库。`workbuddy/config.json` 已设置为只监听 `127.0.0.1:7863` 且 `api_key` 为空，避免在局域网暴露。

## 可选：更新上游 chaoxing.exe

仓库已包含 v3.1.4。需要更新时：

```powershell
powershell -ExecutionPolicy Bypass -File .\download_chaoxing.ps1 -Proxy http://127.0.0.1:10808
```

不需要代理时传 `-Proxy ""`。

## 致谢与许可

- `chaoxing.exe` 来自 [`Samueli924/chaoxing`](https://github.com/Samueli924/chaoxing)，遵循 GPLv3；许可证见 `third_party/chaoxing-LICENSE`。
- WorkBuddy2API 二进制位于 `workbuddy/`，仅用于本机 OpenAI 兼容调用。
- `run_ai.py`、`run_ai.exe`、`start.bat`、`stop.bat`、`download_chaoxing.ps1` 使用 MIT License，见 `LICENSE`。

本项目仅供个人学习环境使用，请遵守学习通和 WorkBuddy 的服务条款。

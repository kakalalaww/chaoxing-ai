# 超星学习通自动化 + WorkBuddy AI 答题

Windows 下的超星学习通自动刷课 / AI 答题工作区。

核心是上游 [`Samueli924/chaoxing`](https://github.com/Samueli924/chaoxing) 的 `chaoxing.exe`，外加一个本地适配层 `run_ai.py`，把 WorkBuddy2API 的 OpenAI 兼容接口接到 chaoxing 的 AI 答题功能上。

## 特点

- 自动处理视频、文档、章节测验等任务
- 通过 WorkBuddy2API（默认 `127.0.0.1:7863`）调用大模型答题
- 本地适配代理 `127.0.0.1:7864`：
  - 给答题请求追加严格的“只输出选项字母”规则
  - 把模型答案转换成“唯一选项文本”，兼容旧版 `chaoxing.exe` 的匹配逻辑
  - 避免旧版把 `C` 误匹配成 `A`，以及多选题出现 `AABBCCDD` 这种重复串
- 单窗口同时处理刷课和答题，`jobs=4` 时最多 4 个章节并发

## 目录结构

```text
.
├─ chaoxing.exe                 # 上游程序（不提交，需自行下载）
├─ config.ini                   # 本地配置（不提交，含账号/密钥）
├─ config.example.ini           # 配置模板（提交，无敏感信息）
├─ cookies.txt                  # 可选 Cookie 登录（不提交）
├─ run_ai.py                    # 本地 AI 答题适配 + 启动器
├─ start.bat                    # 启动代理和 chaoxing.exe
├─ stop.bat                     # 停止代理及其 chaoxing 子进程
├─ download_chaoxing.ps1        # 下载上游 chaoxing.exe
└─ cache.json / chaoxing.log    # 运行时文件（不提交）
```

## 前置条件

- Windows 10/11
- Python 3.9+（`run_ai.py` 只用标准库，不需要 `pip install`）
- WorkBuddy2API 已启动并监听 `127.0.0.1:7863`，且有可用账号

## 快速开始

### 1. 下载 chaoxing.exe

仓库不包含上游二进制。使用脚本下载：

```powershell
powershell -ExecutionPolicy Bypass -File .\download_chaoxing.ps1 -Proxy http://127.0.0.1:10808
```

如果不需要代理，传 `-Proxy ""`。

也可以手动从 [上游 Release](https://github.com/Samueli924/chaoxing/releases) 下载 `chaoxing.zip`，把里面的 `chaoxing.exe` 放到本目录。

### 2. 创建配置

```powershell
copy config.example.ini config.ini
```

编辑 `config.ini`：

- `[common]`
  - 填 `username` / `password`
  - 或者设置 `use_cookies=true`，并把浏览器 Cookie 保存为 `cookies.txt`
  - `course_list` 填要学习的课程 ID，英文逗号分隔；留空会进入交互输入
  - `speed=2`、`jobs=4` 按需调整
- `[tiku]`
  - `provider=AI`
  - `endpoint=http://127.0.0.1:7864/v1`（保持本地适配代理，不要改成 7863）
  - `key=` 填 WorkBuddy2API 的 API Key
  - `model=cn:deepseek-v4-pro`（推荐；也可以换其他可用模型）
  - `submit=true`、`cover_rate=0.9` 按需调整
  - `min_interval_seconds=3`

### 3. 启动

双击 `start.bat`，或者在终端执行：

```powershell
.\start.bat
```

`start.bat` 会：

1. 启动 `run_ai.py` 本地答题代理（`127.0.0.1:7864`）
2. 启动 `chaoxing.exe -c config.ini`
3. 遇到视频就刷视频，遇到测验就调用 WorkBuddy AI 答题

进度看 `chaoxing.log`。

### 4. 停止

双击 `stop.bat`，或关闭 `start.bat` 窗口。

## 单实例说明

- 不要同时开两个 `start.bat`：第二个会因为 `7864` 被占用而退出。
- 不要同一账号、同一课程开两个窗口：会抢 `cache.json`、`cookies.txt`、`chaoxing.log`，还可能重复提交。
- 一个窗口本身就会同时处理视频和答题；`jobs=4` 已经在并发章节。
- 如果确实要并行，只能按课程拆分：不同目录 / 不同 `course_list`，并且只运行一个 AI 代理。

## 旧版 exe 的匹配问题

`chaoxing.exe` v3.1.4 的单选题校验会把带标点的 AI 答案判为“类型不符”，然后随机选；多选题又会把同一答案匹配到多个选项，出现 `AABBCCDD`。

`run_ai.py` 的处理方式：

1. 在发给模型的 system 消息后追加答题规则，强制输出选项字母
2. 拿到模型答案后，映射到正确选项
3. 从正确选项中选一个“只属于该选项”的短文本片段返回给旧版 exe
4. 旧版 `is_subsequence` 只会命中唯一选项，从而填对 A/B/C/D

如果之前用旧逻辑答过题，旧答案可能已经被写入 `cache.json`。遇到答案明显不对时，先停止程序，删除 `cache.json`，再重新启动。

## 常见问题

**7864 被占用 / 启动后立即退出**

已经有一个 `run_ai.py` 在运行。执行 `stop.bat`，或结束占用 7864 的 Python 进程后再启动。

**提示 WorkBuddy 反代不可用**

先启动 `D:\workbuddy2api\wb2api.exe`，确认 `http://127.0.0.1:7863/healthz` 返回可用账号。

**AI 答题失败 / 随机选择**

检查 `chaoxing.log` 中是否有 `类型与题目类型不符` 或 `无法解析大模型输出`；确认 WorkBuddy 账号未限流，并清理旧 `cache.json`。

**视频能刷，答题不动**

确认 `config.ini` 的 `provider=AI`，并且 `endpoint` 是 `http://127.0.0.1:7864/v1`，不是 `7863`。

## 安全

不要把以下文件提交到 Git：

- `config.ini`（账号密码、API Key）
- `cookies.txt`
- `cache.json`
- `chaoxing.log`
- `chaoxing.exe` / `chaoxing.zip`

仓库已通过 `.gitignore` 排除这些文件。

## 致谢与许可

- `chaoxing.exe` 来自 [`Samueli924/chaoxing`](https://github.com/Samueli924/chaoxing)，遵循 GPLv3；本仓库不包含该二进制。
- WorkBuddy2API 是独立项目，本仓库只通过 OpenAI 兼容接口调用。
- `run_ai.py`、`start.bat`、`stop.bat`、`download_chaoxing.ps1` 使用 MIT License，见 `LICENSE`。

本项目仅供个人学习环境使用，请遵守学习通和 WorkBuddy 的服务条款。

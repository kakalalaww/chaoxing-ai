#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local AI-answer adapter for chaoxing.exe.

It listens on 127.0.0.1:7864/v1 and forwards quiz requests to WorkBuddy2API
(127.0.0.1:7863/v1).  Before forwarding, it appends a strict answer-only
instruction.  After the response comes back, it maps the selected option to a
distinguishing text fragment that the old chaoxing.exe matcher can resolve back
to the correct A/B/C/D letter without random fallback or duplicate letters.

Normal mode starts chaoxing.exe -c config.ini automatically.  Use
--proxy-only to start just the HTTP proxy (for testing).
"""

from __future__ import annotations

import argparse
import configparser
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.ini")
CHAOXING_EXE = os.path.join(BASE_DIR, "chaoxing.exe")
WORKBUDDY_DIR = os.path.join(BASE_DIR, "workbuddy")
WORKBUDDY_EXE = os.path.join(WORKBUDDY_DIR, "wb2api.exe")

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 7864

UPSTREAM_BASE = "http://127.0.0.1:7863/v1"
UPSTREAM_CHAT = UPSTREAM_BASE + "/chat/completions"
UPSTREAM_MODELS = UPSTREAM_BASE + "/models"
UPSTREAM_HEALTH = "http://127.0.0.1:7863/healthz"

# Read from config.ini; keep the fallback empty so no key is committed.
DEFAULT_KEY = ""

_workbuddy_process = None

# Global request spacing and concurrency limit.  This avoids the race in the
# old AI client where several chapter threads can hit the API at the same time.
MIN_INTERVAL_SECONDS = 1.0
MAX_CONCURRENT_UPSTREAM = 2

_throttle_lock = threading.Lock()
_last_request_at = 0.0
_upstream_slots = threading.BoundedSemaphore(MAX_CONCURRENT_UPSTREAM)

ANSWER_RULE = """【答题模式·最高优先级】
当前请求是超星学习通答题任务，请严格按以下规则输出，覆盖前面的示例：
1. 题目选项按 A、B、C、D 顺序排列，即使选项文本前没有字母。
2. 单选题：Answer 数组只能有一个选项字母，例如 {"Answer":["C"]}。
3. 多选题：Answer 数组只能包含所有正确选项字母，例如 {"Answer":["A","C","D"]}。
4. 判断题：Answer 数组只能是 ["正确"] 或 ["错误"]。
5. 填空题/简答题：Answer 数组填写答案文本。
6. 只输出 JSON，不要输出选项原文、解释、Markdown 或任何多余内容。"""

_LABEL_RE = re.compile(r"^\s*[A-Za-z]\s*(?:[.、)）:：]\s*|\s+)")
_OPTION_HEAD_RE = re.compile(r"选项[：:]\s*(.*)$", re.S)
_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.S)


def read_api_key() -> str:
    try:
        parser = configparser.ConfigParser()
        parser.read(CONFIG_PATH, encoding="utf8")
        return parser.get("tiku", "key", fallback=DEFAULT_KEY).strip() or DEFAULT_KEY
    except Exception:
        return DEFAULT_KEY


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") in (None, "text"):
                    parts.append(str(item.get("text", "")))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    return "" if content is None else str(content)


def normalize_text(value) -> str:
    text = text_of(value).strip()
    text = _LABEL_RE.sub("", text)
    text = text.lower()
    text = re.sub(r"\s+", "", text, flags=re.UNICODE)
    text = re.sub(r"[^\w]+", "", text, flags=re.UNICODE)
    return text


def strip_code_fence(value: str) -> str:
    text = value.strip()
    match = _CODE_FENCE_RE.match(text)
    return match.group(1).strip() if match else text


def option_letter(index: int) -> str:
    return chr(ord("A") + index)


def safe_option_text(option: str) -> str:
    """Return option text without characters that the old exe uses as separators.

    chaoxing.exe v3.1.4 checks a single-choice answer with cut(), which splits
    on spaces, commas, dots, slashes, etc.  Removing those characters keeps the
    answer as one token while still being a subsequence of the real option, so
    study_work() can map it back to the correct option letter.
    """
    text = _LABEL_RE.sub("", text_of(option).strip())
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE)


def _old_is_subsequence(value: str, option: str) -> bool:
    """Same check as chaoxing.exe v3.1.4 study_work/is_subsequence."""
    iterator = iter(option.lower())
    return all(char in iterator for char in value.lower())


def _old_clean(value: str) -> str:
    """Approximate chaoxing.exe v3.1.4 clean_res for one answer item."""
    text = str(value)
    if len(text) > 1:
        text = re.sub(r"^[A-Za-z]\s*[.、:：)?）]?\s*", "", text)
    text = re.sub(r"[.,!?;:，。！？；：、]", "", text)
    return text.strip()


def unique_option_text(index: int, options: list[str]) -> str:
    """Choose a short piece of the correct option that matches only that option.

    The old exe's multiple-choice path does not stop after the first match: it
    appends every option whose text contains the answer as a subsequence.  A
    full option sentence can therefore produce answers like AABBCCDD.  We pick
    a distinguishing substring that is a subsequence of the correct option and
    of no other option, making the old matcher return exactly one letter.
    """
    target = safe_option_text(options[index])
    if not target:
        return target

    full_options = []
    for i, option in enumerate(options):
        raw = text_of(option).strip()
        if re.match(r"^[A-Za-z]\s", raw):
            full_options.append(raw)
        else:
            full_options.append(f"{option_letter(i)} {raw}")
    others = [option for i, option in enumerate(full_options) if i != index]

    lengths = list(range(4, len(target) + 1)) + [3, 2, 1]
    for length in lengths:
        if length <= 0 or length > len(target):
            continue
        for start in range(0, len(target) - length + 1):
            candidate = target[start:start + length]
            # A leading letter is stripped by the old clean_res.  Prefix '!'
            # (not a cut character) so clean_res removes only the '!'.
            answer_candidate = ("!" + candidate) if re.match(r"[A-Za-z]", candidate) else candidate
            cleaned = _old_clean(answer_candidate)
            if not cleaned:
                continue
            if any(_old_is_subsequence(cleaned, other) for other in others):
                continue
            if _old_is_subsequence(cleaned, full_options[index]):
                return answer_candidate

    return ("!" + target) if re.match(r"[A-Za-z]", target) else target


def option_answer_text(index: int, options: list[str]) -> str:
    if 0 <= index < len(options):
        return unique_option_text(index, options)
    return ""


def split_answer_items(value, options: list[str] | None = None) -> list[str]:
    text = text_of(value).strip()
    if not text:
        return []
    # "AC", "A,C", "A、C", "A C" -> individual letters.
    # Do not split ordinary words such as "Transformer" or "CNN"; otherwise
    # the first valid letter would be treated as an option letter.
    if re.fullmatch(r"[A-Za-z](?:\s*[,，、;；/|]?\s*[A-Za-z])*", text):
        letters = [c.upper() for c in text if c.isalpha()]
        if options:
            valid = {option_letter(i) for i in range(len(options))}
        else:
            valid = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        if len(letters) <= 6 and all(c in valid for c in letters):
            return letters
    return [text]


def to_letter(value, options: list[str]) -> str | None:
    text = text_of(value).strip()
    if not text:
        return None

    # A single letter such as "C", "C." or "C、"
    match = re.fullmatch(r"\s*([A-Za-z])\s*[.、)）:：]?\s*", text)
    if match:
        letter = match.group(1).upper()
        if not options or (ord(letter) - ord("A")) < len(options):
            return letter

    normalized = normalize_text(text)
    if not normalized:
        return None

    normalized_options = [normalize_text(option) for option in options]

    for index, option in enumerate(normalized_options):
        if option and normalized == option:
            return option_letter(index)

    for index, option in enumerate(normalized_options):
        if option and (normalized in option or option in normalized):
            return option_letter(index)

    best_index = None
    best_score = 0.0
    for index, option in enumerate(normalized_options):
        if not option:
            continue
        score = SequenceMatcher(None, normalized, option).ratio()
        if score > best_score:
            best_index = index
            best_score = score

    if best_index is not None and best_score >= 0.55:
        return option_letter(best_index)
    return None


def parse_quiz(messages: list) -> tuple[str, list[str]] | None:
    user_texts = []
    system_texts = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        content = text_of(message.get("content"))
        role = message.get("role")
        if role == "user":
            user_texts.append(content)
        elif role in ("system", "developer"):
            system_texts.append(content)

    user_text = "\n".join(user_texts)
    if "题目：" not in user_text:
        return None

    system_text = "\n".join(system_texts)
    if "多选题" in system_text:
        quiz_type = "multiple"
    elif "判断题" in system_text:
        quiz_type = "judgement"
    elif "填空题" in system_text or "简答题" in system_text:
        quiz_type = "completion"
    else:
        quiz_type = "single"

    options = []
    match = _OPTION_HEAD_RE.search(user_text)
    if match:
        for line in match.group(1).splitlines():
            line = line.strip()
            if line:
                options.append(line)

    return quiz_type, options


def inject_answer_rule(messages: list) -> None:
    insert_at = 0
    for index, message in enumerate(messages):
        if isinstance(message, dict) and message.get("role") in ("system", "developer"):
            insert_at = index + 1
        else:
            break
    messages.insert(insert_at, {"role": "system", "content": ANSWER_RULE})


def normalize_quiz_response(data: dict, quiz_type: str, options: list[str]) -> dict:
    try:
        choice = data["choices"][0]
        message = choice.get("message") or {}
    except (KeyError, IndexError, TypeError):
        return data

    raw_content = text_of(message.get("content"))
    cleaned = strip_code_fence(raw_content)

    answer = None
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            answer = parsed.get("Answer")
        elif isinstance(parsed, list):
            answer = parsed
    except Exception:
        match = _JSON_BLOCK_RE.search(cleaned)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, dict):
                    answer = parsed.get("Answer")
                elif isinstance(parsed, list):
                    answer = parsed
            except Exception:
                pass

    if answer is None:
        answer = [cleaned] if cleaned else []
    if isinstance(answer, str):
        answer = [answer]
    if not isinstance(answer, list):
        answer = [answer] if answer is not None else []
    answer = [text_of(item).strip() for item in answer if text_of(item).strip()]

    if quiz_type == "single":
        letter = None
        for item in answer:
            for part in split_answer_items(item, options):
                letter = to_letter(part, options)
                if letter:
                    break
            if letter:
                break
        if not letter and options:
            letter = to_letter(" ".join(answer), options)
        if letter:
            answer = [letter]
            if options:
                index = ord(letter) - ord("A")
                if 0 <= index < len(options):
                    safe_text = option_answer_text(index, options)
                    if safe_text:
                        answer = [safe_text]

    elif quiz_type == "multiple":
        letters = []
        for item in answer:
            for part in split_answer_items(item, options):
                letter = to_letter(part, options)
                if letter and letter not in letters:
                    letters.append(letter)
        if not letters and options:
            letter = to_letter(" ".join(answer), options)
            if letter:
                letters = [letter]
        if letters:
            letters = sorted(set(letters))
            if options:
                texts = []
                for letter in letters:
                    index = ord(letter) - ord("A")
                    if 0 <= index < len(options):
                        safe_text = option_answer_text(index, options)
                        if safe_text:
                            texts.append(safe_text)
                if texts:
                    answer = texts
                else:
                    answer = letters
            else:
                answer = letters

    elif quiz_type == "judgement":
        joined = " ".join(answer).strip()
        value = None
        if re.search(r"不正确|不对|错误|错|否|×|false|no", joined, re.IGNORECASE):
            value = "错误"
        elif re.search(r"正确|对|是|√|true|yes", joined, re.IGNORECASE):
            value = "正确"
        elif len(answer) == 1 and answer[0].strip().upper() in ("A", "B"):
            value = "正确" if answer[0].strip().upper() == "A" else "错误"
        if value:
            answer = [value]

    if answer:
        message["content"] = json.dumps({"Answer": answer}, ensure_ascii=False)
        choice["message"] = message
    return data


def throttle() -> None:
    global _last_request_at
    with _throttle_lock:
        now = time.monotonic()
        wait = _last_request_at + MIN_INTERVAL_SECONDS - now
        if wait > 0:
            time.sleep(wait)
        _last_request_at = time.monotonic()


def forward_chat(payload: dict, authorization: str) -> tuple[int, bytes, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": authorization,
    }
    retry_codes = {429, 500, 502, 503, 504}
    last = (502, b'{"error":{"message":"upstream unavailable"}}', "application/json")

    for attempt in range(3):
        request = Request(UPSTREAM_CHAT, data=body, headers=headers, method="POST")
        try:
            with urlopen(request, timeout=300) as response:
                return (
                    response.status,
                    response.read(),
                    response.headers.get_content_type() or "application/json",
                )
        except HTTPError as error:
            error_body = error.read()
            last = (
                error.code,
                error_body,
                error.headers.get_content_type() or "application/json",
            )
            if error.code in retry_codes and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            return last
        except (URLError, TimeoutError, OSError) as error:
            last = (
                502,
                json.dumps(
                    {"error": {"message": f"upstream connection failed: {error}"}},
                    ensure_ascii=False,
                ).encode("utf-8"),
                "application/json",
            )
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            return last
    return last


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "chaoxing-ai-proxy/1.0"

    def log_message(self, fmt, *args):  # noqa: A003 - keep console clean
        pass

    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, status: int, data: dict) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):  # noqa: N802
        if self.path.rstrip("/") == "/healthz":
            self._json(200, {"status": "ok", "service": "chaoxing-ai-proxy"})
            return

        if self.path.rstrip("/") in ("/v1/models", "/models"):
            authorization = self.headers.get("Authorization") or f"Bearer {read_api_key()}"
            request = Request(
                UPSTREAM_MODELS,
                headers={"Authorization": authorization, "Accept": "application/json"},
            )
            try:
                with urlopen(request, timeout=30) as response:
                    self._send(
                        response.status,
                        response.read(),
                        response.headers.get_content_type() or "application/json",
                    )
            except HTTPError as error:
                self._send(
                    error.code,
                    error.read(),
                    error.headers.get_content_type() or "application/json",
                )
            except Exception as error:
                self._json(502, {"error": {"message": str(error)}})
            return

        self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):  # noqa: N802
        if self.path.rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
            self._json(404, {"error": {"message": "not found"}})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            payload = json.loads(body)
        except Exception as error:
            self._json(400, {"error": {"message": f"invalid request: {error}"}})
            return

        messages = payload.get("messages")
        quiz = parse_quiz(messages) if isinstance(messages, list) else None
        if quiz:
            inject_answer_rule(messages)
            # chaoxing.exe always asks for a normal (non-stream) completion.
            payload["stream"] = False

        authorization = self.headers.get("Authorization") or f"Bearer {read_api_key()}"

        throttle()
        with _upstream_slots:
            status, response_body, content_type = forward_chat(payload, authorization)

        if quiz and status == 200:
            try:
                data = json.loads(response_body)
                quiz_type, options = quiz
                data = normalize_quiz_response(data, quiz_type, options)
                response_body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                try:
                    answer = data["choices"][0]["message"]["content"]
                except Exception:
                    answer = ""
                print(
                    f"[quiz] {quiz_type} options={len(options)} -> {answer[:100]}",
                    flush=True,
                )
            except Exception as error:
                print(f"[quiz] response normalize failed: {error}", flush=True)

        self._send(status, response_body, content_type)


def _health() -> tuple[bool, int, str]:
    try:
        with urlopen(UPSTREAM_HEALTH, timeout=5) as response:
            data = json.load(response)
        return True, int(data.get("healthy", 0)), ""
    except HTTPError as error:
        try:
            data = json.load(error)
            healthy = int(data.get("healthy", 0))
        except Exception:
            healthy = 0
        return False, healthy, f"HTTP {error.code}"
    except Exception as error:
        return False, 0, str(error)


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            return sock.connect_ex((host, port)) == 0
    except OSError:
        return False


def stop_workbuddy() -> None:
    global _workbuddy_process
    process = _workbuddy_process
    _workbuddy_process = None
    if process is None or process.poll() is not None:
        return
    print("[warn] 正在停止内置 WorkBuddy2API ...", flush=True)
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def ensure_upstream() -> bool:
    """Use an already-running WorkBuddy, or start the bundled wb2api.exe."""
    global _workbuddy_process

    ok, healthy, error = _health()
    if ok and healthy > 0:
        print(f"[ok] WorkBuddy 反代可用账号: {healthy}")
        return True

    if _port_open("127.0.0.1", 7863):
        print(
            "[error] 127.0.0.1:7863 已被占用，但 WorkBuddy 反代不可用"
            f"（{error or 'healthy=0'}）。请先停止旧服务或修复账号状态。"
        )
        return False

    if not os.path.isfile(WORKBUDDY_EXE):
        print(f"[error] 未找到内置 WorkBuddy 程序: {WORKBUDDY_EXE}")
        return False

    print("[ok] 未检测到外部 WorkBuddy，正在启动仓库内置 WorkBuddy2API ...")
    try:
        _workbuddy_process = subprocess.Popen([WORKBUDDY_EXE], cwd=WORKBUDDY_DIR)
    except Exception as exc:
        print(f"[error] 启动内置 WorkBuddy 失败: {exc}")
        _workbuddy_process = None
        return False

    deadline = time.time() + 30
    while time.time() < deadline:
        if _workbuddy_process.poll() is not None:
            print("[error] 内置 WorkBuddy 启动后立即退出，请检查 workbuddy/config.json 和 auths/。")
            _workbuddy_process = None
            return False
        ok, healthy, error = _health()
        if ok and healthy > 0:
            print(f"[ok] 内置 WorkBuddy 可用账号: {healthy}")
            return True
        time.sleep(0.5)

    print(f"[error] 内置 WorkBuddy 启动超时（{error or 'unknown'}）。")
    stop_workbuddy()
    return False


def start_server() -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), ProxyHandler)
    server.daemon_threads = True
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="chaoxing AI answer adapter")
    parser.add_argument(
        "--proxy-only",
        action="store_true",
        help="只启动本地答题代理，不启动 chaoxing.exe（用于测试）",
    )
    args = parser.parse_args()

    if not ensure_upstream():
        return 1

    try:
        server = start_server()
    except OSError as error:
        print(f"[error] 无法监听 {LISTEN_HOST}:{LISTEN_PORT}: {error}")
        print("        请先关闭占用该端口的程序，或检查是否已经启动过一个 run_ai.py。")
        stop_workbuddy()
        return 1

    print(f"[ok] 本地 AI 答题代理: http://{LISTEN_HOST}:{LISTEN_PORT}/v1")
    print("[ok] 上游: " + UPSTREAM_BASE)

    if args.proxy_only:
        print("[ok] proxy-only 模式，按 Ctrl+C 退出。")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            server.server_close()
            stop_workbuddy()
        return 0

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    if not os.path.isfile(CHAOXING_EXE):
        print(f"[error] 找不到 {CHAOXING_EXE}")
        server.shutdown()
        server.server_close()
        stop_workbuddy()
        return 1

    print("[ok] 启动 chaoxing.exe -c config.ini")
    process = subprocess.Popen(
        [CHAOXING_EXE, "-c", "config.ini"],
        cwd=BASE_DIR,
    )

    try:
        exit_code = process.wait()
    except KeyboardInterrupt:
        print("[warn] 正在停止 chaoxing.exe ...")
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        exit_code = 130
    finally:
        server.shutdown()
        server.server_close()
        stop_workbuddy()

    print(f"[ok] chaoxing.exe 已退出，代码: {exit_code}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())

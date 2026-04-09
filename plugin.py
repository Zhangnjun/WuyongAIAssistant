import os
import json
import re
import time
import requests
from collections import defaultdict, deque

from util.msg import Msg
from util.api.by_token.send_msg import send_msg
from classifier import classify_issue, preprocess_user_text
from code_search import search_local_code
from prompt_builder import build_system_prompt, build_domain_prompt
from router import build_clarify_answer

os.environ["ROMA_LLM_URL"] = "http://onlineservice.cn-southwest-2.roma.huawei.com:8088/v2/infer/335130f2-da2a-4c9a-9638-7ce63e96d6e5/v1/chat/completions"
os.environ["ROMA_LLM_TOKEN"] = "mdWQY_17LsGsvbudb8kZ0UpjRA90Xn1YVD4NGxM8knl2lnrCLPGTgz738fGmdl52tDeuaPkCRqQzY-SUaYr6bQ"
os.environ["ROMA_LLM_MODEL"] = "qwen3.5"

ROMA_LLM_URL = os.getenv("ROMA_LLM_URL", "").strip()
ROMA_LLM_TOKEN = os.getenv("ROMA_LLM_TOKEN", "").strip()
ROMA_LLM_MODEL = os.getenv("ROMA_LLM_MODEL", "qwen3.5").strip()

REQUEST_TIMEOUT = 15
CONTEXT_STORE_FILE = os.getenv(
    "ROMA_CONTEXT_STORE_FILE",
    os.path.join(os.path.dirname(__file__), ".conversation_store.json")
)

# 每个用户保留最近 3 轮对话（1轮 = user + assistant）
# 因此最多缓存 6 条 message
MAX_HISTORY_ROUNDS = 3
MAX_HISTORY_MESSAGES = MAX_HISTORY_ROUNDS * 2

# 简单内存会话缓存：
# key 建议按 sender / receiver / 会话id 来区分
CONVERSATION_STORE = defaultdict(lambda: deque(maxlen=MAX_HISTORY_MESSAGES))


def log_debug(tag: str, message: str):
    if os.getenv("PLUGIN_DEBUG", "1") == "1":
        print(f"[{tag}] {message}")


def load_context_store():
    if not os.path.exists(CONTEXT_STORE_FILE):
        return

    try:
        with open(CONTEXT_STORE_FILE, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
    except Exception as e:
        log_debug("CTX", f"load context store failed: {e}")
        return

    if not isinstance(raw_data, dict):
        return

    for session_key, messages in raw_data.items():
        if not isinstance(messages, list):
            continue
        for item in messages[-MAX_HISTORY_MESSAGES:]:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = item.get("content")
            if role in {"user", "assistant", "system"} and isinstance(content, str):
                CONVERSATION_STORE[session_key].append({
                    "role": role,
                    "content": content
                })


def persist_context_store():
    serializable = {
        session_key: list(messages)[-MAX_HISTORY_MESSAGES:]
        for session_key, messages in CONVERSATION_STORE.items()
        if messages
    }
    try:
        with open(CONTEXT_STORE_FILE, "w", encoding="utf-8") as f:
            json.dump(serializable, f, ensure_ascii=False)
    except Exception as e:
        log_debug("CTX", f"persist context store failed: {e}")


load_context_store()


def check_config():
    if not ROMA_LLM_URL:
        raise ValueError("缺少环境变量 ROMA_LLM_URL")
    if not ROMA_LLM_TOKEN:
        raise ValueError("缺少环境变量 ROMA_LLM_TOKEN")


def build_headers():
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {ROMA_LLM_TOKEN}"
    }


def get_session_key(msg: Msg) -> str:
    """
    先尽量按发送方区分会话。
    如果你的 Msg 里有更稳定的会话字段，比如 conversation_id / chat_id / group_id，
    可以优先替换成那个字段。
    """
    candidates = [
        getattr(msg, "conversation_id", None),
        getattr(msg, "chat_id", None),
        getattr(msg, "session_id", None),
        getattr(msg, "group_id", None),
        getattr(msg, "room_id", None),
    ]
    for value in candidates:
        if value:
            return str(value)

    sender = (
        getattr(msg, "sender", None)
        or getattr(msg, "from_user", None)
        or getattr(msg, "fromid", None)
        or getattr(msg, "user_id", None)
        or getattr(msg, "uid", None)
        or ""
    )
    receiver = (
        getattr(msg, "receiver", None)
        or getattr(msg, "to_user", None)
        or getattr(msg, "toid", None)
        or ""
    )

    if not sender and isinstance(getattr(msg, "params", None), (tuple, list)):
        params = getattr(msg, "params")
        if len(params) >= 3:
            sender = params[1] or sender
            receiver = params[2] or receiver

    key = f"{sender}__{receiver}".strip("_")
    return key or "default_session"


def build_messages(session_key: str, user_text: str, route: dict = None, code_context: str = "") -> list:
    history = list(CONVERSATION_STORE[session_key])
    route = route or {}

    system_prompt = build_system_prompt() + build_domain_prompt(route, code_context)
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(history)

    final_user_text = (
        "请直接用中文回答下面问题，只输出最终答案。\n"
        "如果问题依赖上一轮上下文，请基于历史对话补全指代。\n"
        "不要输出 Thinking Process、规则说明或任何中间过程。\n"
        f"问题：{user_text}\n"
        "回答："
    )
    messages.append({"role": "user", "content": final_user_text})

    log_debug("CTX", f"session={session_key}, history before request = {history}")
    return messages


def build_payload(session_key: str, user_text: str, route: dict = None, code_context: str = "") -> dict:
    payload = {
        "model": ROMA_LLM_MODEL,
        "messages": build_messages(session_key, user_text, route=route, code_context=code_context),
        "stream": False,
        "temperature": 0.2,
        "max_tokens": 320
    }
    extra_body = os.getenv("ROMA_LLM_EXTRA_BODY", "").strip()
    if extra_body:
        try:
            parsed = json.loads(extra_body)
            if isinstance(parsed, dict):
                payload.update(parsed)
        except Exception as e:
            log_debug("LLM", f"failed to parse ROMA_LLM_EXTRA_BODY: {e}")

    log_debug("LLM", f"payload messages = {payload['messages']}")
    return payload

def clean_llm_output(text: str) -> str:
    if not text:
        return ""

    text = re.sub(r"(?is)<think>.*?</think>", "", text).strip()

    bad_markers = [
        "analyze the request",
        "evaluate input",
        "determine the appropriate response",
        "formulate response",
        "drafting the response",
        "final check",
        "final polish",
        "self-correction",
        "final output generation",
        "my role:",
        "role:",
        "length:",
        "condition:",
        "priority:",
        "constraints:",
        "2-4 sentences",
        "2 to 4 sentences",
        "if user info is insufficient",
        "self-introduction",
        "analysis",
        "thought process",
        "prompts",
        "规则",
        "提示词",
        "自我介绍",
        "分析过程",
        "思考过程",
        "长度要求",
        "条件限制"
    ]

    lower_all = text.lower()
    hit_count = sum(1 for m in bad_markers if m in lower_all)

    # 命中多个 marker，直接视为 prompt echo
    if hit_count >= 2:
        return ""

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    filtered = []

    for line in lines:
        lower = line.lower()

        if any(marker in lower for marker in bad_markers):
            continue

        filtered.append(line)

    if not filtered:
        return ""

    chinese_lines = [
        line for line in filtered
        if any("\u4e00" <= ch <= "\u9fff" for ch in line)
    ]
    if chinese_lines:
        return "\n".join(chinese_lines)

    return "\n".join(filtered)


def parse_response(data: dict) -> str:
    try:
        raw_text, reasoning_text = extract_response_text(data)
        log_debug("LLM", f"raw answer text = {raw_text!r}")
        if reasoning_text:
            log_debug("LLM", f"reasoning text = {reasoning_text[:300]!r}")

        cleaned = clean_llm_output(raw_text)
        if cleaned:
            return cleaned

        fallback = extract_final_answer_from_reasoning(reasoning_text or raw_text)
        return clean_llm_output(fallback)

    except Exception:
        log_debug("LLM", f"raw response = {repr(data)}")
        return ""

def is_bad_llm_output(text: str) -> bool:
    if not text:
        return True

    lower = text.lower()

    bad_markers = [
        "thinking process",
        "analyze the request",
        "evaluate input",
        "determine the appropriate response",
        "formulate response",
        "drafting the response",
        "final check",
        "constraint:",
        "constraints:",
        "my role:",
        "role:",
        "length:",
        "condition:",
        "priority:"
    ]

    hit_count = sum(1 for m in bad_markers if m in lower)
    return hit_count >= 1

def call_roma_llm_retry_only_answer(user_text: str) -> str:
    check_config()
    headers = build_headers()

    payload = {
        "model": ROMA_LLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": build_system_prompt()
            },
            {
                "role": "user",
                "content": (
                    "请直接给出最终中文答案，不要输出Thinking Process，不要输出分析步骤。\n"
                    f"问题：{user_text}\n"
                    "答案："
                )
            }
        ],
        "stream": False,
        "temperature": 0.1,
        "max_tokens": 128
    }

    log_debug("LLM][RETRY", f"payload messages = {payload['messages']}")

    response = requests.post(
        ROMA_LLM_URL,
        headers=headers,
        json=payload,
        timeout=REQUEST_TIMEOUT
    )
    response.raise_for_status()

    data = response.json()
    raw_text, reasoning_text = extract_response_text(data)
    log_debug("LLM][RETRY", f"raw answer text = {raw_text!r}")
    if reasoning_text:
        log_debug("LLM][RETRY", f"reasoning text = {reasoning_text[:300]!r}")

    text = clean_llm_output(raw_text)
    if text:
        return text

    fallback = extract_final_answer_from_reasoning(reasoning_text or raw_text)
    return clean_llm_output(fallback)

def save_context(session_key: str, user_text: str, assistant_text: str):
    if user_text:
        CONVERSATION_STORE[session_key].append({
            "role": "user",
            "content": user_text
        })
    if assistant_text:
        CONVERSATION_STORE[session_key].append({
            "role": "assistant",
            "content": assistant_text
        })
    persist_context_store()
    log_debug("CTX", f"saved session={session_key}, size={len(CONVERSATION_STORE[session_key])}")


def extract_text_from_content_blocks(content) -> str:
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            if not isinstance(item, dict):
                continue
            block_type = str(item.get("type", "")).lower()
            if block_type in {"reasoning", "thinking"}:
                continue
            for key in ("text", "content", "value", "output_text"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value)
                    break
        return "\n".join(parts).strip()

    if isinstance(content, dict):
        for key in ("text", "content", "value", "output_text"):
            value = content.get(key)
            if isinstance(value, str) and value.strip():
                return value

    return ""


def extract_reasoning_text(message: dict) -> str:
    candidates = [
        message.get("reasoning_content"),
        message.get("reasoning"),
        message.get("thinking"),
    ]
    for value in candidates:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, list):
            text = extract_text_from_content_blocks(value)
            if text:
                return text

    content = message.get("content")
    if isinstance(content, list):
        parts = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if str(item.get("type", "")).lower() not in {"reasoning", "thinking"}:
                continue
            for key in ("text", "content", "value", "output_text"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value)
                    break
        if parts:
            return "\n".join(parts).strip()
    return ""


def extract_response_text(data: dict):
    choices = data.get("choices") or []
    if not choices:
        return "", ""

    message = choices[0].get("message") or {}
    content = extract_text_from_content_blocks(message.get("content"))
    if not content:
        content = (
            message.get("output_text")
            or choices[0].get("text")
            or data.get("output_text")
            or ""
        )
    if not isinstance(content, str):
        content = str(content)

    reasoning_text = extract_reasoning_text(message)
    return content.strip(), reasoning_text.strip()


def extract_final_answer_from_reasoning(text: str) -> str:
    if not text:
        return ""

    cleaned = re.sub(r"(?is)^thinking process:\s*", "", text).strip()
    patterns = [
        r"(?is)(?:final answer|answer|最终答案|回答)[:：]\s*(.+)$",
        r"(?is)(?:therefore|so|综上|因此)[，,:：]?\s*(.+)$",
    ]
    for pattern in patterns:
        match = re.search(pattern, cleaned)
        if match:
            candidate = match.group(1).strip()
            if candidate:
                return candidate

    lines = [line.strip(" -*0123456789.").strip() for line in cleaned.splitlines() if line.strip()]
    chinese_lines = [line for line in lines if any("\u4e00" <= ch <= "\u9fff" for ch in line)]
    if chinese_lines:
        return chinese_lines[-1]
    if lines:
        return lines[-1]
    return ""


def build_degraded_answer(user_text: str) -> str:
    if len(user_text) <= 18:
        return f"我暂时没拿到模型的最终答案。你可以换一种更具体的问法，比如补充你想了解的方面：{user_text} 的功能、优缺点、适用场景。"
    return "我暂时没拿到模型的最终答案。请换一种更具体的问法，或者把问题拆成一句更明确的话再试。"


def call_roma_llm(session_key: str, user_text: str, route: dict = None, code_context: str = "") -> str:
    check_config()
    headers = build_headers()
    payload = build_payload(session_key, user_text, route=route, code_context=code_context)

    t0 = time.time()
    log_debug("LLM", f"start request, session={session_key}, user_text={user_text!r}")

    response = requests.post(
        ROMA_LLM_URL,
        headers=headers,
        json=payload,
        timeout=REQUEST_TIMEOUT
    )

    t1 = time.time()
    log_debug("LLM", f"http status={response.status_code}, cost={t1 - t0:.3f}s")

    response.raise_for_status()

    data = response.json()
    t2 = time.time()
    log_debug("LLM", f"json parsed, total_cost={t2 - t0:.3f}s")

    return parse_response(data)


def is_greeting(text: str) -> bool:
    return text.lower() in {"hi", "hello", "你好", "您好", "嗨", "哈喽"}


def is_too_short_and_ambiguous(text: str) -> bool:
    stripped = text.strip()
    return stripped in {"1", "2", "3", "嗯", "哦", "在吗", "ok", "OK"}


def handle(msg: Msg):
    user_text = (
        getattr(msg, "params", None)
        or getattr(msg, "text", None)
        or getattr(msg, "content", None)
        or ""
    )

    if not isinstance(user_text, str):
        user_text = str(user_text)

    user_text = preprocess_user_text(user_text)
    receiver = getattr(msg, "receiver", None)
    session_key = get_session_key(msg)
    log_debug("CTX", f"resolved session_key={session_key}")

    if not user_text or user_text == "/刘浩存的圈外男友的运维小助手":
        welcome_text = (
            "欢迎使用刘浩存圈外男友的运维小助手。\n"
            "请描述您需要查询或处理的问题，例如：服务器状态、故障排查、配置查询。"
        )
        send_msg(welcome_text, receiver)
        return

    if is_greeting(user_text):
        answer = "您好，我是刘浩存圈外男友的运维小助手。请问有什么可以帮您？"
        send_msg(answer, receiver)
        save_context(session_key, user_text, answer)
        return

    if is_too_short_and_ambiguous(user_text):
        answer = "您好，您提供的信息不足。请补充说明您需要我协助处理的具体事项。"
        send_msg(answer, receiver)
        save_context(session_key, user_text, answer)
        return

    try:
        route = classify_issue(user_text)
        log_debug("ROUTE", f"route={route}")

        if route.get("needs_clarify"):
            answer = build_clarify_answer(route)
            send_msg(answer, receiver)
            save_context(session_key, user_text, answer)
            return

        code_context = ""
        if route.get("should_search_code"):
            code_context = search_local_code(user_text, log_debug=log_debug)
            log_debug("CODE", f"code_context={code_context[:500]!r}")

        answer = call_roma_llm(session_key, user_text, route=route, code_context=code_context)

        if not answer:
            log_debug("LLM", "first response invalid, retrying...")
            answer = call_roma_llm_retry_only_answer(user_text)

        if not answer:
            answer = build_degraded_answer(user_text)

        send_msg(answer, receiver)
        save_context(session_key, user_text, answer)

    except requests.exceptions.Timeout:
        answer = "调用模型超时，请稍后重试。"
        send_msg(answer, receiver)
    except requests.exceptions.HTTPError as e:
        log_debug("LLM", f"http error: {e}")
        send_msg("调用模型失败，请稍后重试。", receiver)
    except requests.exceptions.RequestException as e:
        log_debug("LLM", f"request exception: {e}")
        send_msg("调用模型失败，请稍后重试。", receiver)
    except Exception as e:
        log_debug("SYS", f"unexpected exception: {e}")
        send_msg("系统异常，请稍后重试。", receiver)


if __name__ == "__main__":
    from util.debug.debug import debug_handle
    user_input = "/"
    debug_handle(handle, user_input)

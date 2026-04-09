import re


def classify_issue(user_text: str) -> dict:
    text = (user_text or "").strip()
    lower = text.lower()

    category = "general_ops"
    intent = "troubleshoot"
    needs_clarify = False
    should_search_code = False
    should_search_knowledge = True

    guide_keywords = ["怎么", "如何", "步骤", "教程", "调用模型", "部署模型", "怎么调", "怎样调用"]
    scheduling_keywords = ["调度失败", "下发失败", "部署失败", "镜像拉取失败", "pod pending", "资源不足", "挂载失败"]
    model_keywords = ["模型有问题", "模型异常", "模型加载失败", "tokenizer", "权重", "推理异常", "输出异常"]
    code_keywords = ["internal error", "500", "exception", "nullpointer", "stack trace", "traceback", "报内部错误", "内部错误"]
    image_keywords = ["截图", "图片", "见图", "如图", ".png", ".jpg", ".jpeg"]

    if any(keyword in text for keyword in guide_keywords):
        category = "usage_guide"
        intent = "guide"
    elif any(keyword in text for keyword in scheduling_keywords):
        category = "dispatch_failure"
    elif any(keyword in text for keyword in model_keywords):
        category = "model_issue"
    elif any(keyword in lower for keyword in code_keywords):
        category = "code_runtime_issue"
        should_search_code = True
    elif "调用" in text or "请求" in text or "接口" in text or "报错" in text:
        category = "invoke_failure"

    if any(keyword in lower for keyword in code_keywords):
        should_search_code = True

    if any(keyword in text for keyword in image_keywords):
        intent = "image_troubleshoot"

    if len(text) <= 8 and category not in {"usage_guide"}:
        needs_clarify = True

    return {
        "category": category,
        "intent": intent,
        "needs_clarify": needs_clarify,
        "should_search_code": should_search_code,
        "should_search_knowledge": should_search_knowledge,
    }


def preprocess_user_text(user_text: str) -> str:
    text = (user_text or "").strip()
    return re.sub(r"\s+", " ", text)

def build_system_prompt() -> str:
    return (
        "你是运维小助手。"
        "请直接输出最终中文答案。"
        "不要输出 Thinking Process、思考过程、分析步骤、规则说明。"
        "如果用户问题依赖上文，请结合历史对话回答。"
    )


def build_domain_prompt(route: dict, code_context: str) -> str:
    category = route.get("category", "general_ops")
    intent = route.get("intent", "troubleshoot")

    prompt = [
        "你是面向推理平台的运维排障助手。",
        "你的目标是先理解用户问题，再给出稳定、可执行的结论。",
        "优先按以下类别判断：调用报错、调度失败、模型问题、使用指导、代码内部错误。",
        "回答时禁止编造不存在的日志、接口、文件或结论。",
        "如果证据不足，请明确写出“需要补充的信息”。",
    ]

    if intent == "guide":
        prompt.append("当前请求更像新手指导，请输出分步骤操作，每一步说明预期结果和失败后查什么。")
    else:
        prompt.append("当前请求更像故障排查，请输出：问题判断、可能原因、排查步骤、归属判断、需要补充的信息。")

    if category == "dispatch_failure":
        prompt.append("重点关注资源不足、镜像拉取、网络、挂载、调度约束、配置错误。")
    elif category == "model_issue":
        prompt.append("重点区分平台问题与业务模型问题，避免把模型问题误判为平台故障。")
    elif category in {"invoke_failure", "code_runtime_issue"}:
        prompt.append("重点关注接口入参、鉴权、超时、异常处理、下游依赖和 500/internal error。")

    if code_context:
        prompt.append("下面附带了本地代码检索结果，只能基于这些检索结果做有限推断，必须说明判断依据来自代码检索。")
        prompt.append(f"代码检索结果：\n{code_context}")

    return "".join(prompt)

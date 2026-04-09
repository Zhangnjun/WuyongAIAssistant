def build_clarify_answer(route: dict) -> str:
    category = route.get("category")
    if category == "code_runtime_issue":
        return "我先判断这是接口内部错误，但信息还不够。请补充接口名、请求参数、报错时间、返回体或日志片段，我再帮你结合代码继续定位。"
    if category == "dispatch_failure":
        return "我先判断这是调度失败类问题。请补充任务名、环境、失败阶段，以及调度报错或事件信息，我再继续定位。"
    if category == "model_issue":
        return "我先判断这是模型问题。请补充模型名、框架、报错信息，以及是加载失败还是推理结果异常。"
    return "当前信息还不够。请至少补充现象、报错内容、接口或任务名、发生环境中的任意两项，我再继续判断。"

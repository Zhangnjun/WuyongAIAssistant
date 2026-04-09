# 运维小助手

面向推理平台场景的运维问答插件雏形。

它当前的目标不是做一个完整运维平台，而是先把常见问答排障流程跑通：

1. 接收用户问题
2. 判断问题属于哪一类
3. 必要时搜索本地代码
4. 组合运维场景提示词
5. 调用大模型返回排查结论

## 当前能力

- 基础多轮上下文
- 运维问题粗分类
- 信息不足时追问
- 本地代码关键词搜索
- 面向推理平台的提示词增强
- 基础输出清洗

当前更像一个“轻量编排的问答入口”，还不是完整的智能排障系统。

## 适用场景

- 部署成功但调用报错
- 部署下发过程中调度失败
- 模型本身加载或推理异常
- `internal error` / `500` 这类需要结合代码初步判断的问题
- 新同学询问“如何调用模型”“如何排查”

## 文件说明

- [`plugin.py`](plugin.py)
  - 插件主入口
  - 负责接收消息、读取会话、调用分类和路由、触发大模型请求、发送回复
  - 当前唯一直接和外部消息系统耦合的文件

- [`classifier.py`](classifier.py)
  - 负责对用户问题做粗分类
  - 当前支持调用报错、调度失败、模型问题、使用指导、代码内部错误
  - 同时负责判断是否需要先追问、是否触发代码检索

- [`code_search.py`](code_search.py)
  - 负责从用户输入中提取关键词
  - 使用 `rg` 在本地项目中搜索代码、异常文案、错误码、接口名
  - 主要服务于 `internal error`、`500`、异常栈场景

- [`prompt_builder.py`](prompt_builder.py)
  - 负责构建系统提示词
  - 根据问题类型切换回答策略
  - 在命中代码检索时，把代码搜索结果注入给模型

- [`router.py`](router.py)
  - 负责在信息不足时生成追问文案
  - 当前只是一个很轻量的追问路由器

- [`GAP_ANALYSIS.md`](GAP_ANALYSIS.md)
  - 记录当前缺口和后续规划

## 当前处理流程

```mermaid
flowchart TD
    A["用户消息"] --> B["plugin.py"]
    B --> C["classifier.py 分类"]
    C --> D{"是否信息不足"}
    D -- 是 --> E["router.py 生成追问"]
    D -- 否 --> F{"是否需要代码检索"}
    F -- 是 --> G["code_search.py 搜代码"]
    F -- 否 --> H["跳过代码检索"]
    G --> I["prompt_builder.py 构建提示词"]
    H --> I
    I --> J["调用大模型"]
    J --> K["清洗输出并回复用户"]
```

## 依赖

- Python 3.11+
- `requests`
- `rg`，用于本地代码搜索

安装 Python 依赖：

```bash
pip install -r requirements.txt
```

## 运行前提

这个仓库当前不是一个独立可运行的通用 Python 项目，它依赖外部宿主环境提供：

- `util.msg.Msg`
- `util.api.by_token.send_msg.send_msg`

也就是说，这个仓库更适合作为你现有插件/机器人体系中的一个模块，而不是直接单独启动的服务。

## 当前还缺什么

这些能力还没有落地：

- 图片 OCR 和截图报错识别
- FAQ / SOP / 历史工单知识库检索
- 重复问题命中
- Git diff / 最近变更分析
- 真正的编排器
- 更细粒度的问题分类树
- 平台侧 / 业务侧归属判断规则
- 自动追问缺失字段
- 结构化日志或监控接入

详细规划见 [`GAP_ANALYSIS.md`](GAP_ANALYSIS.md)。

## 推荐阅读顺序

1. [`plugin.py`](plugin.py)
2. [`classifier.py`](classifier.py)
3. [`code_search.py`](code_search.py)
4. [`prompt_builder.py`](prompt_builder.py)
5. [`router.py`](router.py)

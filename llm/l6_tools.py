import json
import math

from pathlib import Path

from llm.client import client, MODEL

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, Field

from expsum.loader import ResultFileError, load_csv

from expsum.loader import load_csv
from expsum.aggregate import summarize_results
from expsum.formatter import format_markdown


# 当前项目根目录
PROJECT_ROOT = Path(__file__).resolve().parents[1]

# 只允许读取 examples 目录中的 CSV
EXAMPLES_DIR = (PROJECT_ROOT / "examples").resolve()

def resolve_example_csv(path: str) -> Path:
    """解析 CSV 文件路径，并检查文件访问范围和扩展名。"""

    # 1. 确定 CSV 文件路径
    requested_path = Path(path)

    if requested_path.is_absolute():
        csv_path = requested_path.resolve()
    else:
        csv_path = (PROJECT_ROOT / requested_path).resolve()

    # 2. 检查文件是否位于 examples 目录中
    if not csv_path.is_relative_to(EXAMPLES_DIR):
        raise ValueError("只允许读取 examples 目录中的文件")

    # 3. 检查文件扩展名
    if csv_path.suffix.lower() != ".csv":
        raise ValueError("只支持 CSV 文件")

    return csv_path

def summarize_csv(path: str) -> str:
    """读取实验结果 CSV，并返回 Markdown 汇总表格。"""

    # 1. 解析并校验 CSV 文件路径
    csv_path = resolve_example_csv(path)

    # 2. 读取 CSV
    results = load_csv(csv_path)

    if not results:
        return "CSV 文件中没有实验数据。"

    # 3. 计算均值和标准差
    summary = summarize_results(results)

    # 4. 生成 Markdown 表格
    table = format_markdown(summary)

    return table


def best_method(
    path: str,
    metric: str,
    higher_is_better: bool
) -> str:
    """根据指定指标的均值，返回表现最好的实验方法。"""

    # 1. 解析并校验 CSV 路径
    csv_path = resolve_example_csv(path)

    # 2. 读取实验数据
    results = load_csv(csv_path)

    if not results:
        return "CSV 文件中没有实验数据。"

    # 3. 计算各方法的统计结果
    summary = summarize_results(results)

    # 4. 清理指标名称
    metric = metric.strip()

    if not metric:
        raise ValueError("指标名称不能为空")

    # 5. 提取各方法在指定指标上的均值
    candidates = []
    missing_methods = []

    for method, metrics in summary.items():
        if metric not in metrics:
            missing_methods.append(method)
            continue

        mean = metrics[metric].mean

        if not math.isfinite(mean):
            raise ValueError(f"{method} 的 {metric} 均值不是有限数值")

        candidates.append((method, mean))

    # 6. 检查是否存在可比较的数据
    if not candidates:
        raise ValueError(f"未找到指标：{metric}")

    # 7. 根据指标方向寻找最优结果
    if higher_is_better:
        best = max(candidates, key=lambda item: item[1])
        direction = "越大越好"
    else:
        best = min(candidates, key=lambda item: item[1])
        direction = "越小越好"

    best_score = best[1]

    # 8. 保留所有均值完全相等的最优方法
    best_names = [
        method
        for method, mean in candidates
        if mean == best_score
    ]

    # 9. 生成输出结果
    output = (
        f"指标：{metric}\n"
        f"比较方向：{direction}\n"
        f"最优方法：{', '.join(best_names)}\n"
        f"指标均值：{best_score:.3f}"
    )

    if missing_methods:
        output += (
            f"\n未参与比较（缺少该指标）："
            f"{', '.join(missing_methods)}"
        )

    return output


class SummarizeArgs(BaseModel):
    model_config = {"extra": "forbid"}

    path: str = Field(description="CSV 文件路径，例如 examples/result.csv")


class BestMethodArgs(BaseModel):
    model_config = {"extra": "forbid"}

    path: str = Field(
        description="CSV 文件路径，例如 examples/result.csv"
    )

    metric: str = Field(
        min_length=1,
        description="需要比较的实验指标，例如 EN、SSIM"
    )

    higher_is_better: bool = Field(
        strict=True,
        description="True 表示指标越大越好，False 表示越小越好"
    )


@dataclass
class Tool:
    function: Callable[..., str]
    args_model: type[BaseModel]
    description: str



TOOLS: dict[str, Tool] = {
    "summarize_csv": Tool(
        function=summarize_csv,
        args_model=SummarizeArgs,
        description=(
            "读取实验结果 CSV，按方法计算各指标的"
            "均值和标准差，返回 Markdown 表格。"
        ),
    ),
    "best_method": Tool(
        function=best_method,
        args_model=BestMethodArgs,
        description=(
            "根据指定实验指标的均值寻找最优方法。"
            "支持越大越好和越小越好两种比较方向，"
            "返回最优方法名称及其指标均值。"
        ),
    ),
}



def build_tool_schemas(tools: dict[str, Tool]) -> list[dict]:
    """根据注册表生成发给模型的工具说明。"""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": tool.description,
                "parameters": tool.args_model.model_json_schema(),
            },
        }
        for name, tool in tools.items()
    ]


TOOL_SCHEMAS = build_tool_schemas(TOOLS)


def execute_tool_call(tool_call) -> str:
    """解析、校验并执行模型请求的工具。"""
    name = tool_call.function.name
    if name not in TOOLS:
        raise ValueError(f"未知工具：{name}")
    tool = TOOLS[name]

    raw_args = json.loads(tool_call.function.arguments)
    args = tool.args_model.model_validate(raw_args)
    return tool.function(**args.model_dump())



def run_agent(messages):
    """执行完整的 Function Calling 流程。"""

    # 最多允许连续进行 5 轮工具调用，防止无限循环
    for _ in range(5):

        # 1. 请求模型
        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOL_SCHEMAS,
            tool_choice="auto",
            temperature=0
        )

        message = response.choices[0].message

        # 2. 将模型的回复加入历史
        messages.append(
            message.model_dump(exclude_none=True)
        )

        # 3. 如果没有工具调用，说明模型已经准备好最终回答
        if not message.tool_calls:
            return message.content or ""

        # 4. 执行模型请求的工具
        for tool_call in message.tool_calls:

            call_id = tool_call.id

            try:
                result = execute_tool_call(tool_call)

            except (ResultFileError, ValueError) as exc:
                result = f"工具执行失败：{type(exc).__name__}: {exc}"

            print(f"\n[工具执行] {tool_call.function.name}")
            print(result)

            # 5. 将工具执行结果加入历史
            messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": str(result)
            })

    raise RuntimeError("工具调用轮数超过限制")

def chat_loop():
    """交互式实验结果分析助手。"""

    messages = [
        {
            "role": "system",
            "content": (
                "你是一个实验结果分析助手。"

                "当用户要求汇总实验 CSV、查看所有方法的"
                "均值和标准差时，使用 summarize_csv 工具。"

                "当用户要求寻找指定指标的最优方法、"
                "最大值或最小值时，使用 best_method 工具。"

                "调用 best_method 时，需要明确指定实验指标"
                "以及比较方向。"

                "如果无法确定指标的比较方向，"
                "应先向用户询问，不要随意猜测。"

                "分析数值时必须以工具返回的数据为依据，"
                "不能编造实验指标。"

                "单个指标的数值最优不代表整体性能最优。"

                "只能根据均值和标准差进行描述性比较，"
                "不能仅凭均值和标准差判断统计显著性。"

                "如果缺少样本量或逐次实验数据，"
                "应明确说明无法判断统计显著性。"
            )
        }
    ]

    print("实验结果 AI 助手已启动！")
    print("输入 exit、quit 或 退出，可以结束程序。")

    while True:

        # 1. 获取用户输入
        user_input = input("\n你：").strip()

        # 2. 判断是否退出
        if user_input.lower() in {"exit", "quit", "退出"}:
            print("助手已退出。")
            break

        if not user_input:
            continue

        # 3. 保存用户消息
        messages.append({
            "role": "user",
            "content": user_input
        })

        # 4. 调用 Agent
        try:
            answer = run_agent(messages)
            print("\nAI：")
            print(answer)

        except Exception as exc:
            print(f"\n运行出错：{type(exc).__name__}: {exc}")



if __name__ == "__main__":
    chat_loop()



import json

from pathlib import Path
from typing import Optional
from pydantic import BaseModel, ValidationError

from llm.client import client, MODEL


# 1. 定义我们希望模型返回的数据结构
class ExperimentResult(BaseModel):
    method: str
    en: Optional[float] = None
    ssim: Optional[float] = None
    qabf: Optional[float] = None
    note: str = ""


class PaperSummary(BaseModel):
    model_config = {
        "extra": "forbid",
        "strict": True
    }

    task: Optional[str]
    method: Optional[str]
    datasets: list[str]
    metrics: list[str]
    main_findings: list[str]

# 2. 告诉模型应该如何输出 JSON
system_prompt = """
你是一个实验结果整理助手。

请从用户提供的实验记录中提取信息，并以 JSON 格式返回。

必须包含以下字段：
- method：实验方法名称，字符串
- en：信息熵指标，数字；没有则为 null
- ssim：结构相似性指标，数字；没有则为 null
- qabf：融合质量指标，数字；没有则为 null
- note：实验备注，字符串；没有则为空字符串

要求：
1. 只能返回 JSON，不要输出 Markdown 代码块。
2. 不允许编造实验指标。
3. 原始记录没有提供的指标必须填写 null。

JSON 示例：
{
    "method": "HCLFuse",
    "en": 7.12,
    "ssim": 0.81,
    "qabf": 0.62,
    "note": "实验效果较好"
}
"""

# 3. 准备实验记录
user_prompt = """
实验方法：HCLFuse
EN：7.12
SSIM：0.81
Qabf：0.62
备注：该方法在当前测试集上取得了较好的融合效果。
"""

# 4. 请求模型，开启 JSON Output

def extract_json(
    messages: list[dict],
    schema: type[BaseModel],
    json_mode: bool = True
) -> BaseModel:
    """调用模型、解析 JSON 并验证输出结构。"""

    request_args = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0,
        "max_tokens": 1024
    }

    # 根据实验设置，决定是否开启 JSON Mode
    if json_mode:
        request_args["response_format"] = {
            "type": "json_object"
        }

    response = client.chat.completions.create(
        **request_args
    )

    choice = response.choices[0]
    raw_json = choice.message.content

    if choice.finish_reason == "length":
        raise ValueError("模型输出被截断")

    if not raw_json or not raw_json.strip():
        raise ValueError("模型返回了空内容")

    print("\n模型原始输出：")
    print(raw_json)

    # JSON 语法解析
    data = json.loads(raw_json)

    # Pydantic 数据校验
    result = schema.model_validate(data)

    return result


PAPER_SYSTEM_PROMPT = """
你是一个科研论文信息抽取助手。

请根据用户提供的论文摘要，提取以下信息，
并返回一个 JSON 对象：

- task：研究任务，字符串或 null
- method：方法名称或核心技术，字符串或 null
- datasets：摘要中明确提到的数据集名称列表
- metrics：摘要中明确提到的评价指标列表
- main_findings：摘要中明确陈述的研究结论列表

要求：
1. 必须包含全部五个字段。
2. 只能输出 JSON，不要输出 Markdown 代码块。
3. 不得编造摘要未提供的信息。
4. 缺失的字符串信息填写 null。
5. 缺失的列表信息填写空列表。
6. 保留数据集和指标的原始名称。
7. 不得将作者的主张扩大为已证实的结论。
"""

PAPER_EXAMPLE_INPUT = """
本文提出一种低光图像增强方法 DemoNet，
并在 LOL 数据集上使用 PSNR 进行评价。
实验结果表明，该方法能够改善图像亮度。
"""

PAPER_EXAMPLE_OUTPUT = {
    "task": "低光图像增强",
    "method": "DemoNet",
    "datasets": ["LOL"],
    "metrics": ["PSNR"],
    "main_findings": ["该方法能够改善图像亮度"]
}

def extract_paper(
    abstract: str,
    few_shot: bool = False,
    json_mode: bool = False
) -> PaperSummary:

    messages = [
        {
            "role": "system",
            "content": PAPER_SYSTEM_PROMPT
        }
    ]

    if few_shot:
        messages.extend([
            {
                "role": "user",
                "content": PAPER_EXAMPLE_INPUT
            },
            {
                "role": "assistant",
                "content": json.dumps(
                    PAPER_EXAMPLE_OUTPUT,
                    ensure_ascii=False
                )
            }
        ])

    messages.append({
        "role": "user",
        "content": abstract
    })

    return extract_json(
        messages,
        PaperSummary,
        json_mode=json_mode
    )


def run_paper_demo():
    project_root = Path(__file__).resolve().parents[1]

    abstract_dir = (
        project_root / "data" / "abstracts"
    )

    abstracts = [
        (abstract_dir / f"paper{i}.txt").read_text(
            encoding="utf-8"
        )
        for i in range(1, 4)
    ]

    experiments = [
        ("System Prompt", False, False),
        ("Few-shot", True, False),
        ("Few-shot + JSON Mode", True, True)
    ]

    # 第一篇论文：三种方式对照实验
    for name, few_shot, json_mode in experiments:

        print(f"\n{'=' * 20}")
        print(name)

        try:
            result = extract_paper(
                abstracts[0],
                few_shot=few_shot,
                json_mode=json_mode
            )

            print("Pydantic 验证成功")
            print(result.model_dump())

        except ValueError as exc:
            print(f"验证失败：{exc}")

    # 另外两篇论文：使用完整约束
    for i, abstract in enumerate(
        abstracts[1:], start=2
    ):
        print(f"\n论文 {i}")

        try:
            result = extract_paper(
                abstract,
                few_shot=True,
                json_mode=True
            )

            print("Pydantic 验证成功")
            print(result.model_dump())

        except ValueError as exc:
            print(f"验证失败：{exc}")

def run_experiment_demo():
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt}
    ]

    result = extract_json(
        messages,
        ExperimentResult,
        json_mode=True
    )

    print(result.model_dump())

    bad_data = {
        "en": 7.12,
        "ssim": 0.81
    }

    try:
        ExperimentResult.model_validate(bad_data)
    except ValidationError as exc:
        print("验证失败，符合预期：")
        print(exc)

if __name__ == "__main__":
    run_paper_demo()

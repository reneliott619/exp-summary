
import json

from types import SimpleNamespace
from pydantic import ValidationError

from llm.l6_tools import (
    execute_tool_call,
    TOOL_SCHEMAS,
)


# 一、验证自动生成的 Schema

new = TOOL_SCHEMAS[0]["function"]

assert new["name"] == "summarize_csv"

assert new["parameters"]["required"] == ["path"]

assert new["parameters"]["properties"]["path"]["type"] == "string"

assert new["parameters"]["type"] == "object"

assert new["parameters"]["additionalProperties"] is False

print("[PASS] Schema 核心字段正确")


# 二、构造模拟工具调用
def make_tool_call(name, arguments):
    return SimpleNamespace(
        function=SimpleNamespace(
            name=name,
            arguments=arguments
        )
    )


# 三、测试正常调用
tool_call = make_tool_call(
    "summarize_csv",
    '{"path": "examples/result.csv"}'
)

result = execute_tool_call(tool_call)

assert "| Method |" in result

print("[PASS] T1 正常调用")
print(result)


# 四、测试异常调用
cases = [
    (
        "T2 缺少参数",
        "summarize_csv",
        '{}',
        ValidationError
    ),
    (
        "T3 参数类型错误",
        "summarize_csv",
        '{"path": 123}',
        ValidationError
    ),
    (
        "T4 存在额外参数",
        "summarize_csv",
        '{"path": "examples/result.csv", "metric": "SSIM"}',
        ValidationError
    ),
    (
        "T5 JSON 格式错误",
        "summarize_csv",
        '{"path":',
        json.JSONDecodeError
    ),
    (
        "T6 未知工具",
        "unknown_tool",
        '{}',
        ValueError
    ),
    (
        "T7 越权读取文件",
        "summarize_csv",
        '{"path": "README.md"}',
        ValueError
    ),
    (
        "T8 文件格式错误",
        "summarize_csv",
        '{"path": "examples/test.txt"}',
        ValueError
    ),
]


passed = 1

for label, name, arguments, expected_error in cases:

    try:
        execute_tool_call(
            make_tool_call(name, arguments)
        )

    except expected_error as exc:
        print(f"[PASS] {label}: {type(exc).__name__}")
        passed += 1

    except Exception as exc:
        print(f"[FAIL] {label}: 意外异常 {type(exc).__name__}")

    else:
        print(f"[FAIL] {label}: 未拦截错误")


print(f"\n测试结果：{passed}/8")

assert passed == 8, "存在未通过的测试"


def test_best_method_tools():
    import json
    from types import SimpleNamespace

    from pydantic import ValidationError
    from llm.l6_tools import TOOL_SCHEMAS, execute_tool_call

    def call_tool(name, arguments):
        tool_call = SimpleNamespace(
            function=SimpleNamespace(
                name=name,
                arguments=json.dumps(arguments)
            )
        )

        return execute_tool_call(tool_call)

    base_args = {
        "path": "examples/result.csv",
        "metric": "SSIM",
        "higher_is_better": True
    }

    # B1：检查双工具 Schema
    names = {
        schema["function"]["name"]
        for schema in TOOL_SCHEMAS
    }

    assert names == {"summarize_csv", "best_method"}
    print("[PASS] B1 双工具 Schema")

    # B2：SSIM 最大值
    result = call_tool("best_method", base_args)

    assert "最优方法：MethodB" in result
    assert "指标均值：0.840" in result
    print("[PASS] B2 SSIM 最大值")

    # B3：EN 最大值
    result = call_tool(
        "best_method",
        {**base_args, "metric": "EN"}
    )

    assert "最优方法：MethodA" in result
    assert "指标均值：7.117" in result
    print("[PASS] B3 EN 最大值")

    # B4：最小值分支
    result = call_tool(
        "best_method",
        {**base_args, "higher_is_better": False}
    )

    assert "最优方法：MethodC" in result
    print("[PASS] B4 SSIM 最小值")

    # 异常参数测试
    error_cases = [
        (
            "B5 缺少指标参数",
            {
                "path": "examples/result.csv",
                "higher_is_better": True
            },
            ValidationError
        ),
        (
            "B6 错误布尔类型",
            {**base_args, "higher_is_better": "true"},
            ValidationError
        ),
        (
            "B7 不存在的指标",
            {**base_args, "metric": "UNKNOWN"},
            ValueError
        ),
        (
            "B8 越权读取",
            {**base_args, "path": "../outside.csv"},
            ValueError
        ),
        (
            "B9 多余参数",
            {**base_args, "extra": 123},
            ValidationError
        )
    ]

    for label, arguments, expected_error in error_cases:
        try:
            call_tool("best_method", arguments)
        except expected_error as exc:
            print(f"[PASS] {label}: {type(exc).__name__}")
        else:
            raise AssertionError(
                f"[FAIL] {label}: 未抛出预期异常"
            )

    print("\n新增工具测试结果：9/9")

if __name__ == "__main__":
    test_best_method_tools()
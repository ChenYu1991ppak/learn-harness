"""s16 机制格提示词中文化：精确块替换，功能约束逐字保留。

schema 字段名（FINDINGS_SCHEMA/VERDICT_SCHEMA）、severity 枚举、
DIMENSIONS 标识符（进入 label 与 journal key）、phases、journal/续跑
相关串、WorkflowInputError 消息与 MockAgentRunner 桩输出保持英文。
"""

PAIRS = [
    # SAMPLE_META：工作流描述
    ("Review changed files across dimensions, verify each finding",
     "跨维度审查变更文件，逐条核实每个发现"),
    # sample_workflow：逐维度审查提示词
    (r'''            f"Review this change context for {dimension} issues. "
            "Report only issues supported by the supplied text.\n\n"''',
     r'''            f"审查这段变更上下文中的 {dimension} 问题。"
            "只报告有所提供文本依据的问题。\n\n"'''),
    # sample_workflow：对抗核实提示词
    (r'''                f"Adversarially verify this {dimension} finding against the "
                "supplied change context.\n\n"
                f"Change context:\n{review_input}\n\n"
                f"Finding:\n{json.dumps(finding, ensure_ascii=True)}",''',
     r'''                f"以对抗方式对照所提供的变更上下文，核实这条 {dimension} 发现。\n\n"
                f"变更上下文：\n{review_input}\n\n"
                f"发现：\n{json.dumps(finding, ensure_ascii=True)}",'''),
    # 无变更上下文时的兜底输入（进入审查提示词）
    ('review_input = changes.strip() or "No change context was supplied."',
     'review_input = changes.strip() or "未提供变更上下文。"'),
    # WORKFLOW_TOOL：工具 description（参数名 args/resume_from_run_id 保持英文）
    ('''    "description": ("Run a saved workflow by name. Pass input in args. "
                    "Set resume_from_run_id to replay an interrupted run."),''',
     '''    "description": ("按名称运行已保存的工作流。通过 args 传入输入。"
                    "设置 resume_from_run_id 可重放中断的运行。"),'''),
]
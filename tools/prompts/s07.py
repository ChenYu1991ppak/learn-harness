"""s07 机制格提示词中文化：ENVIRONMENT_PROMPT ＋ build_system_prompt 指令 ＋ load_skill 描述。

技能目录本身的 name/description 来自 vendor/skills，不在此翻译；
工具名 bash/load_skill、SKILL.md、f-string 占位符保持英文。
环境行与身份行措辞与 rewrite_s09_mech 一致。
"""

PAIRS = [
    # 环境说明
    ('ENVIRONMENT_PROMPT = "Unix-like: the bash tool runs the system shell"',
     'ENVIRONMENT_PROMPT = "类 Unix 系统：bash 工具运行系统 shell"'),

    # 身份 + 环境
    ('f"You are a coding agent at {WORKDIR}. Environment: {ENVIRONMENT_PROMPT}. "',
     'f"你是一个编码 agent，工作目录 {WORKDIR}。环境：{ENVIRONMENT_PROMPT}。"'),

    ('"Use tools to solve tasks. "',
     '"用工具解决任务。"'),

    ('"Act, don\'t explain.\\n\\n"',
     '"直接行动，不要空谈。\\n\\n"'),

    # 提示词小节标题：技能目录常驻 system prompt
    ('f"Skills available:\\n{SKILL_LOADER.catalog()}\\n\\n"',
     'f"可用技能：\\n{SKILL_LOADER.catalog()}\\n\\n"'),

    # 正文按需加载
    ('"Use load_skill to read the full instructions when a skill applies. "',
     '"技能适用时，用 load_skill 读取完整指令。"'),

    # load_skill 工具描述
    ('"Load the full SKILL.md content by skill name."',
     '"按技能名称加载完整的 SKILL.md 内容。"'),
]
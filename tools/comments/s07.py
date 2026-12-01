"""s07 技能（SkillLoader / 目录进 prompt / load_skill 按需加载）关键逻辑注释。

锚点为机制格源码完整一行（含末尾 \\n），整行精确匹配恰命中一次；
注释插在锚点前，缩进与锚点一致。代码逻辑逐字保留。
"""

PAIRS = [
    # 技能目录约定
    ('SKILLS_DIR = (ROOT / "sandbox" / "s07" / "skills").resolve()\n',
     '# 技能目录约定：一个子目录一个技能，SKILL.md 是入口文件\n'),
    ('ENVIRONMENT_PROMPT = "类 Unix 系统：bash 工具运行系统 shell"\n',
     '# 环境说明与技能目录分开维护，最后都由 build_system_prompt 组装进系统提示\n'),

    # 扫描：启动快照
    ('        self.scan()\n',
     '        # 构造时扫描一次：目录是启动快照，之后新增技能文件要重扫才会出现\n'),
    ('        for manifest in sorted(self.skills_dir.glob("*/SKILL.md")):\n',
     '        # 按目录约定发现技能；sorted 保证目录顺序稳定（系统提示内容可复现）\n'),

    # frontmatter 解析
    ('            if lines and lines[0] == "---":\n',
     '            # 解析 YAML frontmatter：两条 --- 之间是元数据，之后是正文\n'),
    (r'                        metadata = yaml.safe_load("\n".join(lines[1:closing])) or {}' + '\n',
     '                        # safe_load 只解析纯数据；解析失败退回空 dict，坏 manifest 不炸扫描\n'),
    ('            name = str(metadata.get("name") or manifest.parent.name).strip()\n',
     '            # name/description 都有兜底：目录名 / 正文首行，缺字段的 manifest 也能进目录\n'),
    ("""            self.skills[name] = {"name": name, "description": " ".join(description.lstrip("# ").split()),\n""",
     '            # 全文 content 存下来，但目录只暴露 name+description——渐进披露的两层在这里分开\n'),

    # 两层披露
    ('    def catalog(self) -> str:\n',
     '    # 第一层：每个技能只留「名字 + 一句话」，这是常驻系统提示的全部技能信息\n'),
    ('    def load(self, name: str) -> str:\n',
     '    # 第二层：模型判断某技能适用时，才经 load_skill 取回全文\n'),
    ('        available = ", ".join(self.skills) or "none"\n',
     '        # 出错时列出可用名字，让模型自行纠正重试\n'),

    # 单例与组装
    ('SKILL_LOADER = SkillLoader(SKILLS_DIR)\n',
     '# 单例：catalog 与 load 共享同一次扫描结果\n'),
    ('def build_system_prompt() -> str:\n',
     '# 组装：身份 + 环境 + 技能目录 + load_skill 使用说明，一份系统提示\n'),
    ('        "技能适用时，用 load_skill 读取完整指令。"\n',
     '        # 告诉模型加载时机：技能适用才读全文，而不是启动时全量塞入\n'),

    # 正文走工具结果而非系统提示
    ('TOOL_HANDLERS = {**TOOL_HANDLERS, "load_skill": SKILL_LOADER.load}\n',
     '# 正文经 tool_result 进入对话而非系统提示：用过的技能才占上下文，没用过的零成本\n'),
]
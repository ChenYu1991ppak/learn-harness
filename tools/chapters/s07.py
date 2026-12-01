"""s07 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s07_skill_loading/code.py），
本章增量：SkillLoader 目录/按名加载、SKILLS_DIR、build_system_prompt，
再把 load_skill 工具挂到已有的 TOOLS/TOOL_HANDLERS 上，并重绑 SYSTEM。
循环不改——复用 s06 的 agent_loop（它每次调用都读全局 SYSTEM/TOOLS/TOOL_HANDLERS）。
client/MODEL 由 runtime 提供；SKILLS_DIR 固定到本单元沙箱。
"""

SOURCE = '''\
# vendor/learn-claude-code/s07_skill_loading/code.py:59-260（增量：SkillLoader/SKILLS_DIR/build_system_prompt + load_skill 工具；循环复用 s06；client/MODEL 由 runtime 提供；SKILLS_DIR 固定到沙箱）
import yaml

SKILLS_DIR = (ROOT / "sandbox" / "s07" / "skills").resolve()
if not SKILLS_DIR.exists():                 # 沙箱由 runtime.sandbox() 填充；缺省退回仓库副本
    SKILLS_DIR = (ROOT / "vendor" / "learn-claude-code" / "skills").resolve()
WORKDIR = ROOT / "sandbox" / "s07"          # 工作目录固定到沙箱，与技能目录来源无关
ENVIRONMENT_PROMPT = "Unix-like: the bash tool runs the system shell"

# -- Skill catalog --

class SkillLoader:
    def __init__(self, skills_dir: Path):
        self.skills_dir = skills_dir
        self.skills: dict[str, dict[str, str]] = {}
        self.scan()

    def scan(self):
        self.skills.clear()
        for manifest in sorted(self.skills_dir.glob("*/SKILL.md")):
            content = manifest.read_text(encoding="utf-8")
            metadata, body = {}, content
            lines = content.splitlines()
            if lines and lines[0] == "---":
                closing = next((i for i in range(1, len(lines))
                                if lines[i] == "---"), None)
                if closing is not None:
                    try:
                        metadata = yaml.safe_load("\\n".join(lines[1:closing])) or {}
                    except yaml.YAMLError:
                        metadata = {}
                    body = "\\n".join(lines[closing + 1:]).strip()
            name = str(metadata.get("name") or manifest.parent.name).strip()
            description = str(metadata.get("description") or body.split("\\n", 1)[0])
            self.skills[name] = {"name": name, "description": " ".join(description.lstrip("# ").split()),
                                 "content": content}

    def catalog(self) -> str:
        if not self.skills:
            return "(no skills found)"
        return "\\n".join(f"- {s['name']}: {s['description']}" for s in self.skills.values())

    def load(self, name: str) -> str:
        skill = self.skills.get(name)
        if skill:
            return skill["content"]
        available = ", ".join(self.skills) or "none"
        return f"Error: Unknown skill '{name}'. Available: {available}"

SKILL_LOADER = SkillLoader(SKILLS_DIR)

def build_system_prompt() -> str:
    return (
        f"You are a coding agent at {WORKDIR}. Environment: {ENVIRONMENT_PROMPT}. "
        "Use tools to solve tasks. "
        "Act, don't explain.\\n\\n"
        f"Skills available:\\n{SKILL_LOADER.catalog()}\\n\\n"
        "Use load_skill to read the full instructions when a skill applies. "
        "始终用中文文本回复。"
    )

# 启动时只把"名字 + 一句话"放进 system prompt；正文按需加载。
# 重绑 s06 的 SYSTEM；循环下一轮就会读到新值。
SYSTEM = build_system_prompt()

LOAD_SKILL_TOOL = {
    "name": "load_skill",
    "description": "Load the full SKILL.md content by skill name.",
    "input_schema": {"type": "object", "properties": {"name": {"type": "string"}},
                     "required": ["name"]},
}

# 在 s06 的工具表上只多一条 load_skill；handler 指向 SkillLoader.load
TOOLS = [*TOOLS, LOAD_SKILL_TOOL]
TOOL_HANDLERS = {**TOOL_HANDLERS, "load_skill": SKILL_LOADER.load}
'''

DEMO = '''\
import sys
import contextlib
with record(sys.modules["__main__"]), contextlib.chdir(ROOT / "sandbox" / "s07"):
    agent_loop([{"role": "user", "content":
                 "当前有哪些可用技能？加载 code-review 技能，并引用它的第一条规则。"}])
'''

DEMO_NOTE = '''启动 prompt 只放技能名和一句话目录，技能正文在 load_skill 被调用后才作为工具结果进入对话。'''

ABLATION = '''\
catalog = len(SKILL_LOADER.catalog())
full = sum(len(p.read_text()) for p in sorted(SKILLS_DIR.glob("*/SKILL.md")))
A = {"目录 + 按需加载": {"system prompt 字符数": len(build_system_prompt())},
     "全部技能内联（反事实估算）": {"system prompt 字符数": len(build_system_prompt()) - catalog + full}}
print(A)
'''

AB_NOTE = '''全部内联让启动 prompt 从 1311 字符涨到 16752 字符，按需加载把这份成本推迟到技能真正被用上时。'''


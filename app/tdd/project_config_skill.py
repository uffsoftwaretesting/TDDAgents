from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from app.skills.bundled_skills import BundledSkillContext, BundledSkillDefinition
from app.tdd.plan import PROJECT_CONFIG_HEADING
from app.tdd.project_config import PROJECT_CONFIG_FILE
from app.tdd.prompt_vars import PROJECT_CONFIG_PROMPT_VARS, TDD_PROMPT_VARS

logger = logging.getLogger(__name__)

SKILL_NAME = "tdd-project-config"
SKILL_DIR = Path(__file__).resolve().parents[1] / "prompts" / "skills" / SKILL_NAME
PROMPT_FILE = "prompt.md"
REFERENCES_DIR = "references"
NOSANDBOX_DIR = "nosandbox"
SHARED_REFERENCE = f"{REFERENCES_DIR}/shared.md"

READING_GUIDE_HEADING = "## Reading Guide"
NO_LANGUAGE_HEADING = "## No Language Detected"
PITFALLS_HEADING = "## Common Pitfalls"

LANGUAGES: dict[str, str] = {
    "python": "Python",
    "javascript-typescript": "JavaScript / TypeScript",
    "go": "Go",
    "rust": "Rust",
    "java": "Java (Maven, Gradle)",
    "csharp": "C# (.NET)",
    "ruby": "Ruby",
    "php": "PHP",
}

LANGUAGE_INDICATORS: dict[str, tuple[str, ...]] = {
    "python": (".py", "requirements.txt", "pyproject.toml", "setup.py", "Pipfile"),
    "javascript-typescript": (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", "tsconfig.json", "package.json"),
    "java": (".java", "pom.xml", "build.gradle", "build.gradle.kts"),
    "go": (".go", "go.mod"),
    "rust": (".rs", "Cargo.toml"),
    "ruby": (".rb", "Gemfile"),
    "csharp": (".cs", ".csproj", ".sln"),
    "php": (".php", "composer.json"),
}

LANGUAGE_ALIASES: dict[str, str] = {
    **{language: language for language in LANGUAGES},
    "py": "python",
    "javascript": "javascript-typescript",
    "typescript": "javascript-typescript",
    "js": "javascript-typescript",
    "ts": "javascript-typescript",
    "node": "javascript-typescript",
    "nodejs": "javascript-typescript",
    "golang": "go",
    "rs": "rust",
    "c#": "csharp",
    "cs": "csharp",
    "dotnet": "csharp",
    ".net": "csharp",
    "rb": "ruby",
}

_COMMENT = re.compile(r"<!--[\s\S]*?-->\n?")
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def detect_language(cwd: str) -> str | None:
    try:
        entries = os.listdir(cwd)
    except OSError:
        return None
    for language, indicators in LANGUAGE_INDICATORS.items():
        for indicator in indicators:
            if indicator.startswith("."):
                if any(entry.endswith(indicator) for entry in entries):
                    return language
            elif indicator in entries:
                return language
    return None


def language_from_args(args: str) -> str | None:
    words = args.split()
    return LANGUAGE_ALIASES.get(words[0].lower()) if words else None


def skill_files(sandboxed: bool = True) -> dict[str, str]:
    files = {
        f"{REFERENCES_DIR}/{path.name}": path.read_text(encoding="utf-8")
        for path in sorted((SKILL_DIR / REFERENCES_DIR).glob("*.md"))
    }
    if not sandboxed:
        for path in sorted((SKILL_DIR / REFERENCES_DIR / NOSANDBOX_DIR).glob("*.md")):
            files[f"{REFERENCES_DIR}/{path.name}"] = path.read_text(encoding="utf-8")
    return files


def sandbox_enabled(cwd: str) -> bool:
    from app.bootstrap.state import get_flag_settings_path
    from app.utils.settings.settings import MANAGED_DIR, SettingsLocations, load_settings

    flag_path = get_flag_settings_path()
    try:
        locations = SettingsLocations(project_root=Path(cwd), managed_dir=Path(MANAGED_DIR),
                                      flag_settings_path=Path(flag_path) if flag_path else None)
        sandbox = load_settings(locations).get("sandbox")
    except Exception as error:
        logger.debug("Failed to read the sandbox setting for the skill: %s", error)
        return False
    return isinstance(sandbox, dict) and sandbox.get("enabled") is True


def get_files_for_language(language: str, files: dict[str, str]) -> list[str]:
    return [path for path in files if path in (f"{REFERENCES_DIR}/{language}.md", SHARED_REFERENCE)]


def process_content(markdown: str, variables: dict[str, str]) -> str:
    out = markdown
    while True:
        stripped = _COMMENT.sub("", out)
        if stripped == out:
            break
        out = stripped
    return _PLACEHOLDER.sub(lambda match: variables.get(match.group(1), match.group(0)), out)


def build_inline_reference(file_paths: list[str], files: dict[str, str], variables: dict[str, str]) -> str:
    sections = [
        f'<doc path="{path}">\n{process_content(files[path], variables).strip()}\n</doc>'
        for path in sorted(file_paths)
        if files.get(path)
    ]
    return "\n\n".join(sections)


def ecosystem_listing() -> str:
    return "\n".join(f"- `{language}`: {name}" for language, name in LANGUAGES.items())


def _between(text: str, start: str, end: str | None) -> str:
    begin = text.find(start)
    if begin == -1:
        return ""
    finish = text.find(end, begin) if end else -1
    return (text[begin:finish] if finish != -1 else text[begin:]).strip()


def build_prompt(language: str | None, args: str, prompt: str, files: dict[str, str]) -> str:
    variables = {**PROJECT_CONFIG_PROMPT_VARS, **TDD_PROMPT_VARS, "LANGUAGE": language or "",
                 "ECOSYSTEMS": ecosystem_listing()}
    clean = process_content(prompt, variables)
    guide_at = clean.find(READING_GUIDE_HEADING)
    parts = [(clean[:guide_at] if guide_at != -1 else clean).rstrip()]
    if language:
        parts.append(_between(clean, READING_GUIDE_HEADING, NO_LANGUAGE_HEADING))
        paths = get_files_for_language(language, files)
    else:
        parts.append(_between(clean, NO_LANGUAGE_HEADING, PITFALLS_HEADING))
        paths = sorted(files)
    parts.append("---\n\n## Included Documentation\n\n" + build_inline_reference(paths, files, variables))
    pitfalls = _between(clean, PITFALLS_HEADING, None)
    if pitfalls:
        parts.append(pitfalls)
    if args:
        parts.append(f"## User Request\n\n{args}")
    return "\n\n".join(part for part in parts if part)


def get_prompt_for_command(args: str, context: BundledSkillContext) -> str:
    language = language_from_args(args) or detect_language(context.cwd)
    prompt = (SKILL_DIR / PROMPT_FILE).read_text(encoding="utf-8")
    return build_prompt(language, args.strip(), prompt, skill_files(sandboxed=sandbox_enabled(context.cwd)))


def tdd_project_config_skill() -> BundledSkillDefinition:
    return BundledSkillDefinition(
        name=SKILL_NAME,
        description=(
            "Declare how a project installs its dependencies and runs its tests for TDDAgents: the "
            f"`## {PROJECT_CONFIG_HEADING}` block of a plan, saved as `{PROJECT_CONFIG_FILE}`.\n"
            "TRIGGER when: planning a project or a change to how it installs dependencies, builds or runs its "
            f"tests; writing or fixing the `## {PROJECT_CONFIG_HEADING}` block; ExitPlanMode refused the "
            "plan's project configuration.\n"
            "DO NOT TRIGGER when: writing tests or production code, or running the tests."
        ),
        argument_hint="[language]",
        user_invocable=True,
        get_prompt_for_command=get_prompt_for_command,
    )


__all__ = [
    "LANGUAGES",
    "LANGUAGE_ALIASES",
    "LANGUAGE_INDICATORS",
    "SKILL_DIR",
    "SKILL_NAME",
    "build_inline_reference",
    "build_prompt",
    "detect_language",
    "ecosystem_listing",
    "get_files_for_language",
    "get_prompt_for_command",
    "language_from_args",
    "process_content",
    "skill_files",
    "tdd_project_config_skill",
]

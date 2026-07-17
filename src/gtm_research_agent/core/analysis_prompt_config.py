from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class AnalysisPromptConfig:
    system_prompt: str
    user_prompt_template: str


def load_analysis_prompt_config(path: Path | str) -> AnalysisPromptConfig:
    config_path = Path(path)
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    if not isinstance(raw, dict):
        raise ValueError(f"Invalid analysis prompt config: expected mapping in {config_path}")

    system_prompt = str(raw.get("system_prompt", "")).strip()
    user_prompt_template = str(raw.get("user_prompt_template", "")).strip()

    if not system_prompt:
        raise ValueError(f"Missing system_prompt in {config_path}")
    if not user_prompt_template:
        raise ValueError(f"Missing user_prompt_template in {config_path}")

    return AnalysisPromptConfig(
        system_prompt=system_prompt,
        user_prompt_template=user_prompt_template,
    )

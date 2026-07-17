from pathlib import Path

import pytest

from gtm_research_agent.core.analysis_prompt_config import load_analysis_prompt_config


def test_load_analysis_prompt_config_reads_yaml(tmp_path: Path):
    config_path = tmp_path / "analysis_prompt.yaml"
    config_path.write_text(
        """
system_prompt: |
  You are a GTM analyst.
user_prompt_template: |
  Seed URL: {seed_url}
  Pages:
  {pages_content}
""".strip(),
        encoding="utf-8",
    )

    config = load_analysis_prompt_config(config_path)

    assert config.system_prompt == "You are a GTM analyst."
    assert "{seed_url}" in config.user_prompt_template
    assert "{pages_content}" in config.user_prompt_template


def test_load_analysis_prompt_config_requires_system_prompt(tmp_path: Path):
    config_path = tmp_path / "analysis_prompt.yaml"
    config_path.write_text("user_prompt_template: hello\n", encoding="utf-8")

    with pytest.raises(ValueError, match="system_prompt"):
        load_analysis_prompt_config(config_path)

from gtm_research_agent.core.config import Settings

# Isolate the test suite from a developer's local .env file. Tests control
# configuration via monkeypatch.setenv or explicit Settings(...) kwargs, so
# reading a real .env (which may hold live API keys) would break isolation.
Settings.model_config["env_file"] = None

import yaml


def load_config(config_path: str) -> dict:
    """Read a YAML config file into a dictionary (None if the file is empty)."""
    with open(config_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)

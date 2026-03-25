from pathlib import Path
import pytest
from moneymap.config import load_config

SAMPLE_CONFIG_DIR = Path(__file__).parent.parent / "examples" / "sample_config"


@pytest.fixture(scope="session")
def sample_config_dir() -> Path:
    return SAMPLE_CONFIG_DIR


@pytest.fixture(scope="session")
def sample_config():
    return load_config(SAMPLE_CONFIG_DIR / "moneymap.yaml")

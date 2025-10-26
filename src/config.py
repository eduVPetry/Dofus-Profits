from io import StringIO
import os
import re
import sys
from ruamel.yaml import YAML


def get_resource_path(relative_path):
    """Get the absolute path to a resource, works for both development and PyInstaller executables."""
    if hasattr(sys, "_MEIPASS"):
        # PyInstaller temporary folder
        base_path = sys._MEIPASS
    else:
        # Running from source
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def load_config(path=None) -> dict:
    """
    Load the configuration from the YAML file using ruamel.yaml.
    If path is not provided, use the default config.yaml location.
    """
    if path is None:
        # Default path relative to the src/config directory
        path = get_resource_path("src/config/config.yaml")

    yaml = YAML(typ="safe")  # use 'safe' to avoid arbitrary object construction
    yaml.allow_unicode = True

    with open(path, "r", encoding="utf-8") as f:
        config = yaml.load(f)

    return config


def save_config(config: dict, path=None) -> None:
    """
    Save the configuration to the YAML file using ruamel.yaml.
    If path is not provided, use the default config.yaml location.
    """
    if path is None:
        # Default path relative to the src/config directory
        path = get_resource_path("src/config/config.yaml")

    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.allow_unicode = True
    yaml.default_flow_style = False
    yaml.width = 120
    yaml.explicit_start = False
    yaml.explicit_end = False
    yaml.preserve_quotes = True

    # Dump to a string first
    stream = StringIO()
    yaml.dump(config, stream)
    text = stream.getvalue()

    # Insert a blank line before top-level keys, but skip the very first one
    text = re.sub(r'(?m)(?<=\n)(?=\w)', '\n', text)

    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

import os
import sys
import yaml


def get_resource_path(relative_path):
    """Get the absolute path to a resource, works for both development and PyInstaller executables."""
    if hasattr(sys, "_MEIPASS"):
        # PyInstaller temporary folder
        base_path = sys._MEIPASS
    else:
        # Running from source
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def load_config(path=None):
    """
    Load the configuration from the YAML file.
    If path is not provided, use the default config.yaml location.
    """
    if path is None:
        # Default path relative to the src/config directory
        path = get_resource_path("src/config/config.yaml")

    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

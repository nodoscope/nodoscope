from importlib.metadata import version

import nodoscope_sdk


def test_version_matches_the_package() -> None:
    assert nodoscope_sdk.__version__ == version("nodoscope-sdk")

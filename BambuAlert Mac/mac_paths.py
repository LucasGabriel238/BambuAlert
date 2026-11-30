from pathlib import Path


def application_support() -> Path:
    return Path.home() / "Library" / "Application Support"


def studio_data() -> Path:
    return application_support() / "BambuStudio"


def studio_resources() -> list[Path]:
    app_names = ("BambuStudio.app", "Bambu Studio.app")
    return [
        directory / name / "Contents" / "Resources"
        for directory in (Path("/Applications"), Path.home() / "Applications")
        for name in app_names
    ]

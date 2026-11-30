import hashlib
import os
import platform
import re
import subprocess
import sys
from pathlib import Path
from venv import EnvBuilder

MINIMUM_PATCH = {13: 18, 14: 10, 15: 1}
DEPENDENCY_VERSION = "2.2.0"


def compatible_runtime() -> bool:
    try:
        import ssl
        import tkinter
    except ImportError:
        return False
    _, minor, patch = sys.version_info[:3]
    openssl = re.match(r"OpenSSL (\d+)\.(\d+)\.(\d+)(?:\s|$)", ssl.OPENSSL_VERSION)
    return (
        sys.version_info.major == 3 and sys.version_info.releaselevel == "final"
        and minor in MINIMUM_PATCH and patch >= MINIMUM_PATCH[minor]
        and tkinter.TkVersion >= 8.6 and openssl is not None and tuple(map(int, openssl.groups())) >= (3, 5, 9)
    )


def prepare_runtime(app: Path) -> Path:
    support = (
        Path(os.environ["LOCALAPPDATA"]) / "BambuAlertas" if sys.platform == "win32"
        else Path.home() / "Library" / "Application Support" / "BambuAlertas"
    )
    version = ".".join(map(str, sys.version_info[:3]))
    venv = support / f"venv-verified-{version}-{platform.machine()}"
    executable = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python3")
    if not executable.is_file():
        EnvBuilder(with_pip=True).create(venv)
    requirements = app / "requirements.txt"
    marker = venv / "bambu-verified-requirements.sha256"
    checksum = hashlib.sha256(requirements.read_bytes()).hexdigest()
    probe = subprocess.run(
        [str(executable), "-I", "-B", "-c",
         f"import sys; from importlib.metadata import version; sys.exit(version('paho-mqtt') != {DEPENDENCY_VERSION!r})"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if probe.returncode or not marker.is_file() or marker.read_text(encoding="ascii") != checksum:
        vendor = app / "vendor"
        wheel = vendor / f"paho_mqtt-{DEPENDENCY_VERSION}-py3-none-any.whl"
        package_source = (
            ["--no-index", "--find-links", str(vendor)] if wheel.is_file()
            else ["--index-url", "https://pypi.org/simple"]
        )
        subprocess.run(
            [str(executable), "-I", "-B", "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
             *package_source, "--only-binary", ":all:", "--require-hashes", "--no-deps",
             "--force-reinstall", "-r", str(requirements)],
            env={**os.environ, "PIP_CONFIG_FILE": os.devnull},
            check=True,
        )
        marker.write_text(checksum, encoding="ascii")
    return executable


def main() -> int:
    if not compatible_runtime():
        return 2
    if sys.argv[1:] == ["--check"]:
        return 0
    app = Path(__file__).resolve().parent
    try:
        executable = prepare_runtime(app)
        if sys.argv[1:] == ["--prepare"]:
            return 0
        code = "import runpy, sys; sys.path.insert(0, sys.argv[1]); runpy.run_path(sys.argv[2], run_name='__main__')"
        if sys.platform == "win32":
            executable = executable.with_name("pythonw.exe")
        args = [str(executable), "-I", "-B", "-c", code, str(app), str(app / "app.py")]
        if sys.platform == "win32":
            subprocess.Popen(args, cwd=app)
            return 0
        return subprocess.call(args, cwd=app)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Nao foi possivel preparar o Bambu Alertas: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

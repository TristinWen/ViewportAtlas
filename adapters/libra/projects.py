"""Optional legacy adapter. Machine-specific paths stay outside the repository."""
import json
import os
from pathlib import Path

location = Path(os.environ.get("VIEWPORTATLAS_HOME", Path.home()/".viewportatlas"))
config = location / "libra-projects.json"
PROJECTS = {key: Path(path).resolve() for key, path in (
    json.loads(config.read_text("utf-8-sig")) if config.is_file() else {}
).items()}

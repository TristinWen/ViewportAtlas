"""Read-only resource policy. Only the user's per-project file can add search roots."""

from pathlib import Path
from project_rules import load


class SourcePolicy:
    def __init__(self, root, home, warnings):
        self.warnings = warnings
        config = home / "assets.local.json"
        self.roots = [root / "Assets", root / "Packages"]
        self.external = []
        if config.is_file() and (
            config.resolve().is_relative_to(root) or config.is_symlink()
        ):
            raise ValueError(
                "assets.local.json must be a user file outside the project"
            )
        settings = load(config, {})
        if not isinstance(settings, dict):
            raise ValueError("Invalid assets.local.json")
        for field in ("roots", "fonts"):
            values = settings.get(field, [])
            if (
                not isinstance(values, list)
                or len(values) > 32
                or any(
                    not (
                        isinstance(x, str)
                        and x
                        or field == "fonts"
                        and isinstance(x, dict)
                        and isinstance(x.get("file"), str)
                        and type(x.get("index", 0)) is int
                        and 0 <= x.get("index", 0) <= 255
                    )
                    for x in values
                )
            ):
                raise ValueError("Invalid assets.local.json " + field)
        for entry in settings.get("roots", []):
            path = Path(entry).expanduser()
            if not path.is_absolute():
                raise ValueError("Additional asset roots must be absolute")
            base = path.resolve()
            if base.is_dir():
                if base not in self.roots:
                    self.roots.append(base)
                    self.external.append(base)
            else:
                warnings.append(f"Asset root unavailable: {base.name}")
        self.aliases = settings.get("aliases", {})
        if not isinstance(self.aliases, dict):
            raise ValueError("Invalid assets.local.json aliases")
        self.locale = str(settings.get("locale", ""))
        self.state = str(settings.get("state", ""))
        self.platform = str(settings.get("platform", "DefaultTexturePlatform"))
        self.shaping = settings.get("textShaping", {})
        if not isinstance(self.shaping, dict) or self.shaping.get(
            "direction", "auto"
        ) not in ("auto", "rtl", "ltr"):
            raise ValueError("Invalid assets.local.json textShaping")
        if not isinstance(self.shaping.get("language", ""), str):
            raise ValueError("Invalid text shaping language")
        if not isinstance(self.shaping.get("monoAutoSize", False), bool):
            raise ValueError("Invalid monoAutoSize setting")
        self.effect_evidence = settings.get("textEffectEvidence", False) is True
        self.fonts = settings.get("fonts", [])
        self.tmp_settings = settings.get("tmpSettings")
        if self.tmp_settings is not None and not isinstance(self.tmp_settings, str):
            raise ValueError("Invalid assets.local.json tmpSettings")
        self.render_cache = settings.get("renderCache", True) is not False
        self.contrast = float(settings.get("minContrast", 0))
        if self.contrast and not 1 <= self.contrast <= 21:
            raise ValueError("minContrast must be 0 (off) or in [1,21]")
        self.breaks = settings.get("lineBreaks", {})
        if not isinstance(self.breaks, dict) or any(
            not isinstance(v, str) for v in self.breaks.values()
        ):
            raise ValueError("Invalid assets.local.json lineBreaks")

    def resolve(self, entry, suffixes):
        # Relative paths are searched in order. Absolute paths still need an
        # allowed root. Neither a traversal nor a symlink grants permission.
        if not isinstance(entry, str) or not entry:
            return None
        path = Path(entry)
        if path.suffix.lower() not in suffixes or ".." in path.parts:
            return None
        for root in self.roots:
            candidate = root / path
            if not candidate.is_relative_to(root):
                continue
            actual = candidate.resolve()
            if (
                actual.is_relative_to(root)
                and actual.suffix.lower() in suffixes
                and actual.is_file()
            ):
                if (
                    actual.name != path.name
                    and actual.name.casefold() == path.name.casefold()
                ):
                    self.warnings.append(f"Asset filename case mismatch: {path.name}")
                return actual
        return None

    def alias(self, key, suffixes):
        selected = self.aliases[key]
        if isinstance(selected, str):
            selected = {"default": selected}
        if isinstance(selected, dict):
            locale = self.locale
            for name in (
                f"{locale}:{self.state}",
                locale,
                locale.partition("-")[0],
                self.state,
                "default",
            ):
                if name and name in selected:
                    path = self.resolve(selected[name], suffixes)
                    if path:
                        self.warnings.append(
                            f"Local asset substitute for {key} ({name})"
                        )
                        return path
        self.warnings.append(f"Unresolved asset substitute for {key}")
        return None

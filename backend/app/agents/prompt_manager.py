"""Versioned prompt template loader, schema/budget validator & user override manager (ADR-0102)."""

from __future__ import annotations

import difflib
import hashlib
import re
from collections.abc import Mapping
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.storage.usage_ledger import estimate_tokens

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="prompt_manager",
    spec_section="2.1.52",
    label="Versioned Prompt Template Registry & User Override Diff Manager",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("prompts",),
        ui_panels=("PromptLibraryPanel",),
        schema_blocks=("PromptTemplateSpec", "PromptRenderResult"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
_VAR_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


class PromptTemplateSpec(BaseModel):
    """Parsed YAML-front-matter prompt template with SHA-256 provenance hash."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    required_variables: tuple[str, ...] = ()
    max_tokens: int = Field(default=4096, ge=64)
    section_weights: dict[str, float] = Field(default_factory=dict)
    output_schema_name: str = ""
    model_overrides: dict[str, str] = Field(default_factory=dict)
    template_body: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    is_user_override: bool = False


class PromptRenderResult(BaseModel):
    """Rendered versioned prompt with exact provenance hash & token estimate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_id: str
    version: str
    prompt_hash: str
    rendered_text: str
    estimated_tokens: int = Field(ge=0)
    model_family: str | None = None


def parse_prompt_markdown(
    raw_text: str,
    *,
    is_user_override: bool = False,
) -> PromptTemplateSpec:
    """Parse Markdown prompt template with YAML front-matter deterministically."""
    normalized = raw_text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        raise ValueError("Prompt template must begin with YAML front-matter '---'")
    end_idx = normalized.find("\n---\n", 4)
    if end_idx == -1:
        raise ValueError("Prompt template missing closing YAML front-matter '---'")

    raw_yaml = normalized[4:end_idx]
    body = normalized[end_idx + 5 :].strip()
    meta = yaml.safe_load(raw_yaml)
    if not isinstance(meta, dict):
        raise ValueError("Prompt front-matter must parse to a YAML mapping.")

    prompt_id = str(meta.get("id", "")).strip()
    version = str(meta.get("version", "")).strip()
    if not prompt_id or not version:
        raise ValueError("Prompt front-matter requires non-empty 'id' and 'version'.")
    if not body:
        raise ValueError(f"Prompt '{prompt_id}' has an empty template body.")

    req_vars = tuple(str(v) for v in (meta.get("required_variables") or ()))
    weights = {str(k): float(v) for k, v in (meta.get("section_weights") or {}).items()}
    overrides = {str(k): str(v) for k, v in (meta.get("model_overrides") or {}).items()}
    content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    return PromptTemplateSpec(
        prompt_id=prompt_id,
        version=version,
        required_variables=req_vars,
        max_tokens=int(meta.get("max_tokens", 4096)),
        section_weights=weights,
        output_schema_name=str(meta.get("output_schema_name", "")),
        model_overrides=overrides,
        template_body=body,
        content_hash=content_hash,
        is_user_override=is_user_override,
    )


class PromptLibrary:
    """Manages built-in versioned prompts + customizable user overrides & diffs."""

    def __init__(
        self,
        *,
        builtin_dir: Path | None = None,
        user_overrides_dir: Path | None = None,
    ) -> None:
        self._builtin_dir = builtin_dir or _DEFAULT_PROMPTS_DIR
        self._user_dir = user_overrides_dir

    def _load_dir(
        self, directory: Path, *, is_override: bool
    ) -> dict[str, tuple[PromptTemplateSpec, str]]:
        loaded: dict[str, tuple[PromptTemplateSpec, str]] = {}
        if not directory.is_dir():
            return loaded
        for path in sorted(directory.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            spec = parse_prompt_markdown(raw, is_user_override=is_override)
            loaded[spec.prompt_id] = (spec, raw)
        return loaded

    def list_templates(self) -> tuple[PromptTemplateSpec, ...]:
        """List effective prompts (user overrides shadowing built-ins by prompt_id)."""
        builtins = self._load_dir(self._builtin_dir, is_override=False)
        merged: dict[str, PromptTemplateSpec] = {k: v[0] for k, v in builtins.items()}
        if self._user_dir is not None:
            overrides = self._load_dir(self._user_dir, is_override=True)
            for k, (spec, _) in overrides.items():
                merged[k] = spec
        return tuple(merged[k] for k in sorted(merged))

    def get_template(self, prompt_id: str) -> PromptTemplateSpec:
        """Fetch effective PromptTemplateSpec by prompt_id."""
        for spec in self.list_templates():
            if spec.prompt_id == prompt_id:
                return spec
        raise KeyError(f"Unknown prompt template '{prompt_id}'")

    def render(
        self,
        prompt_id: str,
        variables: Mapping[str, object],
        *,
        model_family: str | None = None,
    ) -> PromptRenderResult:
        """Render template enforcing required variables and token budget limits."""
        spec = self.get_template(prompt_id)
        missing = [
            key for key in spec.required_variables if key not in variables or variables[key] is None
        ]
        if missing:
            raise ValueError(
                f"Prompt '{prompt_id}' missing required variables: {', '.join(missing)}"
            )

        def _subst(match: re.Match[str]) -> str:
            var_name = match.group(1)
            if var_name not in variables:
                raise ValueError(
                    f"Prompt '{prompt_id}' template placeholder '{{{{{var_name}}}}}' missing."
                )
            return str(variables[var_name])

        rendered = _VAR_PATTERN.sub(_subst, spec.template_body)
        if model_family and model_family in spec.model_overrides:
            rendered = f"{rendered}\n\n[Model Directive: {spec.model_overrides[model_family]}]"

        toks = estimate_tokens(rendered)
        if toks > spec.max_tokens:
            raise ValueError(
                f"Prompt '{prompt_id}' token estimate ({toks}) exceeds "
                f"max_tokens ({spec.max_tokens})."
            )

        return PromptRenderResult(
            prompt_id=spec.prompt_id,
            version=spec.version,
            prompt_hash=spec.content_hash,
            rendered_text=rendered,
            estimated_tokens=toks,
            model_family=model_family,
        )

    def save_user_override(self, prompt_id: str, raw_markdown: str) -> PromptTemplateSpec:
        """Validate and persist a user-customized override markdown template."""
        if self._user_dir is None:
            raise ValueError("user_overrides_dir must be configured to save prompt overrides.")
        spec = parse_prompt_markdown(raw_markdown, is_user_override=True)
        if spec.prompt_id != prompt_id:
            raise ValueError(
                f"Override front-matter id '{spec.prompt_id}' does not match '{prompt_id}'."
            )
        self._user_dir.mkdir(parents=True, exist_ok=True)
        (self._user_dir / f"{prompt_id}.md").write_text(raw_markdown, encoding="utf-8")
        return spec

    def diff_user_override(self, prompt_id: str) -> str:
        """Return unified diff comparing active user override against built-in default."""
        builtins = self._load_dir(self._builtin_dir, is_override=False)
        if prompt_id not in builtins:
            raise KeyError(f"Unknown built-in prompt '{prompt_id}'")
        _, base_raw = builtins[prompt_id]
        if self._user_dir is None:
            return ""
        overrides = self._load_dir(self._user_dir, is_override=True)
        if prompt_id not in overrides:
            return ""
        _, ov_raw = overrides[prompt_id]
        diff = difflib.unified_diff(
            base_raw.splitlines(keepends=True),
            ov_raw.splitlines(keepends=True),
            fromfile=f"builtin/{prompt_id}.md",
            tofile=f"user/{prompt_id}.md",
        )
        return "".join(diff)

    def reset_user_override(self, prompt_id: str) -> bool:
        """Delete user override file so built-in default template is restored."""
        if self._user_dir is None:
            return False
        target = self._user_dir / f"{prompt_id}.md"
        if target.is_file():
            target.unlink()
            return True
        return False

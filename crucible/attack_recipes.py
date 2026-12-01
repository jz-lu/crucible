"""An inert replay recipe stored as an ordinary, hash-bound source file.

This describes a contributor's intended invocation. It does not attest that
the invocation ran, install dependencies, or make the program safe to run.
"""
import json
from typing import Literal

from pydantic import Field, StrictStr, field_validator, model_validator

from .schemas import Input

RECIPE_PATH = "attack/reproduce.json"
MAX_RECIPE_BYTES = 16 * 1024


class AttackRecipe(Input):
    format: Literal["crucible-attack-recipe-v1"]
    runtime: StrictStr = Field(min_length=1, max_length=160)
    entrypoint: StrictStr = Field(min_length=1, max_length=240)
    argv: list[StrictStr] = Field(min_length=2, max_length=32)
    dependency_files: list[StrictStr] = Field(max_length=16)
    input_format: Literal["crucible-challenge-v1"]
    output_format: Literal["hex-shared-secret-stdout-v1", "candidate-json-stdout-v1"]

    @field_validator("runtime")
    @classmethod
    def runtime_text(cls, value):
        if not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Describe the runtime and version on one line.")
        return value

    @model_validator(mode="after")
    def invocation(self):
        if any(not arg or len(arg) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in arg)
               or (("{" in arg or "}" in arg) and arg != "{challenge}") for arg in self.argv):
            raise ValueError("Use bounded argv strings and one standalone {challenge} placeholder.")
        if self.argv.count("{challenge}") != 1 or self.entrypoint not in self.argv:
            raise ValueError("The invocation must name its entrypoint and the original challenge file.")
        if len(set(self.dependency_files)) != len(self.dependency_files) or self.entrypoint in self.dependency_files:
            raise ValueError("Dependency files must be unique.")
        return self


def parse_recipe(content, filenames):
    """Validate a reserved recipe file and its references; never execute it."""
    if len(content.encode("utf-8")) > MAX_RECIPE_BYTES:
        raise ValueError("The replay recipe must be at most 16 KiB.")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate replay recipe field.")
            result[key] = value
        return result

    try:
        value = json.loads(content, object_pairs_hook=pairs)
    except RecursionError:
        raise ValueError("Replay recipe nesting is too deep.") from None
    recipe = AttackRecipe.model_validate(value)
    # SourceBundle separately validates portable names, including case aliases.
    # References must identify those exact bytes, not a path outside the bundle.
    for name in [recipe.entrypoint, *recipe.dependency_files]:
        if name not in filenames or name == RECIPE_PATH:
            raise ValueError("Recipe entrypoint and dependency files must be included in the source snapshot.")
    return recipe

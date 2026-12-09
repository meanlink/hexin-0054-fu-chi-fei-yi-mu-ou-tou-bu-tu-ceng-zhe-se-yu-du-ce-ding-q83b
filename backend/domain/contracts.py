from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Reflectance = Annotated[float, Field(ge=0, le=1)]
ScanRow = Annotated[list[Reflectance], Field(min_length=8, max_length=8)]
Zone = Annotated[int, Field(ge=0, le=7)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class SampleInput(Body):
    recipe_id: int = Field(ge=1)
    sample_code: str = Field(pattern=r"^[A-Z0-9-]{3,30}$")
    coats: int = Field(ge=1, le=4)
    scan: list[ScanRow] = Field(min_length=5, max_length=5)


class Replacement(SampleInput):
    touched_zones: list[Zone] = Field(min_length=1, max_length=8)


class ArchiveNote(Body):
    note: str = Field(min_length=4, max_length=250)

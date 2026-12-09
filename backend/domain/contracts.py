from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Reflectance = Annotated[float, Field(ge=0, le=1)]
ScanRow = Annotated[list[Reflectance], Field(min_length=8, max_length=8)]
Zone = Annotated[int, Field(ge=0, le=7)]
ShiftCode = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,16}$")]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class SampleInput(Body):
    recipe_id: int = Field(ge=1)
    sample_code: str = Field(pattern=r"^[A-Z0-9-]{3,30}$")
    coats: int = Field(ge=1, le=4)
    scan: list[ScanRow] = Field(min_length=5, max_length=5)
    shift_code: ShiftCode | None = None
    shift: ShiftCode | None = None

    @model_validator(mode="after")
    def one_shift(self):
        if self.shift_code and self.shift and self.shift_code != self.shift:
            raise ValueError("shift_code and shift disagree")
        if self.shift_code is None:
            self.shift_code = self.shift
        return self


class Replacement(SampleInput):
    touched_zones: list[Zone] = Field(min_length=1, max_length=8)


class BlankInput(Body):
    blank_code: str = Field(pattern=r"^[A-Z0-9-]{3,30}$")
    shift_code: ShiftCode
    phase: Literal["pre", "mid"]
    scan: list[ScanRow] = Field(min_length=5, max_length=5)


class BatchSamples(Body):
    samples: list[SampleInput] = Field(min_length=1, max_length=400)
    shift_code: ShiftCode | None = None


class RecalibrateRequest(Body):
    shift_code: ShiftCode


class ArchiveNote(Body):
    note: str = Field(min_length=4, max_length=250)

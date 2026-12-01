from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportAsset(StrictModel):
    id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    namespace: str = Field(default="general", min_length=1, max_length=200)
    type: str = Field(default="asset", min_length=1, max_length=80)
    kind: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    tags: list[str] = Field(default_factory=list, max_length=50)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id", "name", "namespace", "type")
    @classmethod
    def nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class ImportRelationship(BaseModel):
    """Relationship between two assets in an import batch.

    Accepts both ``type`` (canonical) and ``edge_type`` (legacy / metadata-graph
    format) so that files produced by the metadata-graph parser or written by
    hand with either field name are accepted without a manual edit.
    """

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=200)
    target_id: str = Field(min_length=1, max_length=200)
    type: str = Field(default="declared_dependency", min_length=1, max_length=120)
    provenance: str | None = Field(default=None, max_length=1000)
    source_column: str | None = Field(default=None, min_length=1, max_length=256)
    target_column: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="before")
    @classmethod
    def _normalise_edge_type(cls, data: Any) -> Any:
        """Accept ``edge_type`` as an alias for ``type``.

        The metadata-graph JSON format and the hand-authored demo files use
        ``edge_type``; the envelope contract uses ``type``.  Normalise here so
        neither the commit route nor the caller ever needs to do it manually.
        ``edge_type`` is stripped after promotion so ``extra="forbid"`` does not
        reject it.
        """
        if isinstance(data, dict) and "edge_type" in data and "type" not in data:
            data = dict(data)           # do not mutate the caller's dict
            data["type"] = data.pop("edge_type")
        elif isinstance(data, dict) and "edge_type" in data:
            # Both present: canonical "type" wins; silently drop the alias.
            data = {k: v for k, v in data.items() if k != "edge_type"}
        return data

    @model_validator(mode="after")
    def column_pairs_are_complete(self) -> "ImportRelationship":
        if (self.source_column is None) != (self.target_column is None):
            raise ValueError("source_column and target_column must be provided together")
        return self


class ImportSource(StrictModel):
    kind: Literal["upload"]
    ref: str = Field(min_length=1, max_length=255)


class ImportEnvelope(StrictModel):
    contract_version: Literal["kairos.ingest.v1"]
    source: ImportSource
    idempotency_key: str = Field(min_length=1, max_length=256)
    assets: list[ImportAsset] = Field(max_length=1000)
    relationships: list[ImportRelationship] = Field(default_factory=list, max_length=2000)

    @field_validator("idempotency_key")
    @classmethod
    def valid_key(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

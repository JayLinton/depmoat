"""Shared test helpers and deterministic fake RegistryClient (no real network calls)."""

from __future__ import annotations

from dataclasses import dataclass, field

from depmoat.models import Ecosystem, PackageMetadata
from depmoat.popular import normalize_package_name


@dataclass
class FakeRegistryClient:
    """In-memory injectable RegistryClient for unit and CLI tests."""

    records: dict[tuple[Ecosystem, str], PackageMetadata] = field(default_factory=dict)
    calls: list[tuple[Ecosystem, str]] = field(default_factory=list)

    def add(self, metadata: PackageMetadata) -> None:
        key = (metadata.ecosystem, normalize_package_name(metadata.name, metadata.ecosystem))
        self.records[key] = metadata

    def fetch_metadata(self, package: str, ecosystem: Ecosystem) -> PackageMetadata:
        normalized = normalize_package_name(package, ecosystem)
        self.calls.append((ecosystem, normalized))
        key = (ecosystem, normalized)
        if key in self.records:
            return self.records[key]
        return PackageMetadata(name=normalized, ecosystem=ecosystem, exists=False)

"""Descriptive profiles of how RDF data populates an ontology."""

from ._version import SCHEMA_VERSION, __version__
from .pipeline import profile_files, profile_files_as_profile, profile_snapshot, text_report
from .population import (
    PLACEHOLDER_BASE,
    InputInfo,
    ObservationContext,
    PopulationProfile,
    ProfileOptions,
    profile_population,
)

__all__ = [
    "PLACEHOLDER_BASE",
    "SCHEMA_VERSION",
    "InputInfo",
    "ObservationContext",
    "PopulationProfile",
    "ProfileOptions",
    "__version__",
    "profile_files",
    "profile_files_as_profile",
    "profile_snapshot",
    "profile_population",
    "text_report",
]

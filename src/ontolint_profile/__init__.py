"""Descriptive profiles of how RDF data populates an ontology."""

from ._version import SCHEMA_VERSION, __version__
from .population import (
    InputInfo,
    ObservationContext,
    PopulationProfile,
    ProfileOptions,
    profile_files,
    profile_population,
)

__all__ = [
    "SCHEMA_VERSION",
    "InputInfo",
    "ObservationContext",
    "PopulationProfile",
    "ProfileOptions",
    "__version__",
    "profile_files",
    "profile_population",
]

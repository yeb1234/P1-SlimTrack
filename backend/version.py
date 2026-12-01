"""Single source of truth for the SlimTrack product version.

Product versioning is independent from API route versions (`/api/v1`,
`/api/v2`) and from Alembic/content versions. The release process is documented
in ``docs/VERSIONING.md``.
"""

APP_NAME = "SlimTrack"
API_VERSION = "v2"

# Keep this in one place: backend.main, /version and release scripts read it.
__version__ = "1.3.0"
APP_VERSION = __version__


def version_info() -> dict:
    """Return the machine-readable version payload used by ``GET /version``."""
    return {
        "service": APP_NAME,
        "version": __version__,
        "api": API_VERSION,
    }

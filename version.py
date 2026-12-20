"""Single source of truth for the CantoWork release version.

Bump __version__ before running packaging/build_release.ps1 — the app build,
the release manifest, the installer and the website all read it from here.
"""

__version__ = "1.7.0"
APP_NAME = "CantoWork"
PUBLISHER = "CantoWork"

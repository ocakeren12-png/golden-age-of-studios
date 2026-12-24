# Cross-platform release status

The app currently uses Python's standard-library Tkinter GUI and has not been packaged or tested on Windows or macOS. The GitHub Actions workflow runs the unit suite on Windows, macOS, and Linux, but it does not build installers.

Required release work still includes actual per-OS application testing and builds for Windows installer/MSI, macOS app/DMG, and Linux AppImage/DEB/RPM; application icons and metadata; clean install/uninstall checks; and signing/notarization configuration supplied by the release owner. No signing credentials are included.

Do not announce support for an installable platform artifact until that artifact has been built and installed on its target platform.

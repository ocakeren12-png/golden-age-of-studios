# Cross-platform releases

Tagging `v*` runs `.github/workflows/release.yml`:

- Windows: PyInstaller executable wrapped by an Inno Setup installer.
- macOS: PyInstaller app bundle packaged into a DMG. Signing and notarization may be enabled with Apple Developer credentials.
- Linux: PyInstaller application packaged as an AppImage and Debian `.deb`.

The workflows do not claim a successful install until the actual artifact exists. Maintainers must smoke-test each artifact on the target OS, supply signing credentials for signed release builds, and upload the artifacts to the GitHub Release.

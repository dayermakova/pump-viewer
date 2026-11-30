# Release version contract

- Python/package version: `0.9.0`
- Release channel: `beta`
- User-facing label: `0.9.0 beta`
- Git tag: `v0.9.0-beta`
- macOS artifact name: `PumpViewer-0.9.0-beta-macos-arm64.dmg`
- `CFBundleShortVersionString`: `0.9.0`
- `CFBundleVersion`: `0.9.0`
- Additional Info.plist key: `PumpViewerReleaseChannel = beta`

The package version remains `0.9.0`; the prerelease channel is separate. This
keeps PEP 440/package metadata clean while presenting the beta label in the GUI,
CLI, release name and artifact filename.

# Pump Viewer 1.0.0

First public distribution of Pump Viewer for Apple Silicon Macs. Free to use under the proprietary licence; third-party components remain under their respective licences.

## Highlights

- Hydraulic head and drawdown maps, interactive 3D views, sections, saved-time playback and cell time series.
- Available water-budget outputs and observation locations.
- Frozen-field particle trajectories, estimated travel times, and particle/camera animation.
- PNG and CSV export; GIF and PNG sequence animation export; MP4 export with an external compatible FFmpeg.
- Experimental support for selected MT3DMS concentration and deformation output formats.

## Platform and installation

Apple Silicon (arm64), macOS 26.0 or later. Validated target: macOS 26.7.3. Other 26.x versions have not been independently validated. No Windows, Intel Mac or Linux release in this version.

The app is ad-hoc signed, not signed with Developer ID and not notarized by Apple. Gatekeeper may require individual approval or prevent installation. Follow the installation instructions in README and verify the SHA-256 checksum. Never disable system-wide protections.

FFmpeg is not included. MP4 requires a separately installed FFmpeg with libx264. GIF and PNG sequence exports remain available without it.

## Scientific scope

Pump Viewer reads saved simulation results; it is not a groundwater solver. Drawdown requires a compatible baseline. Particle trajectories are calculated in a frozen flow field and are not a transient tracking solution. Vertical exaggeration is display-only. Native binary PMWIN porosity and some observation and deformation formats are unsupported. MT3DMS and deformation support are experimental. Independently validate engineering conclusions.

## Distribution and third-party licences

- Download `PumpViewer-1.0.0-macos-arm64.dmg` and verify it against `SHA256SUMS.txt`.
- See `BUILD_MANIFEST.json` for actual dependency versions and original build provenance. The final public filename may differ from the accepted candidate's filename; the binary contents and checksum are unchanged.
- See `THIRD_PARTY_NOTICES.zip`, `LGPL_SOURCE_ACCESS.md` and `LGPL_REPLACEMENT_GUIDE.md` for third-party notices, corresponding-source downloads and library replacement rights.
- See `SECURITY_1.0.0.md` for the final release-specific security assessment. Use trusted local models and images only.

The automatically generated GitHub source-code archives contain this distribution repository's documentation, not the closed application source. The applicable third-party source archives are separate release assets.

---

## Русский

Первый публичный выпуск Pump Viewer для Mac с Apple Silicon. Бесплатное использование, включая коммерческое, на условиях закрытой лицензии. Сторонние компоненты сохраняют свои лицензии.

Возможности: карта и интерактивное 3D-представление напоров и понижений, разрезы, временные ряды и воспроизведение сохранённых моментов расчёта, водный баланс, наблюдательные точки, траектории частиц в замороженном поле, анимации камеры и частиц, экспорт PNG/CSV/GIF/PNG sequence/MP4. Поддержка отдельных форматов MT3DMS и деформации экспериментальная.

Требуется macOS 26.0+, arm64; проверенная целевая конфигурация — macOS 26.7.3. Приложение не имеет Developer ID и нотарификации Apple; возможны ограничения Gatekeeper. FFmpeg не включён, требуется только для MP4. Это визуализатор результатов, а не решатель MODFLOW; результаты необходимо независимо проверять. См. README, LICENSE, лицензионные материалы и сведения о безопасности для этого релиза.

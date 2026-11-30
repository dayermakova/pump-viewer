# Pump Viewer 1.0.0

[English](#english) · [Русский](#русский) · [Releases](https://github.com/dayermakova/pump-viewer/releases)

## Русский

Pump Viewer — настольное приложение для анализа и визуализации результатов гидрогеологического моделирования. Оно позволяет изучать распределение напоров и понижений по слоям и сохранённым моментам времени, анализировать разрезы, траектории частиц и водный баланс, а также готовить иллюстрации и анимации.

### Возможности

- Чтение поддерживаемых проектов PMWIN и MODFLOW-2005/NWT и сохранённых результатов расчёта.
- Карта и интерактивная 3D-визуализация, вертикальные разрезы, выбор ячеек и временные ряды.
- Понижение напора Δh = h_baseline − h при наличии совместимого фонового расчёта.
- Просмотр сохранённых моментов модельного времени, изолинии и настраиваемые шкалы.
- Анализ доступных результатов водного баланса и наблюдательных точек. Сравнение с измерениями возможно только при наличии корректно прочитанных наблюдений.
- Траектории частиц в замороженном поле скоростей, оценочное время движения с учётом эффективной пористости, анимация частиц и камеры.
- Экспорт PNG, CSV, GIF, последовательностей PNG и MP4 (с отдельно установленным FFmpeg).
- Экспериментальное чтение поддерживаемых результатов MT3DMS и деформации; доступность зависит от формата и наличия файлов модели.

### Установка

Требуется Mac с Apple Silicon (arm64) и macOS 26.0 или новее. Целевая проверенная конфигурация — macOS 26.7.3; совместимость с другими версиями 26.x не гарантируется без отдельной проверки. Windows, Intel Mac и Linux не входят в публичную поставку 1.0.0.

1. Откройте [Releases](https://github.com/dayermakova/pump-viewer/releases). Если релиз 1.0.0 опубликован, скачайте `PumpViewer-1.0.0-macos-arm64.dmg` и `SHA256SUMS.txt`.
2. В Terminal из каталога загрузки выполните `shasum -a 256 -c SHA256SUMS.txt` для загруженных файлов либо сравните `shasum -a 256 PumpViewer-1.0.0-macos-arm64.dmg` с соответствующей строкой списка. Отсутствующие необязательные файлы в полном списке дают сообщение о невозможности проверки этих файлов.
3. Откройте DMG, скопируйте PumpViewer.app в доступную вам папку приложений и откройте его.
4. Приложение имеет ad-hoc подпись, но не подписано Developer ID и не нотарифицировано Apple. Gatekeeper может заблокировать обычный запуск. При необходимости используйте только предусмотренный Apple порядок индивидуального разрешения запуска для доверенного приложения: [Apple Support](https://support.apple.com/guide/mac-help/open-a-mac-app-from-an-unidentified-developer-mh40616/mac). Не отключайте системную защиту целиком. Если macOS не позволяет открыть приложение безопасным штатным способом, прекратите установку и обратитесь к издателю.

FFmpeg не включён. Для MP4 нужен отдельно установленный совместимый FFmpeg с H.264/libx264. Укажите его путь в диалоге экспорта либо используйте доступный в PATH экземпляр. Для GIF и последовательности PNG FFmpeg не требуется.

### Научные ограничения

Программа не является решателем MODFLOW и не изменяет исходные файлы модели. Она визуализирует сохранённые результаты и выполняет вспомогательный анализ. Вертикальное преувеличение меняет только изображение, не физические значения. Анимация между сохранёнными моментами не создаёт новых результатов расчёта. Траектории в замороженном поле не заменяют полноценный transient particle tracking. Нативный бинарный PMWIN .POR, часть форматов наблюдений и деформаций не поддерживаются; MT3DMS и деформации имеют экспериментальный статус. Отсутствующие данные не следует интерпретировать как нулевые значения. Пользователь самостоятельно проверяет инженерные выводы.

Открывайте только доверенные локальные модели и изображения. Сведения о версии Qt и актуальные ограничения безопасности приведены в материалах соответствующего релиза. Приложение не предназначено для обработки недоверенных сетевых данных или для работы в качестве сетевого сервиса.

### Лицензия и поддержка

Бесплатное использование, включая коммерческие задачи, разрешено на условиях [LICENSE](LICENSE). Собственный код Pump Viewer закрыт. Правообладатель — Дарья Ермакова. Сторонние компоненты сохраняют свои лицензии; тексты уведомлений и условия доступа к соответствующим исходникам поставляются с приложением и в материалах релиза. Публичный репозиторий является витриной дистрибуции, а не исходным репозиторием приложения.

Сообщения об ошибках: [Issues](https://github.com/dayermakova/pump-viewer/issues). Не прикладывайте конфиденциальные модели, персональные данные или секреты. Укажите версию приложения, macOS, формат данных и способ воспроизведения проблемы.

## English

Pump Viewer is a desktop application for exploring groundwater modelling results. It provides layer-by-layer and time-dependent views of hydraulic head and drawdown, cross-sections, particle trajectories and water-budget outputs, together with tools for producing technical illustrations and animations.

### Features

- Read supported PMWIN and MODFLOW-2005/NWT projects and saved simulation outputs.
- Map and interactive 3D views, cross-sections, cell inspection and time series.
- Drawdown Δh = h_baseline − h when a compatible baseline is available.
- Playback of saved model times, contours and configurable colour scales.
- Inspect available water-budget results and observation locations; measured-data comparisons require correctly decoded observations.
- Frozen-field particle paths, estimated travel times using effective porosity, particle animation and camera animation.
- Export PNG, CSV, GIF, PNG sequences and MP4 (with separately installed FFmpeg).
- Experimental reading of supported MT3DMS and deformation results, subject to input-format and data availability.

### Installation

Requires an Apple Silicon Mac (arm64) running macOS 26.0 or later. The validated target configuration is macOS 26.7.3; other 26.x versions are not independently validated. Windows, Intel Macs and Linux are outside the public 1.0.0 distribution scope.

1. Open [Releases](https://github.com/dayermakova/pump-viewer/releases). Once version 1.0.0 is published, download `PumpViewer-1.0.0-macos-arm64.dmg` and `SHA256SUMS.txt`.
2. From the download directory in Terminal, run `shasum -a 256 -c SHA256SUMS.txt` for downloaded files, or compare the output of `shasum -a 256 PumpViewer-1.0.0-macos-arm64.dmg` to the corresponding entry. Files listed in the complete manifest but not downloaded will be reported as missing.
3. Open the DMG, copy PumpViewer.app to a suitable Applications folder and launch it.
4. The application is ad-hoc signed; it has no Apple Developer ID signature and is not notarized. Gatekeeper may prevent normal launch. If necessary, follow Apple's documented per-application approval procedure for trusted software: [Apple Support](https://support.apple.com/guide/mac-help/open-a-mac-app-from-an-unidentified-developer-mh40616/mac). Do not disable system-wide security. If macOS does not allow a supported safe launch, stop and contact the publisher.

FFmpeg is not bundled. MP4 export requires a separately installed compatible FFmpeg with H.264/libx264. Select the executable in the export dialog or use an executable available on PATH. GIF and PNG sequence export do not require FFmpeg.

### Scientific limitations

Pump Viewer is not a MODFLOW solver and does not modify the original model files. It visualizes saved results and performs supporting analyses. Vertical exaggeration affects the display only. Playback does not generate new simulation results between saved times. Frozen-field particle tracking is not transient particle tracking. Native binary PMWIN .POR and some observation and deformation formats are unsupported; MT3DMS and deformation support are experimental. Missing data must not be interpreted as zero. Independently validate engineering results.

Use only trusted local models and images. Consult the release materials for the bundled Qt version and applicable security limitations. The application is not intended for untrusted network data or use as a network service.

### Licence and support

Free use, including commercial use, is permitted under [LICENSE](LICENSE). The proprietary application source is closed. Copyright holder: Daria Ermakova. Third-party components retain their own licences; notices and corresponding-source access information are supplied with the application and the release materials. This repository is a distribution repository, not the application's source repository.

Report problems via [Issues](https://github.com/dayermakova/pump-viewer/issues). Do not upload confidential models, personal data or secrets. Include the application version, macOS version, input format and reproduction steps.

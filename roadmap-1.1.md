# Pump Viewer 1.1 — proposed roadmap

Community backlog, not a release promise. Discuss scope before implementing. `good first issue` denotes a bounded starting task; maintainers can split or refine it.

## PV11-01: Document reproducible sample-model workflows

Labels: documentation,good first issue

Add a small, publicly redistributable PMWIN or MF6 walkthrough with source provenance and commands.

Acceptance: A newcomer can open the model, select a layer/time, inspect a budget and export an image using the guide.

## PV11-02: Improve model-open progress and error messages

Labels: enhancement,good first issue

Review the loading dialog lifecycle, cancellation and actionable errors on macOS and Linux.

Acceptance: Successful load leaves no stray dialog; invalid input identifies the missing or unsupported file; cancellation preserves the prior model.

## PV11-03: Make FFmpeg and GIF export prerequisites explicit

Labels: documentation,good first issue

Document optional encoder dependencies and how to diagnose missing FFmpeg or Pillow.

Acceptance: Guide describes PNG/GIF/MP4 prerequisites and a reproducible small export check.

## PV11-04: Add drawdown reference provenance to all exports

Labels: enhancement,science

Audit PNG, video, CSV and PDF outputs for consistent reference metadata and units.

Acceptance: Every applicable export identifies its selected reference, saved TOTIM or source and sign convention; synthetic numerical checks agree.

## PV11-05: Expand synthetic scientific reference cases

Labels: science,help wanted

Add analytically checkable transient head and budget cases without private mm4 data.

Acceptance: Fixtures document assumptions, tolerances, units and independent expected results; regressions fail on incorrect sign or reference.

## PV11-06: Profile large-model interaction and memory

Labels: performance,help wanted

Measure first-map latency, time-slider response, memory and lazy CBC access using reproducible synthetic grids.

Acceptance: Publish environment, dimensions, timings and memory; avoid unnecessary eager reads; preserve numerical output.

## PV11-07: Improve Linux source-install and OpenGL troubleshooting

Labels: documentation,good first issue

Document supported graphical environments and common Qt/VTK startup errors.

Acceptance: Instructions tested on at least one Linux desktop; distinguish source support from unavailable packaged binaries.

## PV11-08: Assess DISV and transport format coverage

Labels: science,help wanted

Inventory unsupported or partially supported DISV/GWT cases before implementing extensions.

Acceptance: Provide reproducible cases, explicit limits and independent comparison targets; no unsupported format silently accepted.

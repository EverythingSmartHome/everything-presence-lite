# Lite firmware releases

Write the full notes in `release-notes/<version>.md`. In [release-notes.json](../release-notes.json), add the matching project version without a leading `v`. Provide a short `summary` and an HTTPS `release_url`. Optional `sensors` entries replace the summary for a matching `sensor_variant`. Older Configurators display the common summary.

Run `node --test scripts/release-notes.test.js` from the repository root. To preview the index, create an empty output directory and run `node scripts/generate-firmware-index.js --version 1.5.1 --output-dir <directory>`.

The publishing workflow uses `--packaged` to read the version from the OTA manifests. It checks that every variant has a package and all versions match before adding the notes. Versions without a matching entry keep their existing OTA metadata. Editing the notes alone does not publish firmware.

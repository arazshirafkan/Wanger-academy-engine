# Visual Planning and Asset Management

## Purpose
Phase 6 introduces an offline storyboard and visual asset registry. Storyboards are created only from approved script drafts. Each scene is linked to a section in that script document, and can record a visual brief, shot type, animation brief, narration cue, linked assets, and claims already cited by that section.

## Asset provenance and rights
Assets are project-scoped metadata records. The registry stores a source URI and/or a caller-supplied local path, optional SHA-256, creator, rights holder, license name/URL, attribution text, human-reviewed rights status, and notes. Registration does not copy, download, upload, render, or inspect the file. A local path is descriptive metadata, not a promise that the file exists.

Rights states are pending, cleared, restricted, and unknown. Marking rights cleared requires a license, rights holder, or documented permission note. A licensed asset with no attribution text remains a readiness blocker. Human review is required; the engine does not infer a license from a URL or file extension.

## Scene traceability
A scene must reference a section in the storyboard's script document. Scene-to-claim links are permitted only for claims already cited by that exact section. Scene assets must belong to the same project as the storyboard. These checks prevent accidental cross-project and unsupported visual associations.

## Readiness
The visual storyboard readiness command reports an empty storyboard, missing linked asset, uncleared asset rights, and missing attribution text for licensed assets. Blockers prevent a clean readiness result; warnings identify incomplete planning. This report does not automatically approve, render, publish, or modify scripts.

## CLI
~~~bash
wanger-academy visual asset add <project-uuid> "Bridge diagram" --type diagram --source-uri https://example.org/diagram --creator "Studio" --license "CC BY 4.0" --attribution "Diagram by Studio, CC BY 4.0" --rights-status cleared --notes "Permission checked by editor"
wanger-academy visual asset list <project-uuid>
wanger-academy visual asset rights <asset-uuid> cleared --note "Reviewed license and attribution"
wanger-academy visual storyboard create <approved-script-uuid> "Bridge load path"
wanger-academy visual scene add <storyboard-uuid> <script-section-uuid> opening "Establishing shot" --visual-brief "Wide view of the bridge and river" --shot-type wide --position 0
wanger-academy visual scene attach-asset <scene-uuid> <asset-uuid> --role primary
wanger-academy visual scene link-claim <scene-uuid> <claim-uuid>
wanger-academy visual storyboard show <storyboard-uuid>
wanger-academy visual storyboard readiness <storyboard-uuid>
~~~

## Boundaries
No media bytes are ingested, copied, transformed, or generated. No stock provider, AI image/animation provider, arbitrary URL fetching, license interpretation, copyright legal advice, rendering, audio synchronization, or publishing is included. Rights clearance is a human assertion with a review note, not a legal determination.

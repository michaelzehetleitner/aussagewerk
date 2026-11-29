# Third-party notices

Original aussagewerk application code and documentation: Copyright 2026 Michael Zehetleitner. Licensed under GNU Affero General Public License version 3 only (SPDX: AGPL-3.0-only); see LICENSE. Third-party components retain their own terms. Company use is allowed; input documents and ordinary user data remain private and are not relicensed as application source. Project contact: GitHub Issues.

This source copy contains no Python environment, dependency wheels, executable tools, model weights or private corpus. Install independently downloaded components intact with their upstream license files. Any future binary/container redistribution needs the licenses, notices and corresponding-source material for the exact files shipped; this inventory does not clear such a distribution.

## Dependency licensing status

The source-release review found compatible declared routes for MIT, BSD, Apache-2.0, Python Software Foundation and applicable Mozilla/lesser-license components. PyMuPDF/MuPDF uses its AGPL route; an alternative commercial license is optional. Keep all upstream notices. The inherited Secret Labs permissions in regex remain unresolved: [the upstream clarification question](https://github.com/mrabarnett/mrab-regex/issues/622). The maintainer accepts the documented uncertainty for this public source alpha while continuing clarification; an authoritative resolution is not a prerequisite for this source release. Compatibility remains unresolved. This acceptance does not clear redistribution of a bundled binary or container environment.

Docling's Heron model is Apache-2.0; the pinned TableFormer v2.3.0 model uses Community Data License Agreement Permissive 2.0. Neither model is bundled. OCR tools, Git, Dolt, uv and optional GROBID are installed separately and retain their own licenses. Development dependencies are included in the lock inventory; they are not needed for end-user runtime.

## Exact locked external package versions

Aussagewerk has no locked external Python packages: its application code uses only the Python standard library, and this repository carries no lock file.

Aussagewerk application Python uses the standard library plus Git/Dolt commands. Its generated chain graph loads D3 7.9.0 from a CDN (ISC, Copyright 2010–2023 Mike Bostock); opening that graph makes an external request. D3 is not bundled. If vendored later, retain its full ISC license: https://github.com/d3/d3/blob/v7.9.0/LICENSE .

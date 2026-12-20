# 05 · Drawing annotations and location pins

**Outcome.** A site engineer taps the kitchen plan and opens the exact snag on the exact sheet. A newer drawing must never silently relocate the defect.

![Open drawing. Identify revision. Place a pin. Link snag or query. New revision issued? Yes — review location. Confirm a linked placement. No — keep original pin. Show it on the recorded sheet.](diagrams/05-drawings.svg)

## Staff flow

1. Design & files → Drawings → select a numbered revision and page. Show drawing number, revision, status and issue date if available. Clearly distinguish latest recorded from approved for site use.
2. Choose “Add pin”, tap a location, then link an existing project snag or question, or open its existing create form. Enter a short note and optional room. On phone, keep zoom and pan separate from pin placement and require confirmation.
3. Select a numbered pin to see the linked record. Use an equivalent keyboard-accessible list with page and room filters. Marking a snag resolved changes the pin display through the source record.
4. When a new revision arrives, list open pins from the previous revision under “Review locations”. Show old and new sheets side by side on desktop or switch between them on mobile. Reconfirm a location or leave it on the original.

## Engineering sequence

- Use `DrawingRevision` in `studioos/work_mgmt_models.py`. Support authorised PDFs and images first. A link without a stable accessible version remains link-only. Do not modify original NAS files or fetch arbitrary external links on the server.
- Render an immutable source version through an authorised, CSP-compatible viewer. Store revision ID, document version or fingerprint, page number, normalised coordinates in an unrotated page reference frame, rotation/crop metadata, target ID and creator. Reject coordinates outside the page.
- Transform pointer positions through zoom, rotation and crop on input. Reverse that transform for display. Use a link to the original pin when creating a reviewed placement on a new revision. Preserve old evidence.
- Restrict overlays and downloads using access to both source and linked record. Keep internal marks off client PDFs by default. A deliberately shared annotated copy would require its own preview and portal release.
- First ship point pins and the list. Defer freehand shapes, calibrated measurements, CAD editing and automatic alignment.

## Proof and rollout

- Test the four corners, centre, multiple pages, 90° rotation, crop, different device densities and repeated zoom. Require the rendered centre to remain within two CSS pixels at the tested scale.
- Replace a document under the same name, remove access, supersede a drawing and retry a failed pin save. Verify no silent remap, duplicate snag or private thumbnail leak.

**Decision.** Pilot with one small PDF set and a phone camera image. If rendering fails, keep the drawing register, revision reference and linked snag list usable.

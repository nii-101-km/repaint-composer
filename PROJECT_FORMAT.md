# Формат проекта / Project format

UTF-8 JSON with `version: 1`. Audio is referenced by absolute local path and SHA-256, not embedded or modified. Saving uses a temporary file in the destination directory, `fsync`, then `os.replace`.

```json
{
  "version": 1,
  "original": {"path": "/absolute/original.wav", "sha256": "..."},
  "context_seconds": 2.0,
  "scan_source": {"path": "/absolute/crop.flac", "sha256": "...", "offset": 12000},
  "scan_ignored": [],
  "tracks": [{
    "id": "stable-id",
    "name": "REPAINT A",
    "path": "/absolute/variant.wav",
    "sha256": "...",
    "regions": [{"start": 72000, "end": 100800}],
    "approximate": 0,
    "cached_offset": 0,
    "anchor": null,
    "metadata": {}
  }],
  "edits": [{"track_id": "stable-id", "region_index": 0,
             "start": 70799, "end": 102001, "offset": 0,
             "checks": {"alignment": "two_consistent_anchors_ncc_at_least_0.98_without_warnings",
                        "exact_identity_frames_each_side": 960,
                        "channels_checked": 2, "overlap": "none"}}]
}
```

All interval endpoints and offsets are integer samples; intervals are half-open `[start,end)`. Mask and user-anchor positions are on the generation timeline. `approximate`/`cached_offset` describe the placement of generation time zero on ORIGINAL; edit boundaries are on ORIGINAL. The optional `scan_source` records the exact source used to match future generations and its approximate offset on ORIGINAL; missing `scan_source` defaults to the project original. `scan_ignored` records hashes of manually removed tracks. The results-folder path and automatic-scan preference are stored separately in local machine settings. `metadata` preserves imported ACE-Step values and may contain prompts/lyrics, so project files can contain private text.

On open, original and all variants must exist and match their saved hashes; each saved edit is recomputed and compared to the stored interval/offset. Invalid, changed or unavailable inputs are refused. The JSON is not an authenticated archive, and does not bundle source audio. Session Undo/Redo history is not persisted; the current set of edits is persisted.

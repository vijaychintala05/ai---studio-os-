# 09 · Offline field work and recovery

**Outcome.** A supervisor knows what is only on the device, what reached StudioOS and which photos still need attention. Preserve the existing outbox. Do not promise that a closed browser can send data.

![Save on device. Submit to outbox. Reconnect. Reuse operation key. Receipt confirmed? Yes — link the saved record. Retry failed photos separately. No — check before retry. Keep draft and show reason.](diagrams/09-offline.svg)

## Existing foundation and limits

`studioos/static/outbox.js` already uses IndexedDB, filters by signed-in user and queues selected POST requests after network failures. It includes site reports, site expense submissions, tasks, time proposals, work proposals and evening status. `studioos/static/sw.js` caches the shell, not API responses. Do not expand the existing allowlist without review. Never queue sign-in, approvals, ledger posting or payments.

## Supervisor flow

1. Before leaving signal, open the project online. Explain which forms are available. If reference data is unavailable, offer a local note, never an invented project or supplier. No new offline sign-in.
2. Write a report. Distinguish “Draft on this device” from “Waiting to send”. Queue only after explicit submission. Show device storage failure immediately and retain visible input.
3. On reconnect, resume only for the same signed-in identity. Show progress per entry. The server rechecks access, dates, current project state and limits. Show the resulting record or review request, not a generic success.
4. If the report arrived but a photo failed, retry the photo independently. For a business rejection show the reason and an edit path. Confirm before discarding the last local copy.

## Engineering sequence

- Inventory each existing endpoint’s request key and response first. Generate a stable key before the first network attempt, including when online. Persist the payload and key together. An ambiguous timeout must reuse the same key. Check the original result before editing an uncertain send.
- Keep one sending lease across tabs with bounded retries for transient failures. Pause on session changes. Separate unsent, syncing, needs correction, pending review and confirmed. Never label queued work approved.
- Pilot text recovery first. Before adding attachments, agree on device privacy, sign-out handling and retention. Use a versioned local store, explicit quotas, resumable attachment identifiers, a parent receipt and independent per-file acknowledgements. Do not cache private API responses in the service worker.
- Keep older queue versions readable until drained. If support is paused, allow recovery of pending drafts without accepting new offline attachments.

## Proof and rollout

Use a service-worker-enabled browser and physical phones before release. Test airplane mode, cold reopen, storage exhaustion, two tabs, session switch, lost response after commit, 403, validation failure, five photos with one failed upload and an app upgrade with pending work. Require one parent and one copy of each successful file.

**Owner decision.** Approve device retention, attachment size and shared-device policy before enabling offline photos. Preserve current online capture throughout.

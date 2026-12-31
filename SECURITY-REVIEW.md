# Security review: ESP-IDF-Mobile + idf-entorno

**Review date:** 2026-12-31  
**Scope:** Public default-branch source reviewed for ESP-IDF-Mobile and idf-entorno. This is a focused static review, not a penetration test or legal opinion. Line numbers refer to the reviewed snapshots and may move.

## Context and limitations

IDF Motor runs on the same Android tablet and starts ESP-IDF 6.1.1 in proot; Studio connects to it through `127.0.0.1`. The user reports a fixed APK signing key, an environment SHA-256 check, and a GitHub integration test that pairs, builds, and reports errors. The test does not flash. Hardware coverage reported for this review is one Galaxy Tab S10 Plus and an ESP32-S3 SuperMini; measured builds were 164 seconds for a clean `MINIMAL_BUILD` and 10 seconds after a change. Those results are useful but do not establish compatibility with other devices.

## New-user failure evidence

Only one concrete fresh-checkout failure was substantiated; a third likely source-level failure could not be justified from the reviewed code.

1. **Building IDF Motor locally from a fresh checkout can fail on first render.** `Engine.meta` opens the generated `rootfs.properties` asset unconditionally (`idf-entorno/app/src/main/java/mx/cesar/idfprueba/Engine.kt:46-47`), and the initial screen reads `Engine.installed` (`MainActivity.kt:83-90`). A plain local Gradle build that omits asset generation/injection can therefore fail. The environment and APK workflows prepare the asset (`.github/workflows/entorno.yml:16-25`, `.github/workflows/apk.yml:17-27`), so this is not evidence that the published APK is broken.
2. **The build flow depends on IDF Motor's local service being up.** Studio calls `http://127.0.0.1:8765` (`ESP-IDF-Mobile/app/src/main/java/com/example/data/BuildServerClient.kt:217-228, 292`); IDF Motor starts the process through `EngineService.kt:50-53`, and the server binds loopback on port 8765 (`idf-entorno/imagen/idf_build_server.py:589-610`). A stopped service or failed bind prevents a build request from reaching the server. This is a conditional setup failure, not proof of a defect in the normal flow.
3. **No third likely code-level first-run failure was confirmed.** The reported single-tablet/single-board test scope leaves other Android devices, adapters, and ESP32 targets unverified, but no specific failure should be inferred without testing them.

## Security findings

| # | Severity | File | Lines | Finding | Confidence |
|---|---|---|---|---|---|
| 1 | Medium | `idf-entorno/imagen/idf_build_server.py`; `idf-entorno/app/src/main/java/mx/cesar/idfprueba/Engine.kt` | `332-373, 435-442, 603-615`; `60-68` | Project configure/build commands execute in the same proot filesystem as the persistent server token and other project workspaces. A malicious project can attempt to read those files and exfiltrate them if it can access the network. proot is not a security boundary between the build and server. | 9/10 |
| 2 | Medium | `ESP-IDF-Mobile/app/src/main/java/com/example/data/BuildServerClient.kt`; `idf-entorno/imagen/idf_build_server.py` | `217-228, 292`; `610` | Studio sends the bearer token and project ZIP over HTTP to loopback without authenticating the responding Android process. Another app can connect to the live listener, but normally cannot bind the same address/port while it is listening. Process impersonation requires the port to be free (for example during shutdown/startup or a failed start), when a rogue local listener could receive Studio's request. | 9/10 |

### ZIP and token controls observed

- Incoming project ZIPs have per-request limits: 32 MiB compressed body, 5,000 files, and 128 MiB total uncompressed file data. The server requires `Content-Length` and rejects absolute paths, `..` path components, NULs, and drive-qualified paths (`idf_build_server.py:47-76, 482-493, 535-555`). No direct ZIP-slip issue was established in this review.
- ZIP symlink metadata is read as file data; it is not directly materialized as a filesystem symlink (`idf_build_server.py:50-65, 311-321`). Workspace sync does not resolve/check every destination against symlinked parents (`:311-321`); this is a residual containment concern, not proof that the uploaded ZIP itself can create an escaping symlink.
- The server executes project configuration/build subprocesses in its rootfs (`:332-373`). Therefore the more significant risk is execution of untrusted project build scripts with access to the server's private rootfs files and network, not an obvious archive path traversal.
- The token is generated with `secrets.token_urlsafe(32)` and persisted at `~/.idf-mobile/token`; the code requests mode `0600` for the file and `0700` for the directory (`idf_build_server.py:435-442, 603-615`). Ordinary server restarts reuse it; it has no time-based expiry, and `--new-token` is the rotation path (`:435-460, 604`). The code does not explicitly tighten permissions of already-existing files/directories.
- Pairing uses a six-digit code with a 10-minute lifetime and five attempts (`idf_build_server.py:20-21, 443-460`). Authenticated calls require the exact bearer header and constant-time comparison; `/health` is unauthenticated and reports only basic state (`:525-547`).
- Studio stores its token in private `SharedPreferences` and excludes the preference from backup/device transfer; no Android Keystore encryption is shown (`ESP-IDF-Mobile/app/src/main/java/com/example/data/BuildServerTokenStore.kt:5-22`; `app/src/main/res/xml/backup_rules.xml:2-4`; `data_extraction_rules.xml:2-8`).
- ZIP and entry limits are per request. A separate cap on concurrent request handlers/ZIP parsing was not established; queue admission occurs after body reading and parsing (`idf_build_server.py:18-19, 232-235, 554-555`). This is a resource-exhaustion hardening concern, not a demonstrated exploit.

## GPL-2.0 distribution note for proot

The repository identifies bundled proot as GPL-2.0 and publishes an APK. Before distributing an APK that contains it, verify the exact proot revision and license text, preserve copyright/license notices, and provide recipients the complete corresponding source for the shipped binary, including applicable patches/modifications and scripts used to control compilation and installation. GPL-2.0 §3 permits source to accompany the object code or, when its conditions are met, a written offer; an APK alone is not the source offer. Do not impose additional restrictions that conflict with GPL rights.

This does **not** by itself establish that the entire Android application is a derivative work subject to GPL-2.0; that depends on how proot and the app are combined/distributed. Review the packaging and app/proot boundary with qualified licensing counsel. This is a compliance checklist, not a legal conclusion that the current release violates the license.

## Recommended handling

Treat project builds as execution of user-selected code. Keep the token and unrelated workspaces outside the build process's reachable filesystem, and avoid sending the bearer token to an unauthenticated local listener. Preserve the existing ZIP limits and path checks; evaluate aggregate concurrency/resource limits and test archive edge cases. Keep release provenance for the exact proot source and include the corresponding GPL materials with each distributed APK.

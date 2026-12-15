# OLLVM branch evaluation

Rechecked 2026-12-15. A candidate range is a build policy. Only successful Android builds in the [index](../index.json) are available for installation.

| Candidate | Recent maintenance | Pass coverage | Build / use model | License and decision |
|---|---|---|---|---|
| [eshard/obfuscator-llvm](https://github.com/eshard/obfuscator-llvm) | Commits on 2026-10-13/14 update compatibility for LLVM 23. | Flattening, bogus control flow, substitution, basic-block split, string encryption. | Out-of-tree CMake shared pass plugin. Upstream documents `-fpass-plugin` and named pipeline passes; this repository adds a CMake install rule and links it to the matching LLVM shared library for Android loading. | `LICENSE-OBFUSCATOR.TXT` explicitly grants the UIUC/NCSA license. Selected. It is a permissive BSD-like license compatible with redistribution alongside LLVM's Apache-2.0 WITH LLVM-exception license. No upstream release tags exist, so package versions follow the base LLVM release. |
| [EShard legacy](https://github.com/eshard/obfuscator-llvm/tree/25ad72bf72d8c9522c21f74101daa78e47b17c19) | 2023-06-21 LLVM 15/16 compatibility branch | Classic function passes, lacks string pass | Standalone plugin, combined with selected `main` files | Same NCSA text checked separately. Selected for the pre-19 function pass APIs. |
| [KomiMoe/Arkari](https://github.com/KomiMoe/Arkari/tree/a9a96585fc3f09d9991a638340cbb5100793a7c8) | Version branches 14–23 observed | In-tree compiler fork | Would require maintaining a separate extraction and registration layer for each API family | Reviewed the complete [llvm-22.x LICENSE](https://github.com/KomiMoe/Arkari/blob/a9a96585fc3f09d9991a638340cbb5100793a7c8/LICENSE). Apache 2.0 §§2–4 permit adaptation and redistribution subject to license, changes, attributions and applicable NOTICE terms. No clearance inferred for other refs or imported components. Existing standalone branches need fewer local changes. |
| [lich4/ollvm-pass](https://github.com/lich4/ollvm-pass) | Updated through 2026-04-28. | Combines original OLLVM and Hikari material; README describes multiple pass families and policy-based application. | Separate CMake builds for `obfuscator/` and `hikari/`; README says tested on macOS with LLVM 15–19, no Windows support. | No license file or GitHub license declaration was found in the inspected root. Cannot confirm redistribution terms; not selected. |
| [DreamSoule/ollvm17](https://github.com/DreamSoule/ollvm17) | Last repository push shown by GitHub was 2024-10-08. Older maintenance alone is not disqualifying if a branch builds for the required LLVM. | Flattening, bogus control flow, substitution, string obfuscation, splitting, indirect branch/call/global. | In-tree patch/replacement against LLVM 17.0.6 source; manual CMake build of patched LLVM. | No license file was present in the inspected repository root; not selected. |
| [obfuscator-llvm/obfuscator](https://github.com/obfuscator-llvm/obfuscator) | Original official branch; no longer follows modern LLVM releases. | Original flattening, bogus control flow, substitution and related passes. | Integrated into LLVM 4.0 source; requires building a separate compiler fork. | LLVM-family license text is available, but the project is incompatible with the current LLVM release cadence; baseline only, not selected. |

## Source and compatibility policy

The [main license](https://github.com/eshard/obfuscator-llvm/blob/ad26aa21b90cc5c5118d32114b674d1455f54168/LICENSE-OBFUSCATOR.TXT) and [fix-build-llvm-15-16 license](https://github.com/eshard/obfuscator-llvm/blob/25ad72bf72d8c9522c21f74101daa78e47b17c19/LICENSE-OBFUSCATOR.TXT) both have SHA-256 `0c9be6145c13ee8fee9a806f9e1dbfbed054b6c0084732694869255535006d1b`. HEIG-VD's UIUC/NCSA text permits modification and redistribution, requires copyright, conditions and disclaimer to accompany binaries and forbids endorsement without permission. Check each downloaded tree before building, stop on license changes and ship the complete text alongside the LLVM license. GPL, AGPL and unlicensed code are excluded.

| LLVM | Source at review | Compatibility evidence and changes |
|---|---|---|
| 23 and later confirmed majors | `main` at `ad26aa21b90cc5c5118d32114b674d1455f54168` | LLVM 23 branch instruction update. The rebuilt 23.1.7 plugin passed the four-pass arm64 bionic smoke. New majors wait for explicit support. |
| 19–22 | Same `main` | Source inspection shows the `llvm/Plugins/PassPlugin.h` include is conditional on 22+, the LTO callback signature on 20+, and the cast used by the 23 update is also available on earlier versions. The PHI demotion iterator and `FCmpInst` insertion APIs require 19+. |
| 9–18 | `fix-build-llvm-15-16` at `25ad72bf72d8c9522c21f74101daa78e47b17c19` plus `main` above | Use the earlier function passes and `Utils.cpp` for the old insertion APIs. Import the `string` directory, registration entry, arm64 header, split fix and CMake integration from main. Adjust optimization level names, vector capacity and callback placement for older APIs. LLVM 9–11 use the legacy LowerSwitch function pass with explicit analysis invalidation; 9/10 expose a function-only OptimizerLast, so the module pass uses PipelineStart. |

Plugin-only jobs regenerate LLVM public headers from verified sources, link the published `libLLVM.so` and run with that exact package. The plugin embeds Android bitcode from the verified NDK host compiler (r21e for 9–18, r28c for 19+). Older LLVM readers cannot reliably consume newer bitcode. No LLVM compiler fork is shipped. Both upstream heads are tracked for legacy packages. Full branch names and commits identify the inputs in the index, manifests and Release notes.

During review, local Linux clang 18, 19 and 20 loaded the plugins, compiled the same test with all four passes enabled, produced 21 branch instructions versus 2 in plain IR and ran the linked program successfully. Android acceptance additionally requires the archive, ELF and arm64 bionic checks in Actions. A passing local check alone does not qualify a release.

On 2026-12-15, a Linux LLVM 14.0.6 build also compiled the legacy branch combination, loaded it through a wrapper, checked removal of the test string literal and presence of global constructors, changed IR branch instructions from 2 to 21, and linked and ran the program with exit 0. This is additional API compatibility evidence, not an Android release claim.

The following public packages have complete Android acceptance results. Each run built the plugin against the published matching LLVM library, passed archive and API 28 ELF checks, and ran the four-pass wrapper smoke on native arm64 Termux/bionic. Each smoke removed the plaintext test string, checked a global constructor, increased IR branch instructions, linked through `clang-ollvm` and ran the resulting executable with exit 0. Branch counts vary across LLVM optimizer versions.

| Published OLLVM | IR branches (plain → plugin) | Acceptance run |
|---|---|---|
| 9.0.1 | 2 → 24 | [49596740776](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49596740776) |
| 10.0.1 | 2 → 24 | [49596228444](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49596228444) |
| 11.1.0 | 2 → 9 | [49598035263](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49598035263) |
| 12.0.1 | 2 → 21 | [49609190032](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49609190032) |
| 13.0.1 | 2 → 21 | [49589883721](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49589883721) |
| 14.0.6 | 2 → 21 | [49596236353](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49596236353) |
| 15.0.7 | 2 → 21 | [49606113398](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49606113398) |
| 16.0.6 | 2 → 21 | [49541611226](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49541611226) |
| 17.0.6 | 2 → 21 | [49536606339](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49536606339) |
| 18.1.8 | 2 → 21 | [49534437243](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49534437243) |
| 19.1.7 | 2 → 21 | [49538244501](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49538244501) |
| 20.1.8 | 2 → 21 | [49453761563](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49453761563) |
| 21.1.8 | 2 → 21 | [49445646871](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49445646871) |
| 22.1.8 | 2 → 21 | [49445641421](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49445641421) |
| 23.1.7 | 2 → 21 | [49445208206](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49445208206) |
| 23.1.8 | 2 → 21 | [49557819307](https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/actions/runs/49557819307) |

Every listed OLLVM version has passed the package, Android ELF, and four-pass arm64 bionic checks. The index now contains a matching OLLVM package for each LLVM package from 9.0.1 through 23.1.8, while retaining 23.1.7. LLVM 8.0.1 remains excluded for the documented modern-host build failure. Updates and retries run only when a user manually invokes the workflow; no schedule, push trigger or next-batch dispatch is configured.

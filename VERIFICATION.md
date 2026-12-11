# Workforce Planner v0.9 · verification and release assessment

**Original QA decision: ready for portfolio review; not for operational staffing use.** Scope was frozen at v0.3. No public repository, deployment, visibility change, or announcement was made. No employer or client data was used.

## Objective-by-objective check

| Original objective | v0.9 evidence |
| --- | --- |
| Local paired CSV data and strict validation | Real browser imports and template downloads; malformed, mismatched, missing, duplicate and oversized input tests. Headers, range checks and complete calendar matching remain in both engines. |
| Baseline plus feasible multi-edit plans | Independent cases cover multiple additions/moves, donor and roster floors, conflicting edits, and horizon selection. Invalid edits are never simulated; simulated below-floor plans are not eligible for dominance. |
| Workload, paid time and financial comparison | Both engines checked against an independent rational oracle. Workload is conserved; idle capacity is not banked. Same-rate moves conserve paid hours and cost if both endpoints are in the horizon. Added coverage pays its premium only on extra hours. |
| Sensitivity and adverse outcomes | 128 cases for each runtime and 640 sensitivity comparisons; one-factor and combined stress use the same validated inputs. These are deterministic what-ifs, not probabilities. |
| Usable browser and offline downloads | Chromium and Firefox actual interaction suites pass at desktop, 390 px and 320 px. Verified file inputs, local templates and JSON download, keyboard focus, draft gating, and chart/table navigation. |
| Clear portfolio narrative and independent explanation | English and Hungarian guides, architecture diagram, actual local screenshots, copy-ready LinkedIn/CV drafts, and beginner interview exercises. Synthetic data and AI assistance are disclosed. |

## Defects found and corrected

- **Calculation display:** a 0.005 cost could display as 0.00 in the CLI and 0.01 in the browser. The release uses a common two-decimal, half-away-from-zero display policy. Raw exports retain 0.005; workload projection and ranking were not changed.
- **Input/output safeguards:** local file validation now checks regular files, bounded reads, UTF-8/control and malformed data; CLI writes exclusively rather than replacing files. Plan labels are text/JSON rather than HTML or spreadsheet cells. CSV exports contain validated timestamps and numeric values only. Test strings that resemble markup were displayed literally, and spreadsheet expressions in numeric fields were rejected.
- **Review reliability:** changing a plan or assumption disables report download until the comparison is applied. A rejected calculation leaves visible prior results labeled as such. Keyboard focus remains usable after dynamic plan changes. Controls have clearer boundaries and the weekly chart scrolls rather than becoming illegible on narrow screens.
- **Privacy:** standalone script hashes and no-network CSP were checked. Real browser runs recorded no HTTP(S) calls during synthetic imports, calculations or downloads. Imports are in memory, not persisted by the application; downloaded files are managed by the recipient's browser and may contain their imported data.

See [the integrated logs](TEST_RESULTS.txt), [model audit](INDEPENDENT_MATH_AUDIT.md), [parity notes](PARITY_NOTES.md) and [security review](SECURITY_REVIEW.md). The axe WCAG A/AA scan found no automated violations in the tested Chromium state. One contrast rule required manual review; the sampled axis, comparison and header colors were checked separately. Neither that scan nor keyboard testing establishes WCAG conformance.

## Open issues and severity

| Severity | Issue | Release implication |
| --- | --- | --- |
| Gate | Owner has not approved this specific candidate for release. | **Blocks publication.** Nothing can go live before explicit approval. |
| Medium | WebKit could not start because the test environment lacked required system libraries. Native iOS/Safari devices and assistive-technology sessions were not tested. | Documented compatibility limit for a portfolio demo. Blocks any claim of full browser, mobile-device or accessibility support. |
| Medium | No actual workload, paid-time or roster data was used. Rules do not model skills, breaks, actual shift legality or out-of-hours arrivals. | Blocks operational use and claims about forecasting or real staffing accuracy, not the synthetic demonstration. |
| Low | Reports contain supplied inputs; JSON numbers at extreme synthetic magnitudes are not an exact accounting ledger. | Review before sharing. Not a payroll or billing export. |
| Low | Keyboard and automated accessibility checks were targeted; not an exhaustive audit. | Do not claim accessibility certification; screen-reader testing remains outstanding. |

**No unresolved high-severity software defect was found in the tested candidate.** Test coverage is bounded to the included corpus and browsers. The final package is for review only.

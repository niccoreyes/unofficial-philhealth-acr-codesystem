# Changelog

## [2.6.0] - 2026-12-09

Source: PhilHealth Port ACR database `acrLibraryVersion2.6.0-custom.db` (PhilHealth Case Rates Search snapshot 2026-12-04).
Published to `https://tx.fhirlab.net/fhir`, replacing 2.3.1.

**Breaking changes — see [docs/BREAKING-CHANGES-2.6.0.md](docs/BREAKING-CHANGES-2.6.0.md).**

### Added
- Billing conditions from `ACR_RATE_CONDITIONS` (54 codes): `rateCondition`, `filingDeadlineDays`, `maxBundles`, `unitsPerBundle`, `maxUnits`.
- Other eligible institution types from `OTHER_HCIS` (150 rates): `otherHcis`.
- Benefit packages from `ACR_BENEFIT_PACKAGES` (19): `PKG` category with `PKG-<id>` concepts; members carry `benefitPackage`, `mutuallyExclusiveWith`, `packageFacility`.
- Z Benefit tranche codes from `Z_BENEFIT_RULES`: `ZBEN` category, `Z017.1`–`Z017.9` with `zTranche`, `zTrancheCount`, `zTotalAmount`, `zFacilityScope`.
- 88 new concepts, including CRS-confirmed ambulance, antenatal diagnostics, ultrasound, OPER2A–C and TDAP codes, antenatal/postpartum (PC-2026-0006), leptospirosis (PC-2026-0008), kidney transplant (PC-2026-0019) and open heart (PC-2026-0020) codes.
- 21 new ValueSets: Z Benefit tranche codes, benefit-package index, one pick-list per package.
- `CodeSystem.valueSet`, `count`, `date`, `caseSensitive`.
- `generate-release.py`: one run builds the CodeSystem, all ValueSets (same version), a release manifest and a change report.
- `upload-terminology.ts`: reads the manifest; `--staging` rehearsal, `--delete-staging`, `--rollback <dir>`, `--server`, optional auth.
- `verify-release.py`: smoke test against a server.

### Changed
- Rates, displays and facility flags follow the 2.6.0 database (22 first-case-rate amounts changed; PMR04x now per session).
- RVS codes in several groups are nested under the group with the most recent rule (13 moved); other groups in `alsoInGroup`.
- ICD/RVS ValueSets use `concept is-a ICD|RVS` instead of `codeType in …` and no longer include the other branch's groups.
- ValueSet files are named `ValueSet-<id>.json`.

### Deprecated
- `99501`, `PMR04A`, `PMR04B`, `PMR04C`: kept with `inactive = true`, `status = retired`.

### Removed
- `generate-codesystem.py`, `generate-valueset-complete.py`, `generate-valueset-branches.py` (replaced by `generate-release.py`).

## [2.3.1] - 2026-05-05
- April 2026 maternity case rates; `ANCEH` added; property definitions completed.

## [2.3.0] - 2026-04-19
- Initial hierarchical CodeSystem and 3 ValueSets.

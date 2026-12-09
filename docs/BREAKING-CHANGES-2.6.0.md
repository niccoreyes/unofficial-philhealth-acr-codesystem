# Breaking-change review: 2.3.1 → 2.6.0

Release: CodeSystem `http://www.philhealth.gov.ph/fhir/CodeSystem/acr-library|2.6.0-hierarchical`
Previous: `2.3.1-hierarchical` (published on tx.fhirlab.net 2026-10-03)
Source: PhilHealth Port ACR database `acrLibraryVersion2.6.0-custom.db` (sha256 `e91d610d…7b0c65`, data as of 2026-12-04, PhilHealth Case Rates Search)
Machine-readable diff: [`output/change-report.json`](../output/change-report.json)

## Summary

| Area | Change | Breaking? |
|------|--------|-----------|
| Server version | 2.3.1 is **replaced** in place on tx.fhirlab.net (same resource ids) | **Yes** |
| ICD / RVS ValueSets | Filter changed from `codeType in CATEGORY,GROUP,…` to `concept is-a ICD` / `is-a RVS` | **Yes** |
| Hierarchy | 2 new top-level categories (`ZBEN`, `PKG`); 13 RVS codes moved to a newer group | **Yes** |
| Retired codes | 4 codes now `inactive=true`, `status=retired` | **Yes** (behaviour) |
| Rates | 22 first-case-rate amounts changed, PMR04x now quoted per session | **Yes** (semantics) |
| Displays | 402 display changes (337 spacing/punctuation only, 65 wording) | Possibly |
| `codeType` values | New values `ZBENEFIT`, `PACKAGE` | Possibly |
| Complete ValueSet | Now also contains category, package and Z-tranche concepts | Possibly |
| `caseSensitive` | Now declared `true` (was not stated) | Possibly |
| Properties | 21 new properties; **none removed, renamed or retyped** | No |
| Concepts | 88 added, 0 removed (14,034 → 14,115 below root) | No |
| Repo file names | ValueSet files renamed `ValueSet-<id>.json`; generators merged into `generate-release.py` | Repo only |

## Breaking changes in detail

### 1. Version 2.3.1 is no longer on the server
The CodeSystem `UnofficialACR` and the three existing ValueSets were overwritten in place.
Requests that pin `version=2.3.1-hierarchical` (in `$validate-code`, `$lookup`, `$expand`, or a
`compose.include.version`) will fail. Remove the pin or move it to `2.6.0-hierarchical`.
The 2.3.1 resources are kept in git history (tag `v2.3.1`) and can be re-uploaded beside 2.6.0 under another id if needed.

### 2. ICD and RVS ValueSet membership changed
In 2.3.1 both branch ValueSets used `codeType in CATEGORY,GROUP,ICD` (or `…,RVS`). Since every group is a
`GROUP`, the ICD ValueSet also contained all 4,472 RVS groups and the `RVS` category (and vice versa).
2.6.0 uses hierarchy filters (totals measured with `$expand` on tx.fhirlab.net):

| ValueSet | 2.3.1 expansion | 2.6.0 expansion |
|----------|-----------------|-----------------|
| `acr-icd-hierarchical` | 9,521 = both categories, all 4,814 groups, 4,705 ICD codes | 5,048 = `ICD` category, 342 ICD groups, 4,705 ICD codes |
| `acr-rvs-hierarchical` | 9,329 = both categories, all 4,814 groups, 4,513 RVS codes | 9,036 = `RVS` category, 4,484 RVS groups, 4,551 RVS codes (incl. 4 retired) |
| `acr-hierarchical` | 14,035 | 14,116 |

Effect: an RVS group code (e.g. `CR4661`) no longer validates against the ICD ValueSet, and the reverse.

### 3. Hierarchy changes
* New categories under `ACR`: `ZBEN` (Z Benefit tranche codes) and `PKG` (benefit packages). Code that
  assumes the root has exactly two children (`ICD`, `RVS`) must be updated.
* RVS codes listed in more than one group are now nested under the group with the **most recent rate rule**
  (2.3.1 kept the first group in source order). Other memberships are listed in the new `alsoInGroup` property.
  `$subsumes` and `is-a` results change for these 13 codes:

  | Code(s) | 2.3.1 parent | 2.6.0 parent |
  |---------|--------------|--------------|
  | C19T1, C19T3 | CR4690, CR4692 | CR4698, CR4699 |
  | C19IP1–C19IP4 | CR4693–CR4696 | CR4712–CR4715 |
  | Z030A, Z031A, Z031B, Z032A, Z033A1, Z033A2, Z033B | PC20250004 | PC20260020 |

  Because the rate comes from the home group, this also fixes 2.3.1 showing expired 2020 COVID-19 test rates
  (e.g. C19T1 ₱8,150 → current ₱2,800).

### 4. Retired codes
`99501` (SARS package), `PMR04A`, `PMR04B`, `PMR04C` are no longer active in the ACR database
(the app's release manifest lists them as confirmed retirements). They stay in the CodeSystem under their old
group with `inactive = true` and `status = retired`, so stored data still resolves. `$validate-code` returns
`result = true` with a "retired and inactive" warning. Ontoserver includes inactive codes in expansions unless
`activeOnly=true` is passed.

### 5. Rate meaning changed
22 codes have a different `primaryAmount`. Notable:
* **Maternity** (`59409`, `59411`, `59612`): ₱18,915–23,634 → ₱29,000.
* **Rehabilitation** (`PMR04A1–3`, `PMR04B1–3`, `PMR04C1–3`): ₱16,800 / 27,600 / 30,000 → ₱1,400 / 2,300 / 2,500.
  The new amount is **per session**; the new `unitsPerBundle = 12`, `maxBundles` and `rateCondition` properties
  describe the 12-session set. Systems that read the amount as a per-set price will under-pay by 12×.
* **Preventive oral health** (`OPH01A/B`, `OPH02A/B`): ₱200/400 → ₱500/700 (visit package incl. per-tooth add-on).
* **COVID-19** test and inpatient codes: now the current rate (see §3).

Full list: `primaryAmountChanged` in `output/change-report.json`.

### 6. Display changes
337 of 402 changes are spacing or `;` separators from the source database. 65 are wording changes, for example
`NSD01`, `C19IP1–4`, `PMR02`, `PMR04A1–3`. Clients that send `display` to `$validate-code` may now get a
display-mismatch warning. A few new source displays contain a `;` inside a word (e.g. `ANTERIOR;HYALOID` in
`66821`); this is how the source database stores line breaks and is kept as-is.

### 7. New `codeType` values and broader complete ValueSet
`codeType` now also takes `ZBENEFIT` and `PACKAGE`. The complete ValueSet (`acr-hierarchical`, the
CodeSystem's own `valueSet`) contains every concept, including `PKG-*` package concepts and categories. Bind
`acr-icd-hierarchical`, `acr-rvs-hierarchical`, `acr-zbenefit-tranche` or a package ValueSet when only
billable codes are wanted.

## Non-breaking additions

New properties (all optional): `inactive`, `status` (standard FHIR concept properties), `otherHcis`,
`alsoInGroup`, `rateCondition`, `filingDeadlineDays`, `maxBundles`, `unitsPerBundle`, `maxUnits`,
`benefitPackage`, `mutuallyExclusiveWith`, `packageFacility`, `packageType`, `selectionType`, `effEndDate`,
`sourceCircular`, `sourcePages`, `zTranche`, `zTrancheCount`, `zTotalAmount`, `zFacilityScope`.

New concepts (88): 19 groups/codes from the CRS sync (ambulance `AMBU01–05`, antenatal diagnostics
`AND01–03`, ultrasound `ANS01–02`, `OPER2A–C`, tetanus `TDAP1–2`), antenatal/postpartum and leptospirosis
codes (`PC20260006`, `PC20260008`), kidney transplant `Z025*/Z026*` (`PC20260019`), open heart `Z030B1/B2`,
9 tranche-paid Z Benefit codes `Z017.1–Z017.9` (`PC20260014`), 2 categories and 19 package concepts.

New ValueSets (22): `acr-zbenefit-tranche`, `acr-benefit-packages`, and one `acr-pkg-<package>` pick-list per
benefit package.

New CodeSystem elements: `valueSet` (→ complete ValueSet), `count`, `date`, `caseSensitive`.

## Known source gaps (not changes)
* `PRC19` (group `CR4700`) has active rate rules in `ACR_PERRVS_RULES` but no active row in `ACR_GROUP_RVS`,
  so it is not published (it was not in 2.3.1 either). The PhilHealth Port app treats these as unmapped rules too.

## Migration checklist for consumers
1. Replace version pins `2.3.1-hierarchical` with `2.6.0-hierarchical` (or drop the pin).
2. If you used the ICD/RVS ValueSets to validate group codes of the other branch, switch to the complete ValueSet.
3. Treat `inactive = true` codes as not billable for new claims.
4. Read `rateCondition` / `unitsPerBundle` before multiplying rates (PMR04x is per session).
5. Expect `alsoInGroup` for codes in more than one ACR group instead of assuming one group per code.

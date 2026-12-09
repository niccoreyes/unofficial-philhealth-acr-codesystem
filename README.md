# PhilHealth ACR FHIR CodeSystem

**Community FHIR R4 Implementation of the PhilHealth All Case Rate (ACR) Library — release 2.6.0**

[![Status](https://img.shields.io/badge/status-active-green)]()
[![FHIR Version](https://img.shields.io/badge/FHIR-R4-orange)]()
[![Server](https://img.shields.io/badge/server-ontoserver-blue)]()
[![Community](https://img.shields.io/badge/Community%20Implementation-blue)]()

## 📋 Overview

This repository contains a **hierarchical FHIR CodeSystem** and its **paired ValueSets** for the Philippine
Health Insurance Corporation (PhilHealth) All Case Rate (ACR) Library. Release 2.6.0 follows the ACR database
shipped by the PhilHealth Port app (`acrLibraryVersion2.6.0-custom.db`, PhilHealth Case Rates Search data as of
2026-12-04).

The library contains:
- **ICD-10 diagnosis codes** and **RVS procedure codes** with case rates
- **Financial rules**: first/second case rate, PCF rate, health facility and professional fee shares
- **Facility eligibility** flags (H1, H2, H3, ASC, PCF, …) and other eligible institution types (ABTC, CIU, DSP, …)
- **Billing conditions** from circulars (per-visit/per-session units, sets per year, filing deadlines, notes)
- **Benefit packages** (antenatal/postpartum, leptospirosis, kidney transplant, open heart) with mutually exclusive codes
- **Z Benefit tranche schedules** for codes paid in instalments (Z017.x)

> **Upgrading from 2.3.1?** Read [docs/BREAKING-CHANGES-2.6.0.md](docs/BREAKING-CHANGES-2.6.0.md).

---

## ⚠️ Disclaimer

**This is a community implementation, not an official PhilHealth product.**

This repository was created by **Thomas Reyes** as an open-source community project to provide FHIR R4 interoperability for the PhilHealth ACR Library.

- **Data Source:** Philippine Health Insurance Corporation (PhilHealth)
- **Implementation:** Community-driven by Thomas Reyes
- **Status:** Unofficial - not endorsed or maintained by PhilHealth
- **Purpose:** To enable healthcare interoperability through FHIR standards

If you need official PhilHealth FHIR resources, please contact PhilHealth directly.

### FHIR Implementation

| Resource | URL | Expansion |
|----------|-----|-----------|
| **CodeSystem** | `http://www.philhealth.gov.ph/fhir/CodeSystem/acr-library` (`2.6.0-hierarchical`) | 14,116 concepts |
| **Complete ValueSet** (CodeSystem.valueSet) | `http://www.philhealth.gov.ph/fhir/ValueSet/acr-hierarchical` | 14,116 |
| **ICD ValueSet** | `http://www.philhealth.gov.ph/fhir/ValueSet/acr-icd-hierarchical` | 5,048 |
| **RVS ValueSet** | `http://www.philhealth.gov.ph/fhir/ValueSet/acr-rvs-hierarchical` | 9,036 |
| **Z Benefit tranche ValueSet** | `http://www.philhealth.gov.ph/fhir/ValueSet/acr-zbenefit-tranche` | 10 |
| **Benefit package index** | `http://www.philhealth.gov.ph/fhir/ValueSet/acr-benefit-packages` | 19 |
| **Per-package pick-lists** | `http://www.philhealth.gov.ph/fhir/ValueSet/acr-pkg-<package id, lower case>` | 1–8 each |

**Live Server:** `https://tx.fhirlab.net/fhir`

---

## 🗂️ Repository Structure

```
UnofficialACRCodeSystem/
├── generate-release.py          # Builds CodeSystem + all ValueSets + manifest + change report in one run
├── upload-terminology.ts        # Uploads the release listed in output/release-manifest.json (bun)
├── acr-library-v2.6.0-source.db # ⚠️ Source database (gitignored)
├── output/
│   ├── CodeSystem-acr-hierarchical.json
│   ├── ValueSet-<id>.json        # 24 ValueSets, all pinned to the same CodeSystem version
│   ├── release-manifest.json     # version, file list, counts
│   └── change-report.json        # diff against the previously published release
├── docs/BREAKING-CHANGES-2.6.0.md
├── CHANGELOG.md
└── ONTOLOGY.md
```

---

## 🏗️ Ontology Structure

`hierarchyMeaning: is-a`

```
ACR (ROOT)
├── ICD  (CATEGORY) → ACR group (GROUP) → ICD-10 code (ICD)
├── RVS  (CATEGORY) → ACR group (GROUP) → RVS code (RVS)
├── ZBEN (CATEGORY) → Z Benefit package (GROUP) → tranche-paid code (ZBENEFIT)
└── PKG  (CATEGORY) → benefit package (PACKAGE), e.g. PKG-PC20260008
```

- An RVS code listed in more than one ACR group is nested under the group with the most recent rate rule;
  the other groups are listed in `alsoInGroup`.
- Codes that were published before but are no longer active stay in place with `inactive = true` and
  `status = retired` (currently `99501`, `PMR04A`, `PMR04B`, `PMR04C`).
- Package members point to their package with `benefitPackage = PKG-<id>`; codes that cannot be claimed
  together carry `mutuallyExclusiveWith`.

### Concept Types

| codeType | Count | Description |
|----------|-------|-------------|
| `ROOT` | 1 | ACR |
| `CATEGORY` | 4 | ICD, RVS, ZBEN, PKG |
| `GROUP` | 4,827 | ACR groups (CRxxxx, CRSxxxx, PCxxxx, Zxxx) and the Z017 tranche package |
| `ICD` | 4,705 | ICD-10 diagnosis codes |
| `RVS` | 4,551 | RVS procedure codes (4 retired) |
| `ZBENEFIT` | 9 | Z Benefit tranche codes |
| `PACKAGE` | 19 | Benefit packages |

### Properties (61)

| Kind | Properties |
|------|------------|
| Structure | `codeType`, `groupType`, `effDate`, `effEndDate`, `alsoInGroup`, `inactive`, `status` |
| ICD-10 | `phicCovered`, `chapterCode`, `chapterName`, `blockCode`, `parentCode` |
| Rates | `rvu`, `primaryAmount`, `primaryHospShare`, `primaryProfShare`, `secondaryAmount`, `secondaryHospShare`, `secondaryProfShare`, `pcfAmount`, `pcfHospShare`, `pcfProfShare`, `ruleEffDate`, `ruleEndDate` |
| Eligibility | `checkFacility*` (18 flags), `checkPcfSecondaryCr`, `checkAscSecondaryCr`, `otherHcis` |
| Billing conditions | `rateCondition`, `filingDeadlineDays`, `maxBundles`, `unitsPerBundle`, `maxUnits` |
| Packages | `benefitPackage`, `mutuallyExclusiveWith`, `packageFacility`, `packageType`, `selectionType`, `sourceCircular`, `sourcePages` |
| Z Benefit | `zTranche`, `zTrancheCount`, `zTotalAmount`, `zFacilityScope` |

---

## 🚀 Build and Publish

Requires Python 3.9+ (standard library only) and [bun](https://bun.sh) for the upload.

```bash
# 1. Build the paired release (CodeSystem + ValueSets + manifest + change report)
python3 generate-release.py \
  --db acr-library-v2.6.0-source.db \
  --version 2.6.0 --data-as-of 2026-12-04 \
  --previous <previously published CodeSystem JSON>

# 2. Rehearse on the server under *-staging ids and URLs, check, then remove
bun run upload-terminology.ts --upload --staging
bun run upload-terminology.ts --delete-staging

# 3. Publish (PUT, replaces the resources with the same ids)
bun run upload-terminology.ts --upload
```

Optional auth: `FHIR_USER` + `FHIR_PASSWORD` (Basic) or `FHIR_TOKEN` (Bearer). `--server <base>` targets another server.

### Verify

```bash
curl "https://tx.fhirlab.net/fhir/CodeSystem/\$lookup?system=http://www.philhealth.gov.ph/fhir/CodeSystem/acr-library&code=LEPT1"
curl "https://tx.fhirlab.net/fhir/ValueSet/\$expand?url=http://www.philhealth.gov.ph/fhir/ValueSet/acr-pkg-pc20260008"
```

---

## ⚠️ Important Notes

- The source `.db` files are **not included in git** (see `.gitignore`). Obtain the database from the
  PhilHealth Port release and place it in the project root. **Never commit** `.db` files.
- Display text is kept exactly as stored in the source database, including `;` separators where the source
  joined line breaks.

---

## 📞 Attribution

- **Data Source:** Philippine Health Insurance Corporation (PhilHealth)
- **ACR Library release:** 2.6.0 (PhilHealth Case Rates Search snapshot 2026-12-04)
- **Original Publisher:** Philippine Health Insurance Corporation
- **Community Implementation:** Thomas Reyes
- **FHIR Format:** R4
- **Purpose:** Interoperability and terminology services

**Note:** This is a community-driven implementation. The original ACR Library data is owned by PhilHealth. The FHIR structure and implementation are provided by the community for interoperability purposes.

---

## 📝 License

The FHIR resources in `output/` are provided for **interoperability purposes**.

- **Original Data:** © Philippine Health Insurance Corporation (ACR Library)
- **Community Implementation:** © Thomas Reyes - Community Implementation
- **FHIR Structure:** HL7 FHIR Standard (CC0)
- **Purpose:** For healthcare information exchange

**Important:** This is a community implementation and is **not officially endorsed by PhilHealth**. Use at your own discretion. For official PhilHealth FHIR resources, please contact PhilHealth directly.

---

## 🔄 Version History

See [CHANGELOG.md](CHANGELOG.md).

| Version | Date | Changes |
|---------|------|---------|
| 2.6.0-hierarchical | 2026-12-09 | 2.6.0 data; billing conditions, benefit packages, Z Benefit tranches, other HCIs; 24 paired ValueSets |
| 2.3.1-hierarchical | 2026-05-05 | April 2026 maternity rates, ANCEH |
| 2.3.0-hierarchical | 2026-04-19 | Initial hierarchical implementation |

---

**Questions or issues?** [Open an issue on GitHub](https://github.com/niccoreyes/unofficial-philhealth-acr-codesystem/issues) - Community maintained by Thomas Reyes.

For official PhilHealth inquiries, please contact [PhilHealth](https://www.philhealth.gov.ph) directly.

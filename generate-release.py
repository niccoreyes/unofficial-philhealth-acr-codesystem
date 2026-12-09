#!/usr/bin/env python3
"""
Paired release generator for the PhilHealth ACR FHIR terminology.

One run builds, from a single source database and a single version number:
  * the hierarchical CodeSystem (CodeSystem.valueSet points at the complete ValueSet)
  * every ValueSet that depends on it (complete, ICD, RVS, Z Benefit tranche codes,
    benefit-package index, and one pick-list per benefit package), all pinned to the
    same CodeSystem version
  * a release manifest (consumed by upload-terminology.ts)
  * a change report against the previously published CodeSystem

Hierarchy (hierarchyMeaning = is-a):

  ACR (ROOT)
  ├── ICD   (CATEGORY) -> ACR group (GROUP) -> ICD-10 code (ICD)
  ├── RVS   (CATEGORY) -> ACR group (GROUP) -> RVS code (RVS)
  ├── ZBEN  (CATEGORY) -> Z Benefit package (GROUP) -> tranche-paid Z code (ZBENEFIT)
  └── PKG   (CATEGORY) -> benefit package (PACKAGE)

Codes that were published in the previous release but are no longer active in the
source database are carried forward under their previous group with
inactive = true / status = retired, so existing data keeps resolving.

Usage:
  python3 generate-release.py \
      --db acr-library-v2.6.0-source.db --version 2.6.0 \
      --previous backup/live-2.3.1-20261209/CodeSystem-UnofficialACR.json
"""

import argparse
import json
import os
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

CS_URL = "http://www.philhealth.gov.ph/fhir/CodeSystem/acr-library"
CS_ID = "UnofficialACR"
VS_BASE = "http://www.philhealth.gov.ph/fhir/ValueSet"
COMPLETE_VS_URL = f"{VS_BASE}/acr-hierarchical"
PUBLISHER = "Philippine Health Insurance Corporation"
CONTACT = [{"telecom": [{"system": "url", "value": "https://www.philhealth.gov.ph"}]}]
DISCLAIMER = (
    "Community implementation by Thomas Reyes; not an official PhilHealth product. "
    "Source: PhilHealth ACR Library as packaged by the PhilHealth Port app."
)

AMOUNT_FIELDS = [
    ("PRIMARY_AMOUNT", "primaryAmount"),
    ("PRIMARY_HOSP_SHARE", "primaryHospShare"),
    ("PRIMARY_PROF_SHARE", "primaryProfShare"),
    ("SECONDARY_AMOUNT", "secondaryAmount"),
    ("SECONDARY_HOSP_SHARE", "secondaryHospShare"),
    ("SECONDARY_PROF_SHARE", "secondaryProfShare"),
    ("PCF_AMOUNT", "pcfAmount"),
    ("PCF_HOSP_SHARE", "pcfHospShare"),
    ("PCF_PROF_SHARE", "pcfProfShare"),
]

FACILITY_FIELDS = [
    ("CHECK_FACILITY_H1", "checkFacilityH1"),
    ("CHECK_FACILITY_H2", "checkFacilityH2"),
    ("CHECK_FACILITY_H3", "checkFacilityH3"),
    ("CHECK_FACILITY_ASC", "checkFacilityAsc"),
    ("CHECK_FACILITY_PCF", "checkFacilityPcf"),
    ("CHECK_FACILITY_MAT", "checkFacilityMat"),
    ("CHECK_FACILITY_FSDC", "checkFacilityFsdc"),
    ("CHECK_FACILITY_ABTC", "checkFacilityAbtc"),
    ("CHECK_FACILITY_OPMC", "checkFacilityOpmc"),
    ("CHECK_FACILITY_PCB", "checkFacilityPcb"),
    ("CHECK_FACILITY_RHU", "checkFacilityRhu"),
    ("CHECK_FACILITY_TBDOTSC", "checkFacilityTbdotsc"),
    ("CHECK_FACILITY_TSEKAP", "checkFacilityTsekap"),
    ("CHECK_FACILITY_DATRC", "checkFacilityDatrc"),
    ("CHECK_FACILITY_HIVTH", "checkFacilityHivth"),
    ("CHECK_FACILITY_FPC", "checkFacilityFpc"),
    ("CHECK_FACILITY_CIU", "checkFacilityCiu"),
    ("CHECK_FACILITY_DSP", "checkFacilityDsp"),
    ("CHECK_PCF_SECONDARY_CR", "checkPcfSecondaryCr"),
    ("CHECK_ASC_SECONDARY_CR", "checkAscSecondaryCr"),
]

# Structured copies of single-valued rate conditions (all conditions are also
# published verbatim in the repeating rateCondition string property).
CONDITION_NUMERIC = {
    "FILING_DEADLINE_DAYS": ("filingDeadlineDays", "valueInteger"),
    "MAX_BUNDLES": ("maxBundles", "valueInteger"),
    "UNITS_PER_BUNDLE": ("unitsPerBundle", "valueInteger"),
    "MAX_UNITS": ("maxUnits", "valueInteger"),
}

PROPERTY_DEFS: List[Dict[str, str]] = [
    # Standard FHIR concept properties
    {"code": "inactive", "uri": "http://hl7.org/fhir/concept-properties#inactive", "type": "boolean",
     "description": "True when the code is no longer active in the current ACR release (kept for backward compatibility)"},
    {"code": "status", "uri": "http://hl7.org/fhir/concept-properties#status", "type": "code",
     "description": "Concept status: active or retired"},
    # Structure
    {"code": "codeType", "type": "code", "description": "Concept type: ROOT, CATEGORY, GROUP, ICD, RVS, ZBENEFIT, PACKAGE"},
    {"code": "groupType", "type": "code", "description": "ACR group type: CR (Case Rate) or PC (PhilHealth Circular package)"},
    {"code": "effDate", "type": "string", "description": "Group or package effective date (MM/DD/YYYY)"},
    {"code": "effEndDate", "type": "string", "description": "Package end date (MM/DD/YYYY), when the source gives one"},
    {"code": "alsoInGroup", "type": "code", "description": "Additional ACR group(s) that list this code; the concept is nested under its most recent group only"},
    # ICD-10 hierarchy
    {"code": "phicCovered", "type": "boolean", "description": "PHIC coverage status"},
    {"code": "chapterCode", "type": "string", "description": "ICD-10 chapter code"},
    {"code": "chapterName", "type": "string", "description": "ICD-10 chapter name"},
    {"code": "blockCode", "type": "string", "description": "ICD-10 block code range"},
    {"code": "parentCode", "type": "string", "description": "Parent code in ICD-10 hierarchy"},
    # Rates
    {"code": "rvu", "type": "decimal", "description": "Relative Value Units"},
    {"code": "primaryAmount", "type": "decimal", "description": "First case rate amount (PHP)"},
    {"code": "primaryHospShare", "type": "decimal", "description": "Health facility share of the first case rate (PHP)"},
    {"code": "primaryProfShare", "type": "decimal", "description": "Professional fee share of the first case rate (PHP)"},
    {"code": "secondaryAmount", "type": "decimal", "description": "Second case rate amount (PHP)"},
    {"code": "secondaryHospShare", "type": "decimal", "description": "Health facility share of the second case rate (PHP)"},
    {"code": "secondaryProfShare", "type": "decimal", "description": "Professional fee share of the second case rate (PHP)"},
    {"code": "pcfAmount", "type": "decimal", "description": "Primary care facility (PCF) rate amount (PHP)"},
    {"code": "pcfHospShare", "type": "decimal", "description": "Health facility share of the PCF rate (PHP)"},
    {"code": "pcfProfShare", "type": "decimal", "description": "Professional fee share of the PCF rate (PHP)"},
] + [
    {"code": prop, "type": "boolean", "description": f"{col.replace('CHECK_FACILITY_', '').replace('CHECK_', '')} eligibility flag"}
    for col, prop in FACILITY_FIELDS
] + [
    {"code": "otherHcis", "type": "code", "description": "Other health care institution types eligible for the rate (repeats), e.g. ABTC, CIU, DSP"},
    {"code": "ruleEffDate", "type": "string", "description": "Rate rule effective date (MM/DD/YYYY)"},
    {"code": "ruleEndDate", "type": "string", "description": "Rate rule end date (MM/DD/YYYY)"},
    # Billing conditions
    {"code": "rateCondition", "type": "string", "description": "Billing condition attached to the rate (repeats). Format: '[COMPONENT] TYPE: text (circular p.pages)'"},
    {"code": "filingDeadlineDays", "type": "integer", "description": "Claim filing deadline in days (see rateCondition for the reference event)"},
    {"code": "maxBundles", "type": "integer", "description": "Maximum number of bundles (sets) per scope period (see rateCondition)"},
    {"code": "unitsPerBundle", "type": "integer", "description": "Number of units (e.g. sessions) in one bundle"},
    {"code": "maxUnits", "type": "integer", "description": "Maximum billable units per scope period (see rateCondition)"},
    # Benefit packages
    {"code": "benefitPackage", "type": "code", "description": "Benefit package this code belongs to (repeats); value is a PACKAGE concept code in this CodeSystem"},
    {"code": "mutuallyExclusiveWith", "type": "code", "description": "Code that cannot be claimed together with this code within the same benefit package (repeats)"},
    {"code": "packageFacility", "type": "code", "description": "Facility type eligible for the code under its benefit-package rate rule (repeats), e.g. H1, MCP, CONTRACTED_Z_BENEFIT"},
    {"code": "packageType", "type": "code", "description": "Benefit package type: ACR, Z_BENEFIT or OTHER"},
    {"code": "selectionType", "type": "code", "description": "How package codes combine: MUTUALLY_EXCLUSIVE or BUNDLED"},
    {"code": "sourceCircular", "type": "string", "description": "PhilHealth circular or advisory the information comes from"},
    {"code": "sourcePages", "type": "string", "description": "Page(s) of the source circular"},
    # Z Benefit tranches
    {"code": "zTranche", "type": "string", "description": "Z Benefit payment tranche (repeats). Format: 'Tranche n: PHP amount - description'"},
    {"code": "zTrancheCount", "type": "integer", "description": "Number of payment tranches for the Z Benefit code"},
    {"code": "zTotalAmount", "type": "decimal", "description": "Maximum total of all tranches for the Z Benefit code (PHP)"},
    {"code": "zFacilityScope", "type": "string", "description": "Facilities that may claim the Z Benefit code"},
]


# ---------------------------------------------------------------- helpers

def iso(d: Optional[str]) -> str:
    """MM/DD/YYYY -> YYYY-MM-DD (sortable). Empty string if missing."""
    if not d or len(d) < 10:
        return ""
    return f"{d[6:10]}-{d[0:2]}-{d[3:5]}"


def as_float(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def as_bool(v: Any) -> Optional[bool]:
    if v is None:
        return None
    if isinstance(v, str):
        return v.strip().upper() == "T"
    return bool(v)


def peso(v: float) -> str:
    return f"PHP {v:,.2f}"


def prop(code: str, **value) -> Dict:
    p = {"code": code}
    p.update(value)
    return p


def pkg_code(package_id: str) -> str:
    return f"PKG-{package_id}"


def vs_id_for_package(package_id: str) -> str:
    return "phic-acr-pkg-" + package_id.lower()


# ---------------------------------------------------------------- loading

def latest_rules(cur, table: str, code_col: str) -> Dict[Tuple[str, str], Dict]:
    """Latest active rule per (group, code) by effective date."""
    cur.execute(f"SELECT * FROM {table} WHERE ACTIVE='T'")
    cols = [d[0] for d in cur.description]
    best: Dict[Tuple[str, str], Dict] = {}
    for row in cur.fetchall():
        r = dict(zip(cols, row))
        key = (r["ACR_GROUPID"], r[code_col])
        if key not in best or iso(r["EFF_DATE"]) > iso(best[key]["EFF_DATE"]):
            best[key] = r
    return best


def load(db_path: str) -> Dict[str, Any]:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    data: Dict[str, Any] = {}
    cur.execute("SELECT ACR_GROUPID, DESCRIPTION, EFF_DATE FROM ACR_GROUPS")
    data["groups"] = {r[0]: {"display": r[1], "effDate": r[2]} for r in cur.fetchall()}

    cur.execute("""SELECT ICD_CODE, DESCRIPTION, CHAPTER_CODE, CHAPTER_NAME, BLOCK_CODE,
                          PARENT_CODE, IS_PHIC_COVERED FROM WHO_ICD_CODES""")
    data["who"] = {r[0]: {"display": r[1], "chapterCode": r[2], "chapterName": r[3],
                          "blockCode": r[4], "parentCode": r[5], "phicCovered": bool(r[6])}
                   for r in cur.fetchall()}

    # Keep source order (rowid) so output is stable between runs.
    cur.execute("SELECT ACR_GROUPID, ICDCODE, DESCRIPTION FROM ACR_GROUP_ICDS WHERE ACTIVE='T' ORDER BY rowid")
    data["group_icds"] = [(r[0], r[1], r[2]) for r in cur.fetchall()]
    cur.execute("SELECT ACR_GROUPID, RVSCODE, DESCRIPTION, RVU FROM ACR_GROUP_RVS WHERE ACTIVE='T' ORDER BY rowid")
    data["group_rvs"] = [(r[0], r[1], r[2], as_float(r[3]) or 0.0) for r in cur.fetchall()]

    data["icd_rules"] = latest_rules(cur, "ACR_PERICD_RULES", "ICDCODE")
    data["rvs_rules"] = latest_rules(cur, "ACR_PERRVS_RULES", "RVSCODE")

    # ---- new 2.6.0 schema (optional so older databases still build)
    data["conditions"] = defaultdict(list)
    if "ACR_RATE_CONDITIONS" in tables:
        cur.execute("""SELECT CODE_TYPE, CODE, RATE_COMPONENT, CONDITION_TYPE, UNIT, QUANTITY, SCOPE,
                              DISPLAY_LABEL, DISPLAY_TEXT, EFF_DATE, EFF_END_DATE, SOURCE_CIRCULAR,
                              SOURCE_PAGES
                       FROM ACR_RATE_CONDITIONS WHERE ACTIVE='T' ORDER BY CONDITION_ID""")
        for r in cur.fetchall():
            data["conditions"][(r[0], r[1])].append({
                "component": r[2], "type": r[3], "unit": r[4], "quantity": r[5], "scope": r[6],
                "label": r[7], "text": r[8], "effDate": r[9], "endDate": r[10],
                "circular": r[11], "pages": r[12]})

    data["packages"] = {}
    data["package_codes"] = defaultdict(list)   # (code_type, code) -> [package_id]
    data["package_members"] = defaultdict(list)  # package_id -> [(code_type, code)]
    data["package_facilities"] = defaultdict(set)  # (code_type, code) -> {facility}
    data["exclusive"] = defaultdict(set)         # (code_type, code) -> {other code}
    if "ACR_BENEFIT_PACKAGES" in tables:
        cur.execute("""SELECT PACKAGE_ID, DESCRIPTION, PACKAGE_TYPE, SELECTION_TYPE, EFF_DATE,
                              EFF_END_DATE, SOURCE_CIRCULAR, SOURCE_PAGES
                       FROM ACR_BENEFIT_PACKAGES WHERE ACTIVE='T' ORDER BY rowid""")
        for r in cur.fetchall():
            data["packages"][r[0]] = {"display": r[1], "packageType": r[2], "selectionType": r[3],
                                      "effDate": r[4], "endDate": r[5], "circular": r[6], "pages": r[7]}
        cur.execute("""SELECT PACKAGE_ID, CODE_TYPE, CODE FROM ACR_BENEFIT_PACKAGE_CODES
                       WHERE ACTIVE='T' ORDER BY rowid""")
        for pid, ctype, code in cur.fetchall():
            if pid in data["packages"]:
                data["package_codes"][(ctype, code)].append(pid)
                data["package_members"][pid].append((ctype, code))
        cur.execute("""SELECT r.CODE_TYPE, r.CODE, f.FACILITY_CODE
                       FROM ACR_BENEFIT_RATE_RULES r
                       JOIN ACR_BENEFIT_RATE_FACILITIES f ON f.RATE_RULE_ID = r.RATE_RULE_ID
                       WHERE r.ACTIVE='T' AND f.ELIGIBLE='T'""")
        for ctype, code, fac in cur.fetchall():
            data["package_facilities"][(ctype, code)].add(fac)
        cur.execute("""SELECT LEFT_CODE_TYPE, LEFT_CODE, RIGHT_CODE_TYPE, RIGHT_CODE
                       FROM ACR_CODE_RELATIONSHIPS WHERE RELATIONSHIP_TYPE='MUTUALLY_EXCLUSIVE'""")
        for lt, lc, rt, rc in cur.fetchall():
            data["exclusive"][(lt, lc)].add(rc)
            data["exclusive"][(rt, rc)].add(lc)

    data["z_rules"] = defaultdict(list)  # (package, code) -> rules
    if "Z_BENEFIT_RULES" in tables:
        cur.execute("""SELECT BENEFIT_PACKAGE, BENEFIT_CODE, RULE_TYPE, TRANCHE_NUMBER, FIRST_TRANCHE,
                              LAST_TRANCHE, DESCRIPTION, TRANCHE_AMOUNT, UNIT_AMOUNT,
                              MAX_UNITS_PER_TRANCHE, PRORATE_FINAL_TRANCHE, EFF_DATE, EFF_END_DATE,
                              FACILITY_SCOPE, SOURCE_CIRCULAR, SOURCE_PAGES
                       FROM Z_BENEFIT_RULES WHERE ACTIVE='T' ORDER BY ID""")
        cols = [d[0] for d in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            data["z_rules"][(r["BENEFIT_PACKAGE"], r["BENEFIT_CODE"])].append(r)

    conn.close()
    return data


def load_previous(path: Optional[str]) -> Tuple[Dict[str, Dict], Dict[str, str], Dict[str, str]]:
    """Return (code -> concept, code -> parent group code, code -> branch) of the previous release."""
    if not path:
        return {}, {}, {}
    with open(path, encoding="utf-8") as f:
        prev = json.load(f)
    concepts, parent, branch = {}, {}, {}

    def walk(nodes, parent_code, branch_code):
        for c in nodes:
            concepts.setdefault(c["code"], c)
            if parent_code:
                parent.setdefault(c["code"], parent_code)
            if branch_code:
                branch.setdefault(c["code"], branch_code)
            b = branch_code or (c["code"] if c["code"] in ("ICD", "RVS") else None)
            walk(c.get("concept", []), c["code"], b if c["code"] != "ACR" else None)

    for root in prev.get("concept", []):
        walk(root.get("concept", []), None, None)
    return concepts, parent, branch


# ---------------------------------------------------------------- concept builders

def rule_properties(rule: Optional[Dict]) -> List[Dict]:
    if not rule:
        return []
    props = []
    for col, name in AMOUNT_FIELDS:
        v = as_float(rule.get(col))
        if v is not None:
            props.append(prop(name, valueDecimal=v))
    for col, name in FACILITY_FIELDS:
        v = as_bool(rule.get(col))
        if v is not None:
            props.append(prop(name, valueBoolean=v))
    for hci in (rule.get("OTHER_HCIS") or "").split():
        props.append(prop("otherHcis", valueCode=hci))
    if rule.get("EFF_DATE"):
        props.append(prop("ruleEffDate", valueString=rule["EFF_DATE"]))
    if rule.get("EFF_END_DATE"):
        props.append(prop("ruleEndDate", valueString=rule["EFF_END_DATE"]))
    return props


def condition_properties(conds: List[Dict]) -> List[Dict]:
    props = []
    seen_numeric = set()
    for c in conds:
        text = f"[{c['component']}] {c['type']}"
        if c.get("label"):
            text += f" ({c['label']})"
        text += f": {c['text']}"
        src = c.get("circular") or ""
        if c.get("pages"):
            src += f" p.{c['pages']}"
        if src:
            text += f" ({src.strip()})"
        if c.get("endDate"):
            text += f" [effective {c['effDate']} to {c['endDate']}]"
        props.append(prop("rateCondition", valueString=text))
        num = CONDITION_NUMERIC.get(c["type"])
        if num and c.get("quantity") is not None and num[0] not in seen_numeric:
            q = float(c["quantity"])
            if q.is_integer():
                seen_numeric.add(num[0])
                props.append(prop(num[0], **{num[1]: int(q)}))
            else:
                # Integer property cannot hold it; the rateCondition text keeps the exact value.
                print(f"WARNING: non-integer {c['type']} quantity {q} kept in rateCondition text only")
    return props


def package_properties(data: Dict, ctype: str, code: str) -> List[Dict]:
    # Z Benefit codes are typed Z_BENEFIT in the package tables but live in the
    # RVS branch, so an RVS concept also picks up its Z_BENEFIT package rows.
    keys = [(ctype, code)] + ([("Z_BENEFIT", code)] if ctype == "RVS" else [])
    pids, others, facs = [], set(), set()
    for k in keys:
        pids += [p for p in data["package_codes"].get(k, []) if p not in pids]
        others |= data["exclusive"].get(k, set())
        facs |= data["package_facilities"].get(k, set())
    props = [prop("benefitPackage", valueCode=pkg_code(pid)) for pid in pids]
    props += [prop("mutuallyExclusiveWith", valueCode=o) for o in sorted(others)]
    props += [prop("packageFacility", valueCode=f) for f in sorted(facs)]
    return props


def group_concept(group_id: str, info: Dict) -> Dict:
    c = {"code": group_id, "display": info["display"],
         "property": [prop("codeType", valueCode="GROUP"),
                      prop("groupType", valueCode="PC" if group_id.startswith("PC") else "CR")]}
    if info.get("effDate"):
        c["property"].append(prop("effDate", valueString=info["effDate"]))
    return c


def retired_copy(old: Dict) -> Dict:
    c = {"code": old["code"], "display": old.get("display", "")}
    props = [p for p in old.get("property", []) if p["code"] not in ("inactive", "status")]
    props += [prop("inactive", valueBoolean=True), prop("status", valueCode="retired")]
    c["property"] = props
    return c


# ---------------------------------------------------------------- CodeSystem

def build_codesystem(data: Dict, version: str, prev_path: Optional[str], data_as_of: str):
    prev_concepts, prev_parent, prev_branch = load_previous(prev_path)
    groups = data["groups"]
    stats: Dict[str, Any] = {}

    # ---------- ICD branch
    icd_groups: Dict[str, Dict] = {}
    icd_seen = set()
    for gid, code, desc in data["group_icds"]:
        if code in icd_seen:
            continue
        icd_seen.add(code)
        who = data["who"].get(code, {"display": desc, "phicCovered": True})
        c = {"code": code, "display": who.get("display") or desc,
             "property": [prop("codeType", valueCode="ICD")]}
        for key in ("phicCovered", "chapterCode", "chapterName", "blockCode", "parentCode"):
            if who.get(key):
                vt = "valueBoolean" if key == "phicCovered" else "valueString"
                c["property"].append(prop(key, **{vt: who[key]}))
        c["property"] += rule_properties(data["icd_rules"].get((gid, code)))
        c["property"] += condition_properties(data["conditions"].get(("ICD", code), []))
        c["property"] += package_properties(data, "ICD", code)
        icd_groups.setdefault(gid, group_concept(gid, groups[gid])).setdefault("concept", []).append(c)

    # ---------- RVS branch: one home group per code (latest rule wins; ties keep
    # the previously published parent, then source order). Others -> alsoInGroup.
    rvs_by_code: Dict[str, List[Tuple[str, str, float]]] = defaultdict(list)
    order: List[str] = []
    for gid, code, desc, rvu in data["group_rvs"]:
        if code not in rvs_by_code:
            order.append(code)
        rvs_by_code[code].append((gid, desc, rvu))

    rvs_home: Dict[str, Tuple[str, str, float]] = {}
    moved = []
    for code in order:
        memberships = rvs_by_code[code]

        def rank(m):
            rule = data["rvs_rules"].get((m[0], code))
            return (iso(rule["EFF_DATE"]) if rule else "", 1 if prev_parent.get(code) == m[0] else 0)

        home = max(memberships, key=rank) if len(memberships) > 1 else memberships[0]
        rvs_home[code] = home
        if code in prev_parent and prev_branch.get(code) == "RVS" and prev_parent[code] != home[0]:
            moved.append({"code": code, "from": prev_parent[code], "to": home[0]})

    # Group order follows source order of the home memberships.
    rvs_groups: Dict[str, Dict] = {}
    for code in order:
        gid, desc, rvu = rvs_home[code]
        c = {"code": code, "display": desc, "property": [prop("codeType", valueCode="RVS")]}
        if rvu:
            c["property"].append(prop("rvu", valueDecimal=rvu))
        c["property"] += rule_properties(data["rvs_rules"].get((gid, code)))
        for other_gid, _, _ in rvs_by_code[code]:
            if other_gid != gid:
                c["property"].append(prop("alsoInGroup", valueCode=other_gid))
        c["property"] += condition_properties(data["conditions"].get(("RVS", code), []))
        c["property"] += package_properties(data, "RVS", code)
        rvs_groups.setdefault(gid, group_concept(gid, groups[gid])).setdefault("concept", []).append(c)

    # ---------- carry forward previously published leaf codes that are gone
    active_codes = set(icd_seen) | set(rvs_home)
    retired = []
    for code, old in prev_concepts.items():
        ctype = next((p.get("valueCode") for p in old.get("property", []) if p["code"] == "codeType"), None)
        if ctype not in ("ICD", "RVS") or code in active_codes:
            continue
        gid = prev_parent.get(code)
        target = icd_groups if ctype == "ICD" else rvs_groups
        if gid not in target:
            info = groups.get(gid) or {"display": prev_concepts.get(gid, {}).get("display", gid)}
            target[gid] = group_concept(gid, info)
        target[gid].setdefault("concept", []).append(retired_copy(old))
        retired.append({"code": code, "type": ctype, "group": gid, "display": old.get("display", "")})

    # ---------- Z Benefit tranche codes (codes paid in tranches, not in ACR groups)
    z_groups: Dict[str, Dict] = {}
    z_count = 0
    for (pkg, code), rules in data["z_rules"].items():
        if code in active_codes:
            continue  # already published elsewhere; do not duplicate a code
        rules = sorted(rules, key=lambda r: (r["TRANCHE_NUMBER"] or r["FIRST_TRANCHE"] or 0))
        first = rules[0]
        c = {"code": code, "display": first["DESCRIPTION"],
             "property": [prop("codeType", valueCode="ZBENEFIT")]}
        total = 0.0
        tranche_count = 0
        for r in rules:
            if r["RULE_TYPE"] == "NUMBERED":
                tranche_count += 1
                total += r["TRANCHE_AMOUNT"]
                text = f"Tranche {r['TRANCHE_NUMBER']}: {peso(r['TRANCHE_AMOUNT'])} - {r['DESCRIPTION']}"
            else:
                n = r["LAST_TRANCHE"] - r["FIRST_TRANCHE"] + 1
                tranche_count += n
                total += r["TRANCHE_AMOUNT"] * n
                text = (f"Tranches {r['FIRST_TRANCHE']}-{r['LAST_TRANCHE']}: {peso(r['TRANCHE_AMOUNT'])} each "
                        f"({peso(r['UNIT_AMOUNT'])} per unit, up to {r['MAX_UNITS_PER_TRANCHE']} units per tranche"
                        f"{'; final tranche prorated' if r['PRORATE_FINAL_TRANCHE'] else ''}) - {r['DESCRIPTION']}")
            c["property"].append(prop("zTranche", valueString=text))
        c["property"] += [
            prop("zTrancheCount", valueInteger=tranche_count),
            prop("zTotalAmount", valueDecimal=round(total, 2)),
            prop("zFacilityScope", valueString=first["FACILITY_SCOPE"]),
            prop("sourceCircular", valueString=first["SOURCE_CIRCULAR"]),
            prop("sourcePages", valueString=", ".join(sorted({str(r["SOURCE_PAGES"]) for r in rules}))),
            prop("ruleEffDate", valueString=first["EFF_DATE"]),
        ]
        if first.get("EFF_END_DATE"):
            c["property"].append(prop("ruleEndDate", valueString=first["EFF_END_DATE"]))
        c["property"] += condition_properties(data["conditions"].get(("Z_BENEFIT", code), []))
        if pkg not in z_groups:
            info = groups.get(pkg) or {
                "display": f"Z Benefits Package ({first['SOURCE_CIRCULAR']})", "effDate": first["EFF_DATE"]}
            z_groups[pkg] = group_concept(pkg, info)
            z_groups[pkg]["property"].append(prop("sourceCircular", valueString=first["SOURCE_CIRCULAR"]))
        z_groups[pkg].setdefault("concept", []).append(c)
        z_count += 1

    # ---------- benefit packages
    pkg_concepts = []
    for pid, p in data["packages"].items():
        c = {"code": pkg_code(pid), "display": p["display"],
             "definition": f"Benefit package {pid} ({p['circular'] or 'no circular recorded'}). "
                           f"Member codes carry benefitPackage = {pkg_code(pid)}.",
             "property": [prop("codeType", valueCode="PACKAGE"),
                          prop("packageType", valueCode=p["packageType"]),
                          prop("selectionType", valueCode=p["selectionType"])]}
        if p.get("effDate"):
            c["property"].append(prop("effDate", valueString=p["effDate"]))
        if p.get("endDate"):
            c["property"].append(prop("effEndDate", valueString=p["endDate"]))
        if p.get("circular"):
            c["property"].append(prop("sourceCircular", valueString=p["circular"]))
        if p.get("pages"):
            c["property"].append(prop("sourcePages", valueString=str(p["pages"])))
        pkg_concepts.append(c)

    # ---------- assemble
    def category(code, display, definition, children):
        return {"code": code, "display": display, "definition": definition,
                "property": [prop("codeType", valueCode="CATEGORY")], "concept": children}

    categories = [
        category("ICD", "ICD-10 Diagnosis Codes",
                 "International Classification of Diseases, 10th Revision diagnosis codes in PhilHealth ACR Library",
                 list(icd_groups.values())),
        category("RVS", "RVS Procedure Codes",
                 "Relative Value Scale procedure codes in PhilHealth ACR Library",
                 list(rvs_groups.values())),
    ]
    if z_groups:
        categories.append(category(
            "ZBEN", "Z Benefit Tranche Codes",
            "Z Benefit codes paid in tranches (Z_BENEFIT_RULES) that are not listed in an ACR group",
            list(z_groups.values())))
    if pkg_concepts:
        categories.append(category(
            "PKG", "Benefit Packages",
            "Benefit packages from PhilHealth circulars. Codes reference their package through the benefitPackage property.",
            pkg_concepts))

    root = {"code": "ACR", "display": "PhilHealth All Case Rate (ACR) Library",
            "definition": "Comprehensive case rate library containing ICD-10 diagnosis codes and RVS procedure codes with financial rules",
            "property": [prop("codeType", valueCode="ROOT")], "concept": categories}

    # ---------- integrity checks
    all_codes: List[str] = []
    used_props = set()

    def walk(nodes):
        for n in nodes:
            all_codes.append(n["code"])
            used_props.update(p["code"] for p in n.get("property", []))
            walk(n.get("concept", []))

    walk([root])
    seen, dup = set(), set()
    for c in all_codes:
        (dup if c in seen else seen).add(c)
    if dup:
        raise SystemExit(f"Duplicate concept codes: {sorted(dup)[:20]}")
    declared = {p["code"] for p in PROPERTY_DEFS}
    if used_props - declared:
        raise SystemExit(f"Undeclared properties: {sorted(used_props - declared)}")
    tagged = defaultdict(set)

    def collect(nodes):
        for n in nodes:
            for p in n.get("property", []):
                if p["code"] == "benefitPackage":
                    tagged[p["valueCode"]].add(n["code"])
            collect(n.get("concept", []))

    collect([root])
    for pid, members in data["package_members"].items():
        missing = {code for _, code in members} - tagged[pkg_code(pid)]
        if missing:
            raise SystemExit(f"Package {pid}: members not tagged with benefitPackage: {sorted(missing)}")

    icd_leaf = sum(len(g.get("concept", [])) for g in icd_groups.values())
    rvs_leaf = sum(len(g.get("concept", [])) for g in rvs_groups.values())
    n_groups = len(icd_groups) + len(rvs_groups) + len(z_groups)
    stats.update({
        "total": len(all_codes), "icdGroups": len(icd_groups), "rvsGroups": len(rvs_groups),
        "zGroups": len(z_groups), "icdCodes": icd_leaf, "rvsCodes": rvs_leaf, "zCodes": z_count,
        "packages": len(pkg_concepts), "retired": retired, "moved": moved,
        "conditionsCodes": len(data["conditions"]),
        "multiGroupRvs": {c: [m[0] for m in ms] for c, ms in rvs_by_code.items() if len(ms) > 1},
    })

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cs = {
        "resourceType": "CodeSystem",
        "id": CS_ID,
        "meta": {"lastUpdated": now},
        "url": CS_URL,
        "identifier": [{"system": "urn:ietf:rfc:3986", "value": "urn:oid:2.16.840.1.113883.3.8.2.1"}],
        "version": f"{version}-hierarchical",
        "name": "PHICACRLibrary",
        "title": "PhilHealth All Case Rate (ACR) Library - Hierarchical",
        "status": "active",
        "experimental": False,
        "date": now,
        "publisher": PUBLISHER,
        "contact": CONTACT,
        "description": (
            f"Hierarchical code system for the PhilHealth ACR Library v{version} (data as of {data_as_of}). "
            f"Ontology: ACR (Root) -> ICD / RVS / ZBEN / PKG (Categories) -> Groups or Packages -> Codes. "
            f"Contains {n_groups} groups, {icd_leaf} ICD-10 codes, {rvs_leaf} RVS codes, "
            f"{z_count} Z Benefit tranche codes and {len(pkg_concepts)} benefit packages, with financial rules, "
            f"billing conditions and benefit-package relationships. {len(retired)} codes from the previous "
            f"release are kept as inactive. {DISCLAIMER}"),
        "caseSensitive": True,
        "valueSet": COMPLETE_VS_URL,
        "hierarchyMeaning": "is-a",
        "content": "complete",
        "count": len(all_codes),
        "property": PROPERTY_DEFS,
        "concept": [root],
    }
    return cs, stats


# ---------------------------------------------------------------- ValueSets

def valueset(vs_id, url, name, title, description, version, include, identifier_oid=None):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    vs = {"resourceType": "ValueSet", "id": vs_id, "meta": {"lastUpdated": now}, "url": url}
    if identifier_oid:
        vs["identifier"] = [{"system": "urn:ietf:rfc:3986", "value": f"urn:oid:{identifier_oid}"}]
    vs.update({
        "version": version, "name": name, "title": title, "status": "active", "experimental": False,
        "date": now, "publisher": PUBLISHER, "contact": CONTACT, "description": description,
        "compose": {"include": [dict({"system": CS_URL, "version": f"{version}-hierarchical"}, **include)]},
    })
    return vs


def build_valuesets(data: Dict, version: str, stats: Dict) -> List[Dict]:
    out = [
        valueset("phic-acr-hierarchical", COMPLETE_VS_URL, "PHICACRLibraryHierarchical",
                 "PhilHealth ACR Library - Hierarchical View",
                 "All concepts of the PhilHealth ACR Library CodeSystem (the CodeSystem's own value set). "
                 "Use $expand with includeHierarchy=true to see the nested structure.",
                 version, {}, "2.16.840.1.113883.3.8.2.20"),
        valueset("phic-acr-icd-hierarchical", f"{VS_BASE}/acr-icd-hierarchical", "PHICACRICDHierarchical",
                 "PhilHealth ACR Library - ICD-10 Hierarchical",
                 f"ICD-10 branch: the ICD category, {stats['icdGroups']} ACR groups and {stats['icdCodes']} ICD-10 codes.",
                 version, {"filter": [{"property": "concept", "op": "is-a", "value": "ICD"}]},
                 "2.16.840.1.113883.3.8.2.30"),
        valueset("phic-acr-rvs-hierarchical", f"{VS_BASE}/acr-rvs-hierarchical", "PHICACRRVSHierarchical",
                 "PhilHealth ACR Library - RVS Hierarchical",
                 f"RVS branch: the RVS category, {stats['rvsGroups']} ACR groups and {stats['rvsCodes']} RVS codes.",
                 version, {"filter": [{"property": "concept", "op": "is-a", "value": "RVS"}]},
                 "2.16.840.1.113883.3.8.2.31"),
    ]
    if stats["zCodes"]:
        out.append(valueset(
            "phic-acr-zbenefit-tranche", f"{VS_BASE}/acr-zbenefit-tranche", "PHICACRZBenefitTranche",
            "PhilHealth ACR Library - Z Benefit Tranche Codes",
            f"Z Benefit codes paid in tranches: {stats['zGroups']} package group(s) and {stats['zCodes']} codes.",
            version, {"filter": [{"property": "concept", "op": "descendent-of", "value": "ZBEN"}]}))
    if data["packages"]:
        out.append(valueset(
            "phic-acr-benefit-packages", f"{VS_BASE}/acr-benefit-packages", "PHICACRBenefitPackages",
            "PhilHealth ACR Library - Benefit Packages",
            f"The {len(data['packages'])} benefit packages defined in PhilHealth circulars.",
            version, {"filter": [{"property": "concept", "op": "descendent-of", "value": "PKG"}]}))
    for pid, p in data["packages"].items():
        members = data["package_members"].get(pid, [])
        out.append(valueset(
            vs_id_for_package(pid), f"{VS_BASE}/acr-pkg-{pid.lower()}",
            "PHICACRPkg" + "".join(ch for ch in pid if ch.isalnum()),
            f"PhilHealth ACR Package - {p['display']}"[:250],
            f"Codes in benefit package {pid} ({p['circular'] or 'no circular'}; selection: "
            f"{p['selectionType']}). {len(members)} code(s).",
            version, {"filter": [{"property": "benefitPackage", "op": "=", "value": pkg_code(pid)}]}))
    return out


# ---------------------------------------------------------------- report

def change_report(prev_path: Optional[str], cs: Dict, stats: Dict) -> Dict:
    prev_concepts, prev_parent, _ = load_previous(prev_path)
    new_concepts, new_parent, _ = load_previous_from_obj(cs)

    def pmap(c):
        m = defaultdict(list)
        for p in c.get("property", []):
            v = next((p[k] for k in p if k.startswith("value")), None)
            m[p["code"]].append(v)
        return m

    added = [c for c in new_concepts if c not in prev_concepts]
    display_changed, rate_changed, prop_changes = [], [], defaultdict(int)
    for code, nc in new_concepts.items():
        oc = prev_concepts.get(code)
        if not oc:
            continue
        if (oc.get("display") or "") != (nc.get("display") or ""):
            display_changed.append({"code": code, "old": oc.get("display"), "new": nc.get("display")})
        om, nm = pmap(oc), pmap(nc)
        for k in set(om) | set(nm):
            if sorted(map(str, om.get(k, []))) != sorted(map(str, nm.get(k, []))):
                prop_changes[k] += 1
        oa, na = om.get("primaryAmount", [None])[0], nm.get("primaryAmount", [None])[0]
        if oa != na and (oa is not None or na is not None):
            rate_changed.append({"code": code, "old": oa, "new": na})
    return {
        "previousVersion": json.load(open(prev_path)).get("version") if prev_path else None,
        "newVersion": cs["version"],
        "conceptCount": {"previous": len(prev_concepts), "new": len(new_concepts)},
        "added": added,
        "retired": stats["retired"],
        "movedRvs": stats["moved"],
        "displayChanged": display_changed,
        "primaryAmountChanged": rate_changed,
        "propertyChangeCounts": dict(sorted(prop_changes.items(), key=lambda kv: -kv[1])),
        "multiGroupRvs": stats["multiGroupRvs"],
    }


def load_previous_from_obj(cs: Dict):
    tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".tmp-cs.json")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cs, f)
    try:
        return load_previous(tmp)
    finally:
        os.remove(tmp)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Generate paired ACR CodeSystem + ValueSets")
    ap.add_argument("--db", required=True, help="Source ACR SQLite database")
    ap.add_argument("--version", required=True, help="Release version, e.g. 2.6.0")
    ap.add_argument("--data-as-of", default="", help="Source data date (YYYY-MM-DD)")
    ap.add_argument("--previous", help="Previously published CodeSystem JSON (for carry-forward + report)")
    ap.add_argument("--out", default="output", help="Output directory")
    args = ap.parse_args()

    data = load(args.db)
    cs, stats = build_codesystem(data, args.version, args.previous, args.data_as_of or "unknown")
    vss = build_valuesets(data, args.version, stats)

    os.makedirs(args.out, exist_ok=True)
    # Remove stale ValueSet files so the manifest and the folder always agree.
    for f in os.listdir(args.out):
        if f.startswith("ValueSet-") and f.endswith(".json"):
            os.remove(os.path.join(args.out, f))

    cs_file = "CodeSystem-acr-hierarchical.json"
    with open(os.path.join(args.out, cs_file), "w", encoding="utf-8") as f:
        json.dump(cs, f, indent=2, ensure_ascii=False)
    vs_files = []
    for vs in vss:
        name = f"ValueSet-{vs['id']}.json"
        with open(os.path.join(args.out, name), "w", encoding="utf-8") as f:
            json.dump(vs, f, indent=2, ensure_ascii=False)
        vs_files.append(name)

    manifest = {
        "version": args.version,
        "codeSystemVersion": cs["version"],
        "dataAsOf": args.data_as_of,
        "codeSystem": cs_file,
        "valueSets": vs_files,
        "counts": {k: v for k, v in stats.items() if isinstance(v, int)},
    }
    with open(os.path.join(args.out, "release-manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    if args.previous:
        report = change_report(args.previous, cs, stats)
        with open(os.path.join(args.out, "change-report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

    print(json.dumps(manifest, indent=2))
    print(f"retired carried forward: {len(stats['retired'])}, RVS moved groups: {len(stats['moved'])}")


if __name__ == "__main__":
    main()

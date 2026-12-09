#!/usr/bin/env python3
"""Smoke-test a published ACR release. Usage: python3 verify-release.py <fhir base> [url suffix, e.g. -staging]"""
import json, sys, urllib.request, urllib.parse
S = sys.argv[1]; suffix = sys.argv[2] if len(sys.argv) > 2 else ""
CS = "http://www.philhealth.gov.ph/fhir/CodeSystem/acr-library" + suffix
VS = "http://www.philhealth.gov.ph/fhir/ValueSet/"
man = json.load(open("output/release-manifest.json"))
fails = 0
def get(path, **q):
    url = f"{S}/{path}?" + urllib.parse.urlencode(q, doseq=True)
    req = urllib.request.Request(url, headers={"Accept": "application/fhir+json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r: return json.load(r)
    except urllib.error.HTTPError as e: return json.loads(e.read() or b"{}") | {"_http": e.code}
def check(name, ok, detail=""):
    global fails; fails += not ok; print(("PASS " if ok else "FAIL ") + name, detail)
def params(p): return {x["name"]: next((x[k] for k in x if k.startswith("value")), x.get("part")) for x in p.get("parameter", [])}
def props(p): return [(pp["part"][0]["valueCode"], next((v for k,v in pp["part"][1].items() if k.startswith("value")), None)) for pp in p.get("parameter",[]) if pp["name"]=="property"]

cs = get("CodeSystem", url=CS, _elements="version,count")
v = [e["resource"].get("version") for e in cs.get("entry", [])]
check("CodeSystem version", v == [man["codeSystemVersion"]], v)
expect = {"acr-hierarchical": man["counts"]["total"], "acr-icd-hierarchical": 1+man["counts"]["icdGroups"]+man["counts"]["icdCodes"],
          "acr-zbenefit-tranche": man["counts"]["zGroups"]+man["counts"]["zCodes"], "acr-benefit-packages": man["counts"]["packages"],
          "acr-pkg-pc20260006": 8, "acr-pkg-pc20260008": 5, "acr-pkg-pc20260020-z030a": 1}
for vs, n in expect.items():
    e = get("ValueSet/$expand", url=VS+vs+suffix, count=0)
    check(f"$expand {vs}", e.get("expansion", {}).get("total") == n, f"total={e.get('expansion',{}).get('total')} expected={n} {e.get('issue', '')}")
rvs = get("ValueSet/$expand", url=VS+"acr-rvs-hierarchical"+suffix, count=0)["expansion"]["total"]
print("     rvs expansion total", rvs, "(1 category + groups + codes incl. retired)")
lk = get("CodeSystem/$lookup", system=CS, code="PMR04A1", property=["rateCondition","primaryAmount","unitsPerBundle","parent"])
pp = props(lk)
check("$lookup PMR04A1 conditions", any(k=="rateCondition" for k,_ in pp) and ("unitsPerBundle",12) in pp, pp[:4])
lk = get("CodeSystem/$lookup", system=CS, code="Z017.5", property=["zTranche","zTotalAmount"])
check("$lookup Z017.5 tranche", ("zTotalAmount", 45000.0) in props(lk) or ("zTotalAmount", 45000) in props(lk), props(lk))
lk = get("CodeSystem/$lookup", system=CS, code="LEPT1", property=["benefitPackage","mutuallyExclusiveWith"])
check("$lookup LEPT1 package links", ("benefitPackage","PKG-PC20260008") in props(lk) and ("mutuallyExclusiveWith","LEPT5") in props(lk), props(lk))
vc = params(get("CodeSystem/$validate-code", url=CS, code="99501"))
check("$validate-code retired 99501 resolves", vc.get("result") is True and vc.get("inactive") in (True, None), vc)
vc = params(get("ValueSet/$validate-code", url=VS+"acr-pkg-pc20260008"+suffix, system=CS, code="ANV01"))
check("ANV01 not in leptospirosis pick-list", vc.get("result") is False, vc.get("result"))
sb = params(get("CodeSystem/$subsumes", system=CS, codeA="ICD", codeB="A00.0"))
check("$subsumes ICD > A00.0", sb.get("outcome") == "subsumes", sb)
sb = params(get("CodeSystem/$subsumes", system=CS, codeA="PC20260020", codeB="Z030A"))
check("Z030A now under PC20260020", sb.get("outcome") == "subsumes", sb)
vc = params(get("ValueSet/$validate-code", url=VS+"acr-icd-hierarchical"+suffix, system=CS, code="CR4661"))
check("RVS group not in ICD pick-list", vc.get("result") is False, vc.get("result"))
print("FAILURES:", fails); sys.exit(1 if fails else 0)

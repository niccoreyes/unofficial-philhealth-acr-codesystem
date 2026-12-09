#!/usr/bin/env bun
/**
 * Upload the paired ACR terminology release (CodeSystem + ValueSets) to a FHIR
 * terminology server. Files are read from output/release-manifest.json, which
 * generate-release.py writes, so the CodeSystem and its ValueSets always go up
 * together with matching versions.
 *
 * Usage:
 *   bun run upload-terminology.ts --dry-run             # load + summarize only
 *   bun run upload-terminology.ts --upload              # PUT to the server
 *   bun run upload-terminology.ts --upload --staging    # rehearse under *-staging ids/urls
 *   bun run upload-terminology.ts --delete-staging      # remove the *-staging rehearsal copies
 *   bun run upload-terminology.ts --upload --server https://example.org/fhir
 *   bun run upload-terminology.ts --upload --rollback backup/live-2.3.1-20261209
 *       (on any failure, re-PUT the previous release from that folder and remove new ValueSets)
 *
 * Auth (optional): FHIR_USER + FHIR_PASSWORD (HTTP Basic) or FHIR_TOKEN (Bearer).
 */

import { createInterface } from "readline";

const OUTPUT_DIR = "./output";
const DEFAULT_SERVER = "https://tx.fhirlab.net/fhir";
const STAGING_SUFFIX = "-staging";

interface Manifest {
  version: string;
  codeSystemVersion: string;
  codeSystem: string;
  valueSets: string[];
}

interface Result {
  ref: string;
  ok: boolean;
  status: number;
  message: string;
}

function arg(name: string): string | undefined {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : undefined;
}

function headers(): Record<string, string> {
  const h: Record<string, string> = {
    "Content-Type": "application/fhir+json",
    Accept: "application/fhir+json",
  };
  if (process.env.FHIR_TOKEN) {
    h.Authorization = `Bearer ${process.env.FHIR_TOKEN}`;
  } else if (process.env.FHIR_USER && process.env.FHIR_PASSWORD) {
    h.Authorization =
      "Basic " + Buffer.from(`${process.env.FHIR_USER}:${process.env.FHIR_PASSWORD}`).toString("base64");
  }
  return h;
}

async function loadJson(path: string): Promise<any> {
  return JSON.parse(await Bun.file(path).text());
}

/** Rewrite ids and canonical URLs so a rehearsal never touches the live resources. */
function toStaging(resource: any, csUrl: string): any {
  const r = structuredClone(resource);
  r.id = `${r.id}${STAGING_SUFFIX}`;
  r.url = `${r.url}${STAGING_SUFFIX}`;
  r.title = `${r.title} (STAGING)`;
  delete r.identifier;
  if (r.resourceType === "CodeSystem" && r.valueSet) r.valueSet = `${r.valueSet}${STAGING_SUFFIX}`;
  if (r.resourceType === "ValueSet") {
    for (const inc of r.compose?.include ?? []) {
      if (inc.system === csUrl) inc.system = `${csUrl}${STAGING_SUFFIX}`;
    }
  }
  return r;
}

async function put(server: string, resource: any): Promise<Result> {
  const ref = `${resource.resourceType}/${resource.id}`;
  try {
    const res = await fetch(`${server}/${ref}`, {
      method: "PUT",
      headers: headers(),
      body: JSON.stringify(resource),
    });
    const text = await res.text();
    return {
      ref,
      ok: res.ok,
      status: res.status,
      message: res.ok ? `uploaded (${res.status})` : `${res.status} ${res.statusText} ${text.slice(0, 600)}`,
    };
  } catch (e) {
    return { ref, ok: false, status: 0, message: `network error: ${e instanceof Error ? e.message : e}` };
  }
}

async function del(server: string, ref: string): Promise<Result> {
  try {
    const res = await fetch(`${server}/${ref}`, { method: "DELETE", headers: headers() });
    const text = await res.text();
    return { ref, ok: res.ok || res.status === 404 || res.status === 410, status: res.status, message: text.slice(0, 300) };
  } catch (e) {
    return { ref, ok: false, status: 0, message: `network error: ${e instanceof Error ? e.message : e}` };
  }
}

function confirm(question: string): Promise<boolean> {
  const rl = createInterface({ input: process.stdin, output: process.stdout });
  return new Promise((resolve) =>
    rl.question(question, (a) => {
      rl.close();
      resolve(["y", "yes"].includes(a.trim().toLowerCase()));
    }),
  );
}

async function main() {
  const server = (arg("--server") ?? DEFAULT_SERVER).replace(/\/$/, "");
  const dryRun = process.argv.includes("--dry-run");
  const staging = process.argv.includes("--staging");
  const deleteStaging = process.argv.includes("--delete-staging");
  const autoYes = process.argv.includes("--upload") || process.argv.includes("-u");
  const rollbackDir = arg("--rollback");

  const manifest: Manifest = await loadJson(`${OUTPUT_DIR}/release-manifest.json`);
  const cs = await loadJson(`${OUTPUT_DIR}/${manifest.codeSystem}`);
  const vss = await Promise.all(manifest.valueSets.map((f) => loadJson(`${OUTPUT_DIR}/${f}`)));

  console.log(`ACR terminology release ${manifest.version} -> ${server}${staging || deleteStaging ? " [STAGING]" : ""}`);
  console.log(`CodeSystem ${cs.id} ${cs.url} ${cs.version} (count ${cs.count})`);
  for (const vs of vss) {
    if (vs.compose.include[0].version !== cs.version) {
      throw new Error(`ValueSet ${vs.id} pins ${vs.compose.include[0].version}, CodeSystem is ${cs.version}`);
    }
    console.log(`ValueSet   ${vs.id} ${vs.version}`);
  }

  if (dryRun) return console.log("Dry run: nothing uploaded or deleted.");

  if (deleteStaging) {
    const refs = [...vss.map((v) => `ValueSet/${v.id}${STAGING_SUFFIX}`), `CodeSystem/${cs.id}${STAGING_SUFFIX}`];
    const results = [];
    for (const ref of refs) results.push(await del(server, ref));
    results.forEach((r) => console.log(`${r.ok ? "OK  " : "FAIL"} DELETE ${r.ref} ${r.status}`));
    process.exit(results.every((r) => r.ok) ? 0 : 1);
  }

  if (!autoYes && !(await confirm("Upload to server? (y/N): "))) return console.log("Skipped.");

  const csOut = staging ? toStaging(cs, cs.url) : cs;
  const vsOut = staging ? vss.map((v) => toStaging(v, cs.url)) : vss;

  // CodeSystem first so ValueSets resolve against the new version.
  const results: Result[] = [await put(server, csOut)];
  console.log(`${results[0].ok ? "OK  " : "FAIL"} ${results[0].ref} ${results[0].message}`);
  if (!results[0].ok) process.exit(1); // nothing changed on the server yet
  for (const vs of vsOut) {
    const r = await put(server, vs);
    results.push(r);
    console.log(`${r.ok ? "OK  " : "FAIL"} ${r.ref} ${r.message}`);
  }
  const failed = results.filter((r) => !r.ok).length;
  console.log(`${results.length - failed} uploaded, ${failed} failed`);
  if (failed && rollbackDir && !staging) {
    // Partial release: put every previously live resource back so the server is consistent again.
    console.log(`Rolling back from ${rollbackDir} ...`);
    const glob = new Bun.Glob("*.json");
    for await (const f of glob.scan(rollbackDir)) {
      const r = await put(server, await loadJson(`${rollbackDir}/${f}`));
      console.log(`${r.ok ? "OK  " : "FAIL"} restore ${r.ref} ${r.message}`);
    }
    // ValueSets that are new in this release did not exist before; remove them.
    const restored = new Set<string>();
    for await (const f of glob.scan(rollbackDir)) restored.add(`ValueSet/${(await loadJson(`${rollbackDir}/${f}`)).id}`);
    for (const vs of vsOut) {
      const ref = `ValueSet/${vs.id}`;
      if (!restored.has(ref) && results.some((r) => r.ref === ref && r.ok)) {
        const d = await del(server, ref);
        console.log(`${d.ok ? "OK  " : "FAIL"} remove new ${ref}`);
      }
    }
  } else if (failed && !staging) {
    console.log("Partial release on the server. Re-run, or pass --rollback <dir of previous release JSON> to restore.");
  }
  process.exit(failed ? 1 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

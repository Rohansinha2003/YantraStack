/** Reads the API's own description, for the explorer in the console. */

export interface Schema { $ref?: string; type?: string; enum?: unknown[]; const?: unknown; default?: unknown; properties?: Record<string, Schema>; required?: string[]; items?: Schema; anyOf?: Schema[]; additionalProperties?: unknown; description?: string; minimum?: number; maximum?: number }
export interface Parameter { name: string; in: "path" | "query"; required?: boolean; description?: string; schema: Schema }
export interface Described { summary?: string; description?: string; tags?: string[]; parameters?: Parameter[]; requestBody?: { content: Record<string, { schema: Schema }> }; responses: Record<string, { description?: string }> }
export interface Document { paths: Record<string, Record<string, Described>>; components: { schemas: Record<string, Schema> } }
export interface Operation { id: string; method: string; path: string; group: string; about: string; more: string; parameters: Parameter[]; body: Schema | null; upload: boolean }

export function operations(doc: Document): Operation[] {
  return Object.entries(doc.paths).flatMap(([path, methods]) => Object.entries(methods).map(([method, d]): Operation => {
    const json = d.requestBody?.content["application/json"]?.schema ?? null;
    return { id: `${method} ${path}`, method: method.toUpperCase(), path, group: d.tags?.[0] ?? "other", about: d.summary ?? path, more: d.description ?? "", parameters: (d.parameters ?? []).filter((p) => p.in === "path" || p.in === "query"), body: json, upload: path.endsWith("/packages") && method === "post" };
  }));
}

/** A body to start from: what is required, and the defaults of the rest. */
export function sample(schema: Schema, all: Document["components"]["schemas"], depth = 0): unknown {
  if (depth > 5) return null;
  if (schema.$ref) return sample(all[schema.$ref.split("/").at(-1)!] ?? {}, all, depth + 1);
  if (schema.default !== undefined) return schema.default;
  if (schema.const !== undefined) return schema.const;
  if (schema.enum) return schema.enum[0];
  if (schema.anyOf) return schema.anyOf.some((s) => s.type === "null") ? null : sample(schema.anyOf[0]!, all, depth + 1);
  switch (schema.type) {
    case "object": return Object.fromEntries(Object.entries(schema.properties ?? {}).filter(([name, p]) => schema.required?.includes(name) || p.default !== undefined).map(([name, p]) => [name, sample(p, all, depth + 1)]));
    case "array": return [];
    case "string": return "";
    case "integer": case "number": return schema.minimum ?? 0;
    case "boolean": return false;
    default: return {};
  }
}

const shell = (text: string) => `'${text.replaceAll("'", `'\\''`)}'`;
export interface Prepared { method: string; address: string; path: string; values: Record<string, string>; query: Record<string, string>; body: string | null }
/** The same request for a terminal and for programs. */
export function snippets(r: Prepared, origin: string): { name: string; code: string }[] {
  const lines = [`curl ${r.method === "GET" ? "" : `-X ${r.method} `}${shell(origin + r.address)}`, `-H "Authorization: Bearer $YANTRA_TOKEN"`, ...(r.body === null ? [] : [`-H 'Content-Type: application/json'`, `-d ${shell(compact(r.body))}`])];
  const input = [...(Object.keys(r.values).length ? [`path: ${JSON.stringify(r.values)}`] : []), ...(Object.keys(r.query).length ? [`query: ${JSON.stringify(r.query)}`] : []), ...(r.body === null ? [] : [`body: ${compact(r.body)}`])];
  return [
    { name: "Terminal", code: lines.join(" \\\n  ") },
    { name: "TypeScript", code: `import { Yantra } from "@yantrastack/sdk";\n\nconst yantra = new Yantra({ token: process.env["YANTRA_TOKEN"] });\nconst reply = await yantra.${r.method.toLowerCase()}(${JSON.stringify(r.path)}${input.length ? `, { ${input.join(", ")} }` : ""});` },
    { name: "Python", code: `import json, os, urllib.request\n\nrequest = urllib.request.Request(\n    ${JSON.stringify(origin + r.address)}, method=${JSON.stringify(r.method)},\n    headers={"Authorization": f"Bearer {os.environ['YANTRA_TOKEN']}", "Content-Type": "application/json"},${r.body === null ? "" : `\n    data=json.dumps(json.loads(${JSON.stringify(compact(r.body))})).encode(),`}\n)\nwith urllib.request.urlopen(request) as reply:\n    print(json.load(reply))` },
  ];
}
function compact(text: string): string { try { return JSON.stringify(JSON.parse(text)); } catch { return text; } }

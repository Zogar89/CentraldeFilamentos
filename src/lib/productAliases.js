import plaLines from "../../centraldefilamentos/data/grilon3_pla_lines.json" with { type: "json" };

export function canonicalProductId(id, sourceId) {
  if (typeof id !== "string") return id;
  if (/^pla-pla-boutique-perla-calido-175-(1000|4000)-grilon3$/.test(id)) {
    return id.replace("-calido-", "-");
  }
  if (sourceId === "mundoinsumos" && /^pp-pp-t-.+-175-unknown-grilon3$/.test(id)) {
    return id.replace("-unknown-", "-800-");
  }
  if (!id.startsWith("pla-pro-")) return id;
  const legacyId = id.replace(/^pla-pro-/, "pla-pla-850-");
  return Object.hasOwn(plaLines, legacyId) ? legacyId : id;
}

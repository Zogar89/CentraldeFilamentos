import assert from "node:assert/strict";
import { test } from "node:test";
import { get } from "svelte/store";
import { canonicalProductId } from "../src/lib/productAliases.js";
import { quoteItemMessageLine } from "../src/lib/quoteCoverage.js";
import { lineLabel, lineSearchAliases, matchesSearchTerms } from "../src/lib/shared.js";
import { initializeQuoteList, normalizeQuoteList } from "../src/lib/quoteList.js";
import { createStockWatchWorkspace } from "../src/lib/stockWatchWorkspace.js";

const oldId = "pla-pro-blanco-175-1000-grilon3";

test("supplier quotes use the supplier code when it differs from the catalog", () => {
  const item = { quantity: 2, sku: "M11ING175C", productName: "PLA Hyper Negro" };
  const offer = { provider_sku: "M11ING175CJ" };
  assert.match(quoteItemMessageLine({ item, offer }), /M11ING175CJ$/);
  assert.match(quoteItemMessageLine(item), /M11ING175C$/);
});

test("saved 800 g and sampler quotes follow the presentation originally stored", () => {
  const id = "pp-pp-t-blanco-175-unknown-grilon3";
  const spool = id.replace("unknown", "800");
  const products = [{ id, display_name: "Sampler" }, { id: spool, display_name: "PP-T 800 g" }];
  for (const [originalName, expected] of [["PP-T X 800 GRAMOS", spool], ["SAMPLER X 17 M", id]]) {
    const quote = normalizeQuoteList({ schemaVersion: 1, items: [{ productId: id, originalName }] });
    const result = initializeQuoteList(quote, { ok: true, products });
    assert.equal(result.items[0].productId, expected);
  }
});

test("only the MundoInsumos watch follows the 800 g spool instead of a sampler", () => {
  const mixedId = "pp-pp-t-blanco-175-unknown-grilon3";
  assert.equal(canonicalProductId(mixedId, "mundoinsumos"), "pp-pp-t-blanco-175-800-grilon3");
  assert.equal(canonicalProductId(mixedId, "filamentos3d"), mixedId);
  assert.equal(canonicalProductId("pla-pla-boutique-perla-calido-175-4000-grilon3"),
    "pla-pla-boutique-perla-175-4000-grilon3");
});

const product = {
  id: "pla-pla-850-blanco-175-1000-grilon3",
  display_name: "PLA Hyper Blanco Grilon3 1 kg 1.75 mm",
  material: "PLA",
  brand: "Grilon3",
  variant: "PLA 850",
  subrange: "PLA Hyper",
  weight_g: 1000,
  offers: [{ source_id: "grupo_senz", stock_status: "in_stock", stock_quantity: 42 }],
};

test("an existing quote keeps the sum of both historical presentations", () => {
  const quote = normalizeQuoteList({ schemaVersion: 1, items: [
    { productId: product.id, quantity: 2 },
    { productId: oldId, quantity: 3 },
  ] });
  const result = initializeQuoteList(quote, { ok: true, products: [product] });
  assert.equal(result.shouldSave, true);
  assert.equal(result.removedCount, 0);
  assert.deepEqual(result.items.map(item => [item.productId, item.quantity]), [[product.id, 5]]);
});

test("a saved Pro alert follows the same supplier on the unified card", () => {
  const storage = { getItem: () => JSON.stringify([
    { key: oldId + "::grupo_senz", lastStockStatus: "out_of_stock", lastStockQuantity: 0 },
    { key: product.id + "::grupo_senz", lastStockStatus: "out_of_stock", lastStockQuantity: 0 },
  ]) };
  const workspace = createStockWatchWorkspace({ products: [product], storage });
  assert.equal(workspace.isSubscribed(product, product.offers[0]), true);
  assert.deepEqual(get(workspace.state).alerts.map(a => a.key), [product.id + "::grupo_senz"]);
});

test("commercial labels and legacy searches stay compatible", () => {
  assert.equal(lineLabel(product), "PLA Hyper");
  const values = [product.display_name, product.variant, lineSearchAliases(product)];
  for (const query of ["PLA Hyper", "Pro Hyper", "850 blanco"]) {
    assert.equal(matchesSearchTerms(query, values), true);
  }
  const fast = { ...product, variant: "", subrange: "PLA Fast" };
  assert.equal(lineLabel(fast), "PLA Fast");
  assert.equal(matchesSearchTerms("Ingeo", [lineSearchAliases(fast)]), true);
});

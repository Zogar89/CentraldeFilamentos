import json
from pathlib import Path

import pytest

import centraldefilamentos.build_data as build_data
from centraldefilamentos.cache_grilon3_metadata import build_grilon3_metadata_cache, download_grilon3_images, load_metadata_cache
from centraldefilamentos.build_data import (
    build_filamentos3d_enrichments,
    build_grilon3_enrichments,
    build_payload,
    collect_raw_items,
    evaluate_build_quality,
    fetch_grilon3_catalog_products,
    load_grilon3_metadata,
    load_filamentos3d_metadata,
    write_build_logs,
    write_payload,
)
from centraldefilamentos.connectors.grilon3_catalog import CatalogProduct
from centraldefilamentos.connectors.google_sheet import parse_sheet_csv
from centraldefilamentos.color_registry import ColorCandidate, ColorRegistry, load_color_registry
from centraldefilamentos.color_estimates import ColorEstimate
from centraldefilamentos.models import RawStockItem
from centraldefilamentos.providers import MANUFACTURERS, SOURCES
from centraldefilamentos.source_freshness import apply_source_freshness
from centraldefilamentos.thumbnails import apply_thumbnails_to_stock, thumbnail_url_for
from centraldefilamentos.update_filamentos3d_images import apply_filamentos3d_images


def raw(
    source_id: str,
    provider_name: str,
    provider_zone: str,
    name: str,
    stock_quantity: int | None,
    brand_hint: str = "",
) -> RawStockItem:
    source = SOURCES[source_id]
    return RawStockItem(
        source_id=source_id,
        provider_name=provider_name,
        provider_zone=provider_zone,
        provider_url=source.homepage_url,
        original_name=name,
        stock_quantity=stock_quantity,
        source_url=source.source_url,
        brand_hint=brand_hint,
        updated_at="2026-05-12T12:00:00-03:00",
    )


def test_build_payload_groups_products_and_keeps_unknown_stock_visible(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    payload = build_payload(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                "GRILON3 PLA Negro 1kg 1.75mm",
                4,
                brand_hint="Grilon3",
            ),
            raw(
                "mundoinsumos",
                "MundoInsumos",
                "Zona Norte",
                "GRILON3 PLA 02_G1_NEGRO 1.75 MM X 1 KG",
                0,
                brand_hint="Grilon3",
            ),
            raw(
                "grupo_senz",
                "Grupo Senz",
                "Zona Oeste",
                "3N3 PLA+ Rojo 1kg 1.75mm",
                None,
            ),
        ],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
        enrichments={
            "pla-negro-175-1000-grilon3": {
                "manufacturer_product_url": "https://grilon3.com.ar/producto/catalog-product/",
                "image_url": "assets/grilon3/catalog-product.jpg",
                "image_source": "manufacturer",
                "pantone": "Pantone 179",
            }
        },
    )

    assert payload["generated_at"] == "2026-05-12T13:00:00-03:00"
    assert len(payload["products"]) == 2
    assert payload["products"][0]["id"] == "pla-negro-175-1000-grilon3"
    assert payload["products"][0]["manufacturer_product_url"] == "https://grilon3.com.ar/producto/catalog-product/"
    assert payload["products"][0]["image_url"] == "assets/grilon3/catalog-product.jpg"
    assert payload["products"][0]["thumbnail_url"] == "assets/thumbs/grilon3/catalog-product.webp"
    assert payload["products"][0]["pantone"] == "Pantone 179"
    assert payload["products"][0]["pantone_hex"] == "#E03C31"
    assert payload["products"][0]["material_finish"] == "satin"
    assert payload["products"][0]["material_swatch_url"] == ""
    assert [offer["provider_name"] for offer in payload["products"][0]["offers"]] == [
        "MundoInsumos",
        "Filamentos3D",
    ]
    assert payload["products"][0]["offers"][0]["stock_status"] == "out_of_stock"
    assert payload["products"][1]["offers"][0]["stock_status"] == "unknown"


@pytest.mark.parametrize("color_source", ["pantone", "estimated"])
def test_build_payload_reuses_existing_swatches_without_rendering(tmp_path, monkeypatch, color_source):
    from dataclasses import replace
    from centraldefilamentos.material_swatches import estimated_material_swatch_url, material_swatch_url

    product_id = "pla-negro-175-1000-grilon3"
    item = raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Negro 1kg 1.75mm", 4, "Grilon3")
    estimate = ColorEstimate("#121820", "low", (0.2, 0.49), "name_only", "satin", "Nombre Negro.", "Color estimado.")
    is_pantone = color_source == "pantone"
    swatch_url = material_swatch_url("Pantone 179", "satin") if is_pantone else estimated_material_swatch_url(product_id, "satin")
    swatch_path = tmp_path / "public" / swatch_url
    swatch_path.parent.mkdir(parents=True)
    swatch_path.write_bytes(b"existing-swatch")
    timestamp = swatch_path.stat().st_mtime_ns
    monkeypatch.chdir(tmp_path)

    def forbid_render(*args, **kwargs):
        raise AssertionError("A stock capture must not render images")

    monkeypatch.setattr("centraldefilamentos.material_swatches.render_material_swatch", forbid_render)
    options = {
        "enrichments": {product_id: {"pantone": "Pantone 179"}} if is_pantone else {},
        "color_estimates": {product_id: estimate},
    }
    first = build_payload([item], **options)["products"][0]
    second = build_payload([replace(item, stock_quantity=9)], **options)["products"][0]

    assert first["material_swatch_url"] == second["material_swatch_url"] == swatch_url
    assert second["offers"][0]["stock_quantity"] == 9
    assert swatch_path.read_bytes() == b"existing-swatch"
    assert swatch_path.stat().st_mtime_ns == timestamp
    swatch_path.unlink()
    assert build_payload([item], **options)["products"][0]["material_swatch_url"] == ""
    assert not swatch_path.exists()


def test_build_payload_adds_estimated_color_only_without_pantone():
    product_id = "pla-negro-175-1000-grilon3"
    image_url = "assets/thumbs/grilon3/abs-negro-350x350-1ca3d6b8.webp"
    estimate = ColorEstimate(
        "#121820",
        "high",
        (0.8, 1.0),
        "image_and_name",
        "satin",
        "Imagen local y nombre Negro.",
        "Color estimado.",
    )

    payload = build_payload(
        [raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Negro 1kg 1.75mm", 4, "Grilon3")],
        generated_at="2026-05-12T13:00:00-03:00",
        enrichments={product_id: {"image_url": image_url}},
        color_estimates={product_id: estimate},
    )

    product = payload["products"][0]
    assert product["pantone_hex"] == ""
    assert product["estimated_color_hex"] == "#121820"
    assert product["estimated_color_confidence_band"] == "high"
    assert product["estimated_color_confidence_interval"] == [0.8, 1.0]
    assert product["estimated_color_source"] == "image_and_name"
    assert product["material_finish"] == "satin"


def test_build_payload_omits_estimated_color_when_pantone_exists():
    product_id = "pla-negro-175-1000-grilon3"
    estimate = ColorEstimate(
        "#FFFFFF", "low", (0.2, 0.49), "name_only", "satin", "Nombre.", "Color estimado."
    )

    payload = build_payload(
        [raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Negro 1kg 1.75mm", 4, "Grilon3")],
        generated_at="2026-05-12T13:00:00-03:00",
        enrichments={product_id: {"pantone": "Pantone 179"}},
        color_estimates={product_id: estimate},
    )

    product = payload["products"][0]
    assert product["pantone_hex"] == "#E03C31"
    assert not any(key.startswith("estimated_color_") for key in product)


def test_build_payload_orders_sources_north_west_south_and_counts_carretes():
    payload = build_payload(
        [
            raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Negro 1kg 1.75mm", 4, "Grilon3"),
            raw("mundoinsumos", "MundoInsumos", "Zona Norte", "GRILON3 PLA Blanco 1kg 1.75mm", 2, "Grilon3"),
            raw("grupo_senz", "Grupo Senz", "Zona Oeste", "3N3 PLA Rojo 1kg 1.75mm", None),
        ],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
    )

    assert [source["id"] for source in payload["sources"]] == ["mundoinsumos", "grupo_senz", "filamentos3d"]
    stats_by_id = {source["id"]: source["stats"] for source in payload["sources"]}
    assert stats_by_id["mundoinsumos"]["total_stock_units"] == 2
    assert stats_by_id["grupo_senz"]["total_stock_units"] == 0
    assert stats_by_id["filamentos3d"]["total_stock_units"] == 4
    assert stats_by_id["grupo_senz"]["product_count"] == 1


def test_grilon3_lines_match_cached_manufacturer_codes():
    metadata = load_grilon3_metadata()
    for product_id, expected in build_data.GRILON3_PLA_LINES.items():
        assert metadata[product_id]["sku"] == expected["sku"]
        assert metadata[product_id]["ean"] == expected["ean"]


def test_verified_hyper_aliases_preserve_identity_and_provider_totals():
    rows = [
        raw("grupo_senz", "Grupo Senz", "Zona Oeste", f"GRILON3 PLA {line} BLANCO 1.75 MM X 1 KG", stock)
        for line, stock in [("850", 3), ("PRO HYPER", 42), ("HYPER", 42)]
    ]
    rows.append(raw("mundoinsumos", "MundoInsumos", "Zona Norte", "GRILON3 PLA PRO HYPER 01_BLANCO 1.75 MM X 1 KG", 67))
    payload = build_payload(rows, enrichments=build_grilon3_enrichments(rows, {}), generated_at="2026-12-21")
    product, = payload["products"]
    assert product["id"] == "pla-pla-850-blanco-175-1000-grilon3"
    assert product["display_name"] == "PLA Hyper Blanco Grilon3 1 kg 1.75 mm"
    assert product["ean"] == "7798049653372"
    assert sorted(o["stock_quantity"] for o in product["offers"]) == [42, 67]
    stats = next(s["stats"] for s in payload["sources"] if s["id"] == "grupo_senz")
    assert (stats["total_stock_units"], stats["total_stock_kg"], stats["product_count"]) == (42, 42, 1)


def test_build_payload_deduplicates_repeated_provider_rows():
    item = raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Negro 1kg 1.75mm", 4, "Grilon3")

    payload = build_payload(
        [item, item],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
    )

    assert len(payload["products"][0]["offers"]) == 1


def test_build_payload_deduplicates_provider_alias_rows_after_normalization():
    payload = build_payload(
        [
            raw("grupo_senz", "Grupo Senz", "Zona Oeste", "GRILON3 BOUTIQUE PERLA CÁLIDO 1.75 MM X 1 KG", 19, "Grilon3"),
            raw("grupo_senz", "Grupo Senz", "Zona Oeste", "GRILON3 BOUTIQUE PERLA  CALIDO 1.75 MM X 1 KG", 0, "Grilon3"),
        ],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
    )

    assert len(payload["products"][0]["offers"]) == 1
    assert payload["products"][0]["offers"][0]["stock_quantity"] == 19


def test_build_payload_rejects_repeated_provider_inside_product_card():
    with pytest.raises(ValueError, match="repeated provider offers"):
        build_payload(
            [
                raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Negro 1kg 1.75mm", 4, "Grilon3"),
                raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA NEGRO 1.75 MM X KG", 2, "Grilon3"),
            ],
            sources=SOURCES,
            manufacturers=MANUFACTURERS,
            generated_at="2026-05-12T13:00:00-03:00",
        )


@pytest.mark.parametrize("section_in_code", [True, False])
def test_build_payload_uses_only_mundoinsumos_filament_sections(section_in_code):
    section_row = "{},,,," if section_in_code else ",{},,,"
    csv_text = "\n".join(
        [
            "Código,Descripción,Código,STOCK REAL,PEDIDO",
            "SKU Fábrica,Grilon3,EAN13,,",
            section_row.format("  ACCESORIOS "),
            "VASO600,VASO METALICO 600 CC,,15,",
            "VASO1000,VASO METALICO 1000 CC,,21,",
            section_row.format("GAMA PLA"),
            "M10ING175CJ,GRILON3 PLA NEGRO 1.75 MM X 1 KG,,,",
            section_row.format('"PEGAMENTO CIANOCRILATO ""PEGALO"""'),
            "PEGA10,10 GRMS,,,",
            "PEGA20,20 GRMS,,,",
            "PEGA100,100 GRMS,,,",
            section_row.format("GAMA ABS"),
            "M10IRJ175CJ,GRILON3 ABS ROJO 1.75 MM X 1 KG,,5,",
        ]
    )
    source = SOURCES["mundoinsumos"]
    timestamp = "2026-11-28T02:00:00-03:00"
    items = parse_sheet_csv(csv_text, source, updated_at=timestamp)
    payload = build_payload(items, sources={source.id: source}, generated_at=timestamp)

    assert [(item.original_name, item.stock_quantity) for item in items] == [
        ("GRILON3 PLA NEGRO 1.75 MM X 1 KG", None),
        ("GRILON3 ABS ROJO 1.75 MM X 1 KG", 5),
    ]
    assert len(payload["products"]) == 2
    assert payload["sources"][0]["stats"]["total_stock_units"] == 5


def test_build_payload_preserves_mundoinsumos_cardboard_edition_csv_rows():
    csv_text = "\n".join(
        [
            "Código,Descripción,Código,STOCK REAL,PEDIDO",
            "SKU Fábrica,Grilon3,EAN13,,",
            "GAMA PLA+ 3NMAX 1 KG.,,,,",
            "M81IBL175CJ,3NMAX PLA+ 01_BLANCO 1.75 MM X 1 KG,7798049654843,0,",
            "M81ING175CJ,3NMAX PLA+ 02_NEGRO 1.75 MM X 1 KG,7798049654850,0,",
            "GAMA PLA+ 3NMAX SE 750 GR.,,,,",
            "M81IBL175CE,3NMAX CE PLA+  1.75\u00a0MM\u00a0X\u00a01\u00a0KG CARBOARD EDITION BLANCO,,183,",
            "M81ING175CE,3NMAX CE PLA+  1.75\u00a0MM\u00a0X\u00a01\u00a0KG CARBOARD EDITION  NEGRO,,59,",
        ]
    )
    source = SOURCES["mundoinsumos"]
    items = parse_sheet_csv(csv_text, source, updated_at="2026-10-20T12:00:00-03:00")

    assert [item.stock_quantity for item in items] == [0, 0, 183, 59]
    payload = build_payload(
        items,
        sources={source.id: source},
        generated_at="2026-10-20T12:00:00-03:00",
    )
    products = {product["id"]: product for product in payload["products"]}
    expected_quantities = {
        "pla-plaplus-blanco-175-1000-3n3": 0,
        "pla-plaplus-negro-175-1000-3n3": 0,
        "pla-plaplus-cardboard-edition-blanco-175-1000-3n3": 183,
        "pla-plaplus-cardboard-edition-negro-175-1000-3n3": 59,
    }

    assert set(products) == set(expected_quantities)
    for product_id, quantity in expected_quantities.items():
        product = products[product_id]
        assert product["weight_g"] == 1000
        assert len(product["offers"]) == 1
        offer = product["offers"][0]
        assert offer["source_id"] == "mundoinsumos"
        assert offer["stock_quantity"] == quantity
        assert offer["stock_status"] == ("in_stock" if quantity else "out_of_stock")
    stats = payload["sources"][0]["stats"]
    assert stats["product_count"] == 4
    assert stats["total_stock_units"] == 242


def test_build_payload_keeps_distinct_unknown_supplier_colors_provisional_before_grouping():
    registry = ColorRegistry.empty()

    payload = build_payload(
        [
            raw("grupo_senz", "Grupo Senz", "Zona Oeste", "3N3 SILK CASCADA 1.75 MM X 1 KG", 2, "3N3"),
            raw("grupo_senz", "Grupo Senz", "Zona Oeste", "3N3 SILK ZIRCONIA 1.75 MM X 1 KG", 3, "3N3"),
        ],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-08-03T14:11:26-03:00",
        color_registry=registry,
    )

    products_by_color = {product["color"]: product for product in payload["products"]}

    assert set(products_by_color) == {"Cascada", "Zirconia"}
    assert {product["id"] for product in products_by_color.values()} == {
        "pla-pla-silk-cascada-175-1000-3n3",
        "pla-pla-silk-zirconia-175-1000-3n3",
    }
    assert all(product["color_review_status"] == "provisional" for product in products_by_color.values())
    assert all(len(product["offers"]) == 1 for product in products_by_color.values())
    assert set(registry.candidates) == {
        "grupo_senz|3n3|pla-silk|cascada",
        "grupo_senz|3n3|pla-silk|zirconia",
    }


def test_build_payload_keeps_known_color_out_of_provisional_registry():
    registry = ColorRegistry.empty()

    payload = build_payload(
        [raw("grupo_senz", "Grupo Senz", "Zona Oeste", "3N3 SILK PAPAYA 1.75 MM X 1 KG", 2, "3N3")],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-08-03T14:11:26-03:00",
        color_registry=registry,
    )

    assert payload["products"][0]["id"] == "pla-pla-silk-papaya-175-1000-3n3"
    assert "color_review_status" not in payload["products"][0]
    assert registry.candidates == {}


@pytest.mark.parametrize("color", ["Malaquita Verde", "Plata", "Aluminio", "Cobre", "Papaya", "Rojo"])
def test_build_payload_includes_3n3_silk_colors_with_reviewed_photos_or_explicit_fallback(color):
    from centraldefilamentos.color_estimates import load_color_estimates

    registry = ColorRegistry.empty()
    items = [raw("mundoinsumos", "MundoInsumos", "Zona Norte", f"3N3 SILK {color} 1,75MM X 1 KG", 2, "3N3")]
    payload = build_payload(
        items,
        generated_at="2026-10-16T12:00:00-03:00",
        enrichments=build_filamentos3d_enrichments(items),
        color_estimates=load_color_estimates(),
        color_registry=registry,
    )
    product = payload["products"][0]

    assert product["color"] == color
    assert product["material_finish"] == "silk"
    assert product["estimated_color_hex"].startswith("#")
    if color == "Plata":
        assert product["estimated_color_source"] == "name_only"
        assert product["estimated_color_confidence_band"] == "low"
        assert not product["image_url"]
        assert "sin foto ni Pantone verificados" in product["estimated_color_warning"]
    else:
        assert product["estimated_color_source"] == "image_and_name"
        assert product["estimated_color_confidence_band"] == "medium"
        assert product["image_url"].startswith("assets/reviewed/3n3-silk-")
        assert product["image_source"] == "provider"
        assert "sin Pantone verificado" in product["estimated_color_warning"]
    assert not product["pantone"]
    assert not product["pantone_hex"]
    assert "color_review_status" not in product
    assert registry.candidates == {}


def test_reviewed_3n3_metadata_preserves_base_and_ignores_unverified_photos(tmp_path):
    from centraldefilamentos.build_data import load_3n3_metadata

    base = tmp_path / "base.json"
    reviewed = tmp_path / "reviewed.json"
    base.write_text(json.dumps({
        "silk-plata": {"image_url": "assets/base-plata.jpg", "sku": "BASE-PLATA"},
        "silk-rojo": {"image_url": "assets/base-rojo.jpg", "sku": "BASE-ROJO"},
    }), encoding="utf-8")
    reviewed.write_text(json.dumps({
        "silk-plata": {"provider_product_url": "https://example.com/plata", "image_status": "not_found"},
        "silk-rojo": {"image_url": "assets/reviewed-rojo.webp", "provider_product_url": "https://example.com/rojo"},
    }), encoding="utf-8")

    metadata = load_3n3_metadata(base, reviewed)

    assert metadata["silk-plata"] == {"image_url": "assets/base-plata.jpg", "sku": "BASE-PLATA"}
    assert metadata["silk-rojo"]["image_url"] == "assets/reviewed-rojo.webp"
    assert metadata["silk-rojo"]["sku"] == "BASE-ROJO"
    assert metadata["silk-rojo"]["provider_product_url"] == "https://example.com/rojo"


def test_build_payload_keeps_colorless_pva_out_of_provisional_registry():
    registry = ColorRegistry.empty()

    payload = build_payload(
        [raw("grupo_senz", "Grupo Senz", "Zona Oeste", "3N3 PVA 1.75 MM X 1 KG", 2, "3N3")],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-08-03T14:11:26-03:00",
        color_registry=registry,
    )

    assert payload["products"][0]["color"] == "Sin color"
    assert "color_review_status" not in payload["products"][0]
    assert registry.candidates == {}


def test_build_payload_hides_pending_status_after_candidate_is_approved():
    key = "grupo_senz|3n3|pla-silk|cascada"
    registry = ColorRegistry(
        candidates={
            key: ColorCandidate(
                display_color="Cascada",
                status="approved",
                source_id="grupo_senz",
                brand="3N3",
                variant="PLA Silk",
                first_seen_at="2026-08-03T14:11:26-03:00",
                last_seen_at="2026-08-03T14:11:26-03:00",
                examples=("3N3 SILK CASCADA 1.75 MM X 1 KG",),
            )
        }
    )

    payload = build_payload(
        [raw("grupo_senz", "Grupo Senz", "Zona Oeste", "3N3 SILK CASCADA 1.75 MM X 1 KG", 2, "3N3")],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-08-03T15:11:26-03:00",
        color_registry=registry,
    )

    assert payload["products"][0]["id"] == "pla-pla-silk-cascada-175-1000-3n3"
    assert "color_review_status" not in payload["products"][0]


def test_build_payload_adds_catalog_products_without_provider_stock():
    payload = build_payload(
        [],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
        catalog_products={
            "pla-blanco-285-1000-grilon3": CatalogProduct(
                product_id="pla-blanco-285-1000-grilon3",
                title="PLA Blanco Grilon3 1 kg 2.85 mm",
                product_url="https://grilon3.com.ar/producto/pla-blanco-285/",
                image_url="",
            )
        },
    )

    product = payload["products"][0]
    assert product["id"] == "pla-blanco-285-1000-grilon3"
    assert product["diameter_mm"] == 2.85
    assert product["offers"] == []
    assert product["manufacturer_product_url"] == "https://grilon3.com.ar/producto/pla-blanco-285/"


def test_build_payload_serializes_pla_subranges_without_changing_product_ids():
    payload = build_payload(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                "GRILON3 ASTRA DARK 1.75 MM X 1 KG",
                4,
                brand_hint="Grilon3",
            ),
            raw(
                "mundoinsumos",
                "MundoInsumos",
                "Zona Norte",
                "GRILON3 PLA NEGRO 1.75 MM X 1 KG",
                2,
                brand_hint="Grilon3",
            ),
            raw(
                "grupo_senz",
                "Grupo Senz",
                "Zona Oeste",
                "GRILON3 PETG CLEAR AZUL 1.75 MM X 1 KG",
                None,
                brand_hint="Grilon3",
            ),
        ],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
    )

    products = {product["id"]: product for product in payload["products"]}

    assert products["pla-pla-astra-dark-175-1000-grilon3"]["subrange"] == "Astra"
    assert products["pla-pla-astra-dark-175-1000-grilon3"]["finish"] == "Glitter"
    assert products["pla-negro-175-1000-grilon3"]["subrange"] == "PLA Fast"
    assert products["pla-negro-175-1000-grilon3"]["finish"] == ""
    assert products["petg-petg-clear-clear-azul-175-1000-grilon3"]["subrange"] == ""
    assert products["petg-petg-clear-clear-azul-175-1000-grilon3"]["finish"] == ""
    assert all(
        isinstance(product["subrange"], str) and isinstance(product["finish"], str)
        for product in payload["products"]
    )


def test_build_payload_serializes_subrange_for_catalog_only_official_pla():
    payload = build_payload(
        [],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
        catalog_products={
            "pla-pla-astra-dark-285-1000-grilon3": CatalogProduct(
                product_id="pla-pla-astra-dark-285-1000-grilon3",
                title="GRILON3 ASTRA DARK 2.85 MM X 1 KG",
                product_url="https://grilon3.com.ar/producto/astra-dark-285/",
                image_url="assets/grilon3/astra-dark-285.jpg",
            )
        },
    )

    product = payload["products"][0]

    assert product["id"] == "pla-pla-astra-dark-285-1000-grilon3"
    assert product["subrange"] == "Astra"
    assert product["finish"] == "Glitter"
    assert product["offers"] == []


def test_build_payload_does_not_add_catalog_products_without_285_diameter():
    payload = build_payload(
        [],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
        catalog_products={
            "pla-negro-175-1000-grilon3": CatalogProduct(
                product_id="pla-negro-175-1000-grilon3",
                title="PLA Negro Grilon3 1 kg 1.75 mm",
                product_url="https://grilon3.com.ar/producto/pla-negro/",
                image_url="",
            ),
            "abs-negro-285-unknown-grilon3": CatalogProduct(
                product_id="abs-negro-285-unknown-grilon3",
                title="ABS Negro 2.85 Grilon3",
                product_url="https://grilon3.com.ar/producto/abs-negro-285/",
                image_url="",
            ),
        },
    )

    assert payload["products"] == []


def test_build_payload_marks_partial_source_errors():
    payload = build_payload(
        [],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
        source_errors={"grupo_senz": "CSV export returned 403"},
    )

    source_by_id = {source["id"]: source for source in payload["sources"]}
    assert source_by_id["grupo_senz"]["status"] == "error"
    assert source_by_id["grupo_senz"]["last_success_at"] == ""
    assert source_by_id["grupo_senz"]["last_attempt_at"] == "2026-05-12T13:00:00-03:00"
    assert source_by_id["grupo_senz"]["error_message"] == "CSV export returned 403"


def test_collect_raw_items_keeps_fetching_when_one_source_fails(monkeypatch):
    def fake_fetch(source, updated_at):
        if source.id == "grupo_senz":
            raise RuntimeError("boom")
        return [
            RawStockItem(
                source_id=source.id,
                provider_name=source.name,
                provider_zone=source.zone,
                provider_url=source.homepage_url,
                original_name=f"{source.name} PLA Negro 1kg",
                stock_quantity=1,
                source_url=source.source_url,
                updated_at=updated_at,
            )
        ]

    monkeypatch.setattr("centraldefilamentos.build_data._fetch_source_items", fake_fetch)

    items, errors = collect_raw_items(sources=SOURCES, updated_at="2026-05-12T13:00:00-03:00")

    assert [item.source_id for item in items] == ["filamentos3d", "mundoinsumos"]
    assert errors == {"grupo_senz": "boom"}


def test_collect_raw_items_retries_transient_source_failures(monkeypatch):
    attempts = {"mundoinsumos": 0}

    def fake_fetch(source, updated_at):
        if source.id == "mundoinsumos":
            attempts[source.id] += 1
            if attempts[source.id] == 1:
                raise RuntimeError("temporary timeout")
        return [
            RawStockItem(
                source_id=source.id,
                provider_name=source.name,
                provider_zone=source.zone,
                provider_url=source.homepage_url,
                original_name=f"{source.name} PLA Negro 1kg",
                stock_quantity=1,
                source_url=source.source_url,
                updated_at=updated_at,
            )
        ]

    monkeypatch.setattr("centraldefilamentos.build_data._fetch_source_items", fake_fetch)

    items, errors = collect_raw_items(sources={"mundoinsumos": SOURCES["mundoinsumos"]}, updated_at="2026-05-12T13:00:00-03:00", retry_attempts=2)

    assert [item.source_id for item in items] == ["mundoinsumos"]
    assert attempts == {"mundoinsumos": 2}
    assert errors == {}


def test_evaluate_build_quality_blocks_source_errors():
    current = build_payload(
        [
            raw("mundoinsumos", "MundoInsumos", "Zona Norte", "GRILON3 PLA Negro 1kg", 10, brand_hint="Grilon3"),
            raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Rojo 1kg", 20, brand_hint="Grilon3"),
        ],
        generated_at="2026-05-15T12:00:00-03:00",
        source_errors={"grupo_senz": "CSV export returned 403"},
    )
    previous = build_payload(
        [
            raw("mundoinsumos", "MundoInsumos", "Zona Norte", "GRILON3 PLA Negro 1kg", 10, brand_hint="Grilon3"),
            raw("grupo_senz", "Grupo Senz", "Zona Oeste", "GRILON3 PLA Azul 1kg", 30, brand_hint="Grilon3"),
            raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Rojo 1kg", 20, brand_hint="Grilon3"),
        ],
        generated_at="2026-05-15T09:00:00-03:00",
    )

    report = evaluate_build_quality(current, previous, {"grupo_senz": "CSV export returned 403"})

    assert report["should_publish"] is False
    assert report["status"] == "blocked"
    assert report["last_good_sources"]["grupo_senz"]["total_stock_units"] == 30
    assert report["last_good_sources"]["grupo_senz"]["generated_at"] == "2026-05-15T09:00:00-03:00"
    assert any(event["code"] == "source_error" for event in report["technical_events"])
    assert any("Grupo Senz" in event["message"] and "ultimo dato bueno" in event["message"] for event in report["business_events"])


def test_evaluate_build_quality_blocks_invalid_payload_schema():
    report = evaluate_build_quality(
        {"generated_at": "2026-05-15T12:00:00-03:00", "products": [{"id": "ok"}]},
        {"products": [{"id": "ok"}], "sources": []},
        {},
    )

    assert report["should_publish"] is False
    assert any(event["code"] == "schema_error" for event in report["technical_events"])
    assert any("estructura" in event["message"] for event in report["business_events"])


def test_evaluate_build_quality_blocks_suspicious_provider_stock_drop():
    current = {
        "generated_at": "2026-05-15T12:00:00-03:00",
        "products": [{"id": f"product-{index}"} for index in range(100)],
        "sources": [
            {"id": "mundoinsumos", "name": "MundoInsumos", "status": "ok", "stats": {"total_stock_units": 120, "product_count": 100}},
        ],
    }
    previous = {
        "generated_at": "2026-05-15T09:00:00-03:00",
        "products": [{"id": f"product-{index}"} for index in range(100)],
        "sources": [
            {"id": "mundoinsumos", "name": "MundoInsumos", "status": "ok", "stats": {"total_stock_units": 1000, "product_count": 100}},
        ],
    }

    report = evaluate_build_quality(current, previous, {})

    assert report["should_publish"] is False
    assert any(event["code"] == "provider_stock_drop" and event["source_id"] == "mundoinsumos" for event in report["technical_events"])
    assert any("MundoInsumos" in event["message"] for event in report["business_events"])


def test_write_build_logs_splits_business_and_technical_logs(tmp_path):
    report = {
        "generated_at": "2026-05-15T12:00:00-03:00",
        "status": "blocked",
        "should_publish": False,
        "summary": "Publicacion bloqueada por datos sospechosos.",
        "business_events": [
            {"level": "error", "code": "source_error", "message": "Grupo Senz no respondio."},
        ],
        "technical_events": [
            {"level": "error", "code": "source_error", "source_id": "grupo_senz", "message": "CSV export returned 403"},
        ],
        "last_good_sources": {
            "grupo_senz": {"name": "Grupo Senz", "generated_at": "2026-05-15T09:00:00-03:00", "total_stock_units": 11785},
        },
        "metrics": {"current": {"product_count": 0}, "previous": {"product_count": 346}},
        "checks": [{"name": "source_errors", "status": "failed"}],
    }
    business_path = tmp_path / "business.json"
    technical_path = tmp_path / "technical.json"

    write_build_logs(report, business_path, technical_path)

    business = json.loads(business_path.read_text(encoding="utf-8"))
    technical = json.loads(technical_path.read_text(encoding="utf-8"))
    assert business == {
        "generated_at": "2026-05-15T12:00:00-03:00",
        "status": "blocked",
        "should_publish": False,
        "summary": "Publicacion bloqueada por datos sospechosos.",
        "events": [{"level": "error", "code": "source_error", "message": "Grupo Senz no respondio."}],
        "last_good_sources": {
            "grupo_senz": {"name": "Grupo Senz", "generated_at": "2026-05-15T09:00:00-03:00", "total_stock_units": 11785},
        },
    }
    assert technical["events"][0]["source_id"] == "grupo_senz"
    assert technical["last_good_sources"]["grupo_senz"]["name"] == "Grupo Senz"
    assert technical["checks"] == [{"name": "source_errors", "status": "failed"}]


def test_evaluate_build_quality_logs_enrichment_warnings_without_blocking():
    payload = build_payload(
        [raw("mundoinsumos", "MundoInsumos", "Zona Norte", "GRILON3 PLA Negro 1kg", 10, brand_hint="Grilon3")],
        generated_at="2026-05-15T12:00:00-03:00",
    )

    report = evaluate_build_quality(payload, {}, {}, enrichment_errors={"grilon3_catalog": "read timeout"})

    assert report["should_publish"] is True
    assert any(event["code"] == "enrichment_error" for event in report["technical_events"])
    assert any("imagenes" in event["message"] for event in report["business_events"])


def test_evaluate_build_quality_warns_for_provisional_colors_without_blocking():
    payload = build_payload(
        [raw("mundoinsumos", "MundoInsumos", "Zona Norte", "GRILON3 PLA Negro 1kg", 10, brand_hint="Grilon3")],
        generated_at="2026-08-03T14:11:26-03:00",
    )

    report = evaluate_build_quality(
        payload,
        provisional_color_keys=[
            "grupo_senz|3n3|pla-silk|zirconia",
            "grupo_senz|3n3|pla-silk|cascada",
        ],
    )

    technical_event = next(event for event in report["technical_events"] if event["code"] == "provisional_colors")
    business_event = next(event for event in report["business_events"] if event["code"] == "provisional_colors")

    assert report["should_publish"] is True
    assert technical_event["level"] == "warning"
    assert technical_event["candidate_keys"] == [
        "grupo_senz|3n3|pla-silk|cascada",
        "grupo_senz|3n3|pla-silk|zirconia",
    ]
    assert business_event["level"] == "warning"
    assert "pendientes de normalizar" in business_event["message"]


def test_only_publishable_build_writes_color_registry(tmp_path):
    registry = ColorRegistry(
        candidates={
            "grupo_senz|3n3|pla-silk|cascada": ColorCandidate(
                display_color="Cascada",
                status="provisional",
                source_id="grupo_senz",
                brand="3N3",
                variant="PLA Silk",
                first_seen_at="2026-08-03T14:11:26-03:00",
                last_seen_at="2026-08-03T14:11:26-03:00",
                examples=("3N3 SILK CASCADA 1.75 MM X 1 KG",),
            )
        }
    )
    path = tmp_path / "color_registry.json"

    assert build_data.write_color_registry_if_publishable({"should_publish": False}, registry, path) is False
    assert not path.exists()

    assert build_data.write_color_registry_if_publishable({"should_publish": True}, registry, path) is True
    assert load_color_registry(path).candidates == registry.candidates


def test_build_grilon3_enrichments_indexes_raw_grilon_products(monkeypatch):
    class CatalogProduct:
        product_url = "https://grilon3.com.ar/producto/pla-negro/"
        image_url = "https://grilon3.com.ar/wp-content/uploads/pla-negro.jpg"

    def fake_fetch_catalog(products_url):
        assert products_url == "https://grilon3.com.ar/productos/"
        return {"pla-negro-175-1000-grilon3": CatalogProduct()}

    monkeypatch.setattr("centraldefilamentos.connectors.grilon3_catalog.fetch_grilon3_catalog", fake_fetch_catalog)

    enrichments = build_grilon3_enrichments(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                "GRILON3 PLA Negro 1kg 1.75mm",
                4,
                brand_hint="Grilon3",
            )
        ]
    )

    assert enrichments["pla-negro-175-1000-grilon3"]["manufacturer_product_url"] == "https://grilon3.com.ar/producto/pla-negro/"


def test_build_filamentos3d_enrichments_uses_provider_images_for_3n3_only(monkeypatch):
    monkeypatch.setattr(
        "centraldefilamentos.build_data.load_3n3_metadata",
        lambda: {
            "pla-negro-175-1000-3n3": {
                "provider_product_url": "https://filamentos3d.com.ar/3n3-negro.html",
                "image_url": "assets/filamentos3d/3n3-negro.jpg",
                "sku": "F3D-PLA-NEGRO",
            },
            "pla-negro-175-1000-grilon3": {
                "provider_product_url": "https://filamentos3d.com.ar/grilon-negro.html",
                "image_url": "assets/filamentos3d/grilon-negro.jpg",
            },
        },
    )

    enrichments = build_filamentos3d_enrichments(
        [
            raw("filamentos3d", "Filamentos3D", "Zona Sur", "3N3 Box PLA 1.75mm NEGRO x1KG", 4),
            raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Negro 1kg 1.75mm", 4, "Grilon3"),
        ]
    )

    assert enrichments == {
        "pla-negro-175-1000-3n3": {
            "image_url": "assets/filamentos3d/3n3-negro.jpg",
            "image_source": "provider",
            "sku": "F3D-PLA-NEGRO",
        }
    }


def test_build_payload_can_render_3n3_provider_image_without_official_link(monkeypatch):
    monkeypatch.setattr(
        "centraldefilamentos.build_data.load_3n3_metadata",
        lambda: {
            "pla-negro-175-1000-3n3": {
                "provider_product_url": "https://filamentos3d.com.ar/3n3-negro.html",
                "image_url": "assets/filamentos3d/3n3-negro.jpg",
            }
        },
    )

    payload = build_payload(
        [
            raw("filamentos3d", "Filamentos3D", "Zona Sur", "3N3 Box PLA 1.75mm NEGRO x1KG", 4),
        ],
        sources=SOURCES,
        manufacturers=MANUFACTURERS,
        generated_at="2026-05-12T13:00:00-03:00",
        enrichments=build_filamentos3d_enrichments(
            [raw("filamentos3d", "Filamentos3D", "Zona Sur", "3N3 Box PLA 1.75mm NEGRO x1KG", 4)]
        ),
    )

    product = payload["products"][0]
    assert product["image_url"] == "assets/filamentos3d/3n3-negro.jpg"
    assert product["thumbnail_url"] == "assets/thumbs/filamentos3d/3n3-negro.webp"
    assert product["image_source"] == "provider"
    assert product["manufacturer_product_url"] == ""


def test_load_filamentos3d_metadata_reads_provider_cache(tmp_path):
    cache = tmp_path / "filamentos3d_metadata.json"
    cache.write_text(
        '{"pla-negro-175-1000-3n3": {"provider_product_url": "https://filamentos3d.com.ar/3n3-negro.html", "image_url": "assets/filamentos3d/3n3-negro.jpg", "sku": "F3D-PLA-NEGRO"}, "empty": {}}',
        encoding="utf-8",
    )

    assert load_filamentos3d_metadata(cache) == {
        "pla-negro-175-1000-3n3": {
            "provider_product_url": "https://filamentos3d.com.ar/3n3-negro.html",
            "image_url": "assets/filamentos3d/3n3-negro.jpg",
            "sku": "F3D-PLA-NEGRO",
        }
    }


def test_apply_filamentos3d_images_updates_existing_public_payload_without_stock_refresh(tmp_path):
    stock = tmp_path / "stock.json"
    metadata = tmp_path / "filamentos3d_metadata.json"
    stock.write_text(
        json.dumps(
            {
                "products": [
                    {
                        "id": "pla-negro-175-1000-3n3",
                        "brand": "3N3",
                        "image_url": "",
                        "image_source": "",
                        "sku": "",
                        "offers": [{"stock_quantity": 7}],
                    },
                    {
                        "id": "pla-negro-175-1000-grilon3",
                        "brand": "Grilon3",
                        "image_url": "",
                        "image_source": "",
                        "offers": [{"stock_quantity": 9}],
                    },
                    {
                        "id": "pla-bronce-175-1000-3n3",
                        "brand": "3N3",
                        "image_url": "assets/filamentos3d/old-placeholder.jpg",
                        "image_source": "provider",
                        "offers": [{"stock_quantity": 2}],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    metadata.write_text(
        json.dumps(
            {
                "pla-negro-175-1000-3n3": {
                    "image_url": "assets/filamentos3d/3n3-negro.jpg",
                    "sku": "F3D-PLA-NEGRO",
                }
            }
        ),
        encoding="utf-8",
    )

    updated_count = apply_filamentos3d_images(stock, metadata)

    payload = json.loads(stock.read_text(encoding="utf-8"))
    assert updated_count == 2
    assert payload["products"][0]["image_url"] == "assets/filamentos3d/3n3-negro.jpg"
    assert payload["products"][0]["thumbnail_url"] == ""
    assert payload["products"][0]["image_source"] == "provider"
    assert payload["products"][0]["sku"] == "F3D-PLA-NEGRO"
    assert payload["products"][0]["offers"][0]["stock_quantity"] == 7
    assert payload["products"][1]["image_url"] == ""
    assert payload["products"][2]["image_url"] == ""
    assert payload["products"][2]["thumbnail_url"] == ""
    assert payload["products"][2]["image_source"] == ""
    assert payload["products"][2]["offers"][0]["stock_quantity"] == 2


def test_thumbnail_url_for_maps_local_assets_to_webp_thumb_path():
    assert thumbnail_url_for("assets/grilon3/pla-negro.jpg") == "assets/thumbs/grilon3/pla-negro.webp"
    assert thumbnail_url_for("assets/filamentos3d/3n3-negro.png") == "assets/thumbs/filamentos3d/3n3-negro.webp"
    assert thumbnail_url_for("https://example.com/image.jpg") == ""


def test_apply_thumbnails_to_stock_generates_webp_and_updates_payload(tmp_path):
    from PIL import Image

    public_dir = tmp_path / "public"
    asset = public_dir / "assets" / "grilon3" / "pla-negro.jpg"
    stock = public_dir / "data" / "stock.json"
    asset.parent.mkdir(parents=True)
    stock.parent.mkdir(parents=True)
    Image.new("RGB", (640, 480), color="#111111").save(asset)
    stock.write_text(
        json.dumps(
            {
                "products": [
                    {
                        "id": "pla-negro-175-1000-grilon3",
                        "image_url": "assets/grilon3/pla-negro.jpg",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    changes = apply_thumbnails_to_stock(stock, public_dir)

    payload = json.loads(stock.read_text(encoding="utf-8"))
    thumbnail = public_dir / "assets" / "thumbs" / "grilon3" / "pla-negro.webp"
    assert changes == 1
    assert payload["products"][0]["thumbnail_url"] == "assets/thumbs/grilon3/pla-negro.webp"
    assert thumbnail.exists()
    with Image.open(thumbnail) as image:
        assert image.width <= 160
        assert image.height <= 160


def test_build_grilon3_enrichments_uses_local_metadata_cache(monkeypatch):
    monkeypatch.setattr(
        "centraldefilamentos.build_data.load_grilon3_metadata",
        lambda: {"pla-negro-grilon3": {"pantone": "Pantone Black", "sku": "M09INE175CJ", "ean": "7798049653037"}},
    )

    enrichments = build_grilon3_enrichments(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                "GRILON3 PLA Negro 1kg 1.75mm",
                4,
                brand_hint="Grilon3",
            )
        ],
        catalog={},
    )

    assert enrichments["pla-negro-175-1000-grilon3"]["pantone"] == "Pantone Black"
    assert enrichments["pla-negro-175-1000-grilon3"]["sku"] == "M09INE175CJ"
    assert enrichments["pla-negro-175-1000-grilon3"]["ean"] == "7798049653037"


def test_285_spools_only_use_matching_diameter_metadata(monkeypatch):
    metadata = {
        "pla-negro-grilon3": {"sku": "NEGRO175", "ean": "7798049653037"},
        "pla-negro-unknown-1000-grilon3": {"sku": "UNKNOWN"},
        "pla-negro-285-1000-grilon3": {"manufacturer_product_url": "https://grilon3.com.ar/producto/pla-negro-285/"},
    }
    monkeypatch.setattr("centraldefilamentos.build_data.load_grilon3_metadata", lambda: metadata)
    item = raw("filamentos3d", "Filamentos3D", "Zona Sur", "GRILON3 PLA Negro 1kg 2.85mm", 4)
    key = "pla-negro-285-1000-grilon3"
    result = build_grilon3_enrichments([item], catalog={})[key]
    assert result["manufacturer_product_url"].endswith("negro-285/")
    assert not result["sku"] and not result["ean"]
    metadata[key]["sku"] = "NEGRO285"
    assert build_grilon3_enrichments([item], catalog={})[key]["sku"] == "NEGRO285"


def test_megafill_perla_frio_keeps_color_image_without_standard_spool_codes():
    item = raw("filamentos3d", "Filamentos3D", "Zona Sur", "MEGAFILL GRILON3 BOUTIQUE PERLA FRIO 1.75 MM X 4 KG", 2)
    payload = build_payload(
        [item],
        enrichments=build_grilon3_enrichments([item], catalog={}),
        color_estimates=build_data.load_color_estimates(),
    )
    product = payload["products"][0]
    assert product["id"] == "pla-pla-boutique-perla-frio-175-4000-grilon3"
    assert product["estimated_color_source"] == "image_and_name"
    assert product["sku"] != "M17IPE175CJ-1"


def test_build_grilon3_enrichments_prefers_presentation_specific_metadata(monkeypatch):
    monkeypatch.setattr(
        "centraldefilamentos.build_data.load_grilon3_metadata",
        lambda: {
            "pla-azul-grilon3": {
                "image_url": "assets/grilon3/megafill-large-roll.jpg",
                "sku": "SKU-LARGE",
            },
            "pla-azul-175-1000-grilon3": {
                "manufacturer_product_url": "https://grilon3.com.ar/producto/standard-roll/",
                "image_url": "assets/grilon3/standard-roll.jpg",
                "sku": "SKU-STANDARD",
            },
        },
    )

    enrichments = build_grilon3_enrichments(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                "GRILON3 PLA Azul 1kg 1.75mm",
                4,
                brand_hint="Grilon3",
            )
        ],
        catalog={},
    )

    enrichment = next(iter(enrichments.values()))
    assert enrichment["manufacturer_product_url"] == "https://grilon3.com.ar/producto/standard-roll/"
    assert enrichment["image_url"] == "assets/grilon3/standard-roll.jpg"
    assert enrichment["sku"] == "SKU-STANDARD"


def test_build_grilon3_enrichments_uses_unknown_diameter_metadata_before_legacy_megafill(monkeypatch):
    monkeypatch.setattr(
        "centraldefilamentos.build_data.load_grilon3_metadata",
        lambda: {
            "pla-azul-grilon3": {
                "image_url": "assets/grilon3/megafill-large-roll.jpg",
                "sku": "SKU-LARGE",
            },
            "pla-azul-unknown-1000-grilon3": {
                "manufacturer_product_url": "https://grilon3.com.ar/producto/standard-roll/",
                "image_url": "assets/grilon3/standard-roll.jpg",
                "sku": "SKU-STANDARD",
            },
        },
    )

    enrichments = build_grilon3_enrichments(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                "GRILON3 PLA Azul 1kg 1.75mm",
                4,
                brand_hint="Grilon3",
            )
        ],
        catalog={},
    )

    enrichment = next(iter(enrichments.values()))
    assert enrichment["manufacturer_product_url"] == "https://grilon3.com.ar/producto/standard-roll/"
    assert enrichment["image_url"] == "assets/grilon3/standard-roll.jpg"
    assert enrichment["sku"] == "SKU-STANDARD"


def test_build_grilon3_enrichments_does_not_use_megafill_image_for_1kg_product(monkeypatch):
    monkeypatch.setattr(
        "centraldefilamentos.build_data.load_grilon3_metadata",
        lambda: {
            "pla-azul-grilon3": {
                "image_url": "assets/grilon3/megafill-large-roll.jpg",
                "pantone": "Pantone Test",
                "sku": "SKU-LARGE",
            },
        },
    )

    enrichments = build_grilon3_enrichments(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                "GRILON3 PLA Azul 1kg 1.75mm",
                4,
                brand_hint="Grilon3",
            )
        ],
        catalog={},
    )

    enrichment = next(iter(enrichments.values()))
    assert enrichment["pantone"] == "Pantone Test"
    assert "image_url" not in enrichment or enrichment["image_url"] == ""
    assert "sku" not in enrichment or enrichment["sku"] == ""


@pytest.mark.parametrize(
    ("product_name", "cache_key", "wrong_image"),
    [
        (
            "GRILON3 PLA Azul 1kg 1.75mm",
            "pla-azul-grilon3",
            "assets/grilon3/pla-natural-350x350.jpg",
        ),
        (
            "GRILON3 ABS Rojo 1kg 1.75mm",
            "abs-rojo-grilon3",
            "assets/grilon3/abs-natural-350x350.jpg",
        ),
        (
            "GRILON3 PETG Gris Plata 1kg 1.75mm",
            "petg-gris-plata-grilon3",
            "assets/grilon3/petg-blanco-350x350.jpg",
        ),
    ],
)
def test_build_grilon3_enrichments_rejects_cached_image_from_another_color(
    monkeypatch,
    product_name,
    cache_key,
    wrong_image,
):
    monkeypatch.setattr(
        "centraldefilamentos.build_data.load_grilon3_metadata",
        lambda: {
            cache_key: {
                "image_url": wrong_image,
                "pantone": "Pantone Test",
                "sku": "SKU-TEST",
            },
        },
    )

    enrichments = build_grilon3_enrichments(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                product_name,
                4,
                brand_hint="Grilon3",
            )
        ],
        catalog={},
    )

    enrichment = next(iter(enrichments.values()))
    assert enrichment["pantone"] == "Pantone Test"
    assert enrichment["sku"] == "SKU-TEST"
    assert "image_url" not in enrichment or enrichment["image_url"] == ""


def test_build_grilon3_enrichments_does_not_apply_roll_images_to_sampler_products(monkeypatch):
    monkeypatch.setattr(
        "centraldefilamentos.build_data.load_grilon3_metadata",
        lambda: {
            "product-key": {
                "manufacturer_product_url": "https://grilon3.com.ar/producto/standard-roll/",
                "image_url": "assets/grilon3/standard-roll.jpg",
            },
        },
    )

    enrichments = build_grilon3_enrichments(
        [
            raw(
                "filamentos3d",
                "Filamentos3D",
                "Zona Sur",
                "SAMPLER GRILON3 SILK AZUL 1.75 MM X 17 M",
                None,
                brand_hint="Grilon3",
            )
        ],
        catalog={},
    )

    assert enrichments == {}


def test_load_grilon3_metadata_reads_cache_file(tmp_path):
    cache = tmp_path / "metadata.json"
    cache.write_text(
        '{"pla-negro-grilon3": {"manufacturer_product_url": "https://grilon3.com.ar/producto/pla-negro/", "pantone": "Pantone Black", "sku": "M09INE175CJ", "ean": "7798049653037"}, "old": "Pantone Old", "empty": {}}',
        encoding="utf-8",
    )

    assert load_grilon3_metadata(cache) == {
        "pla-negro-grilon3": {
            "manufacturer_product_url": "https://grilon3.com.ar/producto/pla-negro/",
            "pantone": "Pantone Black",
            "sku": "M09INE175CJ",
            "ean": "7798049653037",
        },
        "old": {"pantone": "Pantone Old"},
    }


def test_load_metadata_cache_reads_extended_local_image_metadata(tmp_path):
    cache = tmp_path / "metadata.json"
    cache.write_text(
        '{"product-key": {"image_url": "assets/grilon3/local-product.jpg", "image_remote_url": "https://grilon3.com.ar/product.jpg"}}',
        encoding="utf-8",
    )

    assert load_metadata_cache(cache) == {
        "product-key": {
            "image_url": "assets/grilon3/local-product.jpg",
            "image_remote_url": "https://grilon3.com.ar/product.jpg",
        }
    }


def test_download_grilon3_images_caches_remote_images_locally(tmp_path, monkeypatch):
    calls = []

    class Response:
        content = b"image-bytes"

        def raise_for_status(self):
            calls.append("raise_for_status")

    def fake_get(url, timeout):
        calls.append((url, timeout))
        return Response()

    monkeypatch.setattr("centraldefilamentos.cache_grilon3_metadata.requests.get", fake_get)

    cache = download_grilon3_images(
        {"product-key": {"image_url": "https://grilon3.com.ar/wp-content/uploads/sample-spool.jpg"}},
        assets_dir=tmp_path / "assets",
        image_url_prefix="assets/grilon3",
        timeout_seconds=9,
    )

    image_url = cache["product-key"]["image_url"]
    assert image_url.startswith("assets/grilon3/sample-spool-")
    assert cache["product-key"]["image_remote_url"] == "https://grilon3.com.ar/wp-content/uploads/sample-spool.jpg"
    assert (tmp_path / "assets" / Path(image_url).name).read_bytes() == b"image-bytes"
    assert calls == [("https://grilon3.com.ar/wp-content/uploads/sample-spool.jpg", 9), "raise_for_status"]


def test_build_grilon3_metadata_cache_keeps_duplicate_normalized_titles(monkeypatch):
    shop_catalog = {
        "pla-amarillo-unknown-1000-grilon3": CatalogProduct(
            product_id="pla-amarillo-unknown-1000-grilon3",
            title="PLA Amarillo Grilon3",
            product_url="https://grilon3.com.ar/producto/filamento-3d-pla-amarillo/",
            image_url="https://grilon3.com.ar/wp-content/uploads/pla_amarillo2.jpg",
        ),
        "pla-amarillo-unknown-1000-grilon3-megafill": CatalogProduct(
            product_id="pla-amarillo-unknown-1000-grilon3-megafill",
            title="PLA Amarillo Grilon3",
            product_url="https://grilon3.com.ar/producto/megafill-pla-amarillo/",
            image_url="https://grilon3.com.ar/wp-content/uploads/megafill_amarillo2.jpg",
        ),
    }

    monkeypatch.setattr("centraldefilamentos.cache_grilon3_metadata.fetch_grilon3_catalog", lambda url: shop_catalog)
    monkeypatch.setattr("centraldefilamentos.cache_grilon3_metadata.fetch_grilon3_sitemap_catalog", lambda: {})
    monkeypatch.setattr("centraldefilamentos.cache_grilon3_metadata.enrich_grilon3_catalog_details", lambda catalog, timeout_seconds, max_workers: catalog)

    cache = build_grilon3_metadata_cache()
    urls = {data["manufacturer_product_url"] for data in cache.values()}

    assert urls == {
        "https://grilon3.com.ar/producto/filamento-3d-pla-amarillo/",
        "https://grilon3.com.ar/producto/megafill-pla-amarillo/",
    }


def test_fetch_grilon3_catalog_products_merges_shop_and_sitemap(monkeypatch):
    def fake_shop(url):
        return {
            "pla-negro-175-1000-grilon3": CatalogProduct(
                product_id="pla-negro-175-1000-grilon3",
                title="PLA Negro Grilon3 1 kg 1.75 mm",
                product_url="https://grilon3.com.ar/producto/pla-negro/",
                image_url="",
            )
        }

    def fake_sitemap():
        return {
            "pla-blanco-285-1000-grilon3": CatalogProduct(
                product_id="pla-blanco-285-1000-grilon3",
                title="PLA Blanco Grilon3 1 kg 2.85 mm",
                product_url="https://grilon3.com.ar/producto/pla-blanco-285/",
                image_url="",
            )
        }

    monkeypatch.setattr("centraldefilamentos.connectors.grilon3_catalog.fetch_grilon3_catalog", fake_shop)
    monkeypatch.setattr("centraldefilamentos.connectors.grilon3_catalog.fetch_grilon3_sitemap_catalog", fake_sitemap)
    monkeypatch.setattr("centraldefilamentos.build_data.load_grilon3_metadata", lambda: {})

    catalog = fetch_grilon3_catalog_products()

    assert set(catalog) == {"pla-negro-175-1000-grilon3", "pla-blanco-285-1000-grilon3"}


def test_write_payload_creates_json_file(tmp_path):
    output = tmp_path / "stock.json"
    payload = build_payload([], sources=SOURCES, manufacturers=MANUFACTURERS, generated_at="2026-05-12T13:00:00-03:00")

    write_payload(payload, output)

    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["generated_at"] == "2026-05-12T13:00:00-03:00"
    assert written["products"] == []


@pytest.mark.parametrize("failed_sources, broken_auxiliary_files", [
    ([], False), (["grupo_senz"], False), (list(SOURCES), False), ([], True),
])
def test_main_publishes_valid_sources_and_keeps_last_valid_stock(tmp_path, monkeypatch, failed_sources, broken_auxiliary_files):
    first_capture = "2026-10-20T12:00:00-03:00"
    next_capture = "2026-10-27T12:00:00-03:00"
    original_items = [
        raw(source_id, source.name, source.zone, "GRILON3 PLA Negro 1kg 1.75mm", 4)
        for source_id, source in SOURCES.items()
    ]
    previous = build_payload(original_items, generated_at=first_capture)
    apply_source_freshness(previous, original_items)
    output = tmp_path / "stock.json"
    write_payload(previous, output)
    accepted_bytes = output.read_bytes()
    auxiliary = {name: tmp_path / "centraldefilamentos/data" / f"{name}.json" for name in (
        "color_registry", "provider_stock_history", "daily_provider_stock_snapshot",
    )}
    if broken_auxiliary_files:
        for path in auxiliary.values():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"{")
    current_items = [
        raw(source_id, source.name, source.zone, "GRILON3 PLA Negro 1kg 1.75mm", 7 if source_id == "mundoinsumos" else 4)
        for source_id, source in SOURCES.items()
        if source_id not in failed_sources
    ]
    source_errors = dict.fromkeys(failed_sources, "CSV export failed")
    load_count = 0
    real_load = build_data.load_payload
    real_quality = build_data.evaluate_build_quality
    evaluated = []

    def load_once(path):
        nonlocal load_count
        load_count += 1
        return real_load(path)

    def evaluate_observed(payload, *args, **kwargs):
        evaluated.append(payload)
        return real_quality(payload, *args, **kwargs)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["build_data", "--output", str(output)])
    monkeypatch.setattr(build_data, "_now", lambda: next_capture)
    monkeypatch.setattr(build_data, "load_payload", load_once)
    monkeypatch.setattr(build_data, "collect_raw_items", lambda: (current_items, source_errors))
    monkeypatch.setattr(build_data, "fetch_grilon3_catalog_products", lambda: {})
    monkeypatch.setattr(build_data, "build_filamentos3d_enrichments", lambda *args: {})
    monkeypatch.setattr(build_data, "build_grilon3_enrichments", lambda *args: {})
    monkeypatch.setattr(build_data, "load_color_estimates", lambda: {})
    monkeypatch.setattr(build_data, "evaluate_build_quality", evaluate_observed)

    build_data.main()

    assert load_count == 1
    evaluated_sources = {source["id"]: source for source in evaluated[0]["sources"]}
    health = json.loads((tmp_path / "public/data/build_business_log.json").read_text(encoding="utf-8"))
    assert health["generated_at"] == next_capture
    if failed_sources == list(SOURCES):
        assert output.read_bytes() == accepted_bytes
        assert all(source["last_success_at"] == first_capture for source in evaluated_sources.values())
        assert health["status"] == "blocked"
        assert not health["should_publish"]
        assert not (tmp_path / "centraldefilamentos/data/color_registry.json").exists()
        return

    published = json.loads(output.read_text(encoding="utf-8"))
    assert published["generated_at"] == next_capture
    published_sources = {source["id"]: source for source in published["sources"]}
    assert published_sources["mundoinsumos"]["stock_unchanged_since"] == next_capture
    assert published_sources["grupo_senz"]["stock_unchanged_since"] == first_capture
    current_offers = {offer["source_id"]: offer for offer in published["products"][0]["offers"]}
    assert current_offers["mundoinsumos"]["stock_quantity"] == 7
    assert health["status"] == ("degraded" if failed_sources else "ok")
    assert health["should_publish"]
    if broken_auxiliary_files:
        assert all(path.read_bytes() == b"{" for path in auxiliary.values())
        assert sum(event["code"] == "enrichment_error" for event in health["events"]) == 3
    else:
        history = build_data.load_provider_stock_history(auxiliary["provider_stock_history"])
        assert set(history["days"][0]["providers"]) == set(SOURCES).difference(failed_sources)
    for source_id, source in published_sources.items():
        assert source["last_attempt_at"] == next_capture
        if source_id in failed_sources:
            assert source["status"] == "error"
            assert source["last_success_at"] == health["last_good_sources"][source_id]["generated_at"] == first_capture
            original_offer = next(offer for offer in previous["products"][0]["offers"] if offer["source_id"] == source_id)
            assert current_offers[source_id] == original_offer
        else:
            assert source["status"] == "ok"
            assert source["last_success_at"] == next_capture


def test_main_refuses_to_publish_an_unreadable_baseline(tmp_path, monkeypatch):
    output = tmp_path / "stock.json"
    output.write_bytes(b'{"broken":')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["build_data", "--output", str(output)])

    with pytest.raises(SystemExit, match="1"):
        build_data.main()

    assert output.read_bytes() == b'{"broken":'
    report = json.loads((tmp_path / "public/data/build_business_log.json").read_text(encoding="utf-8"))
    assert report["status"] == "blocked"
    assert report["events"][0]["code"] == "previous_stock_invalid"


def test_partial_capture_without_previous_stock_marks_missing_sources_unavailable():
    item = raw("mundoinsumos", "MundoInsumos", "Zona Norte", "GRILON3 PLA Negro 1.75 MM 1KG", 6)
    payload, errors = build_data.build_capture_payload(
        [item], {}, {}, generated_at="2026-11-28T09:00:00-03:00", color_registry=ColorRegistry.empty(),
    )
    report = evaluate_build_quality(payload, {}, errors, allow_partial=True)

    assert report["status"] == "degraded"
    assert report["last_good_sources"] == {}
    assert {offer["source_id"] for offer in payload["products"][0]["offers"]} == {item.source_id}
    assert all(source["status"] == "error" and source["last_success_at"] == "" for source in payload["sources"] if source["id"] != item.source_id)


@pytest.mark.parametrize(
    ("source_rows", "previous_count", "reason"),
    [
        ([("GRILON3 PLA Negro 1.75 MM 1KG", 170), ("GRILON3 PLA NEGRO 1.75 MM X KG", 50)], 1, "repeated provider offers"),
        ([("GRILON3 PLA Negro 1.75 MM 1KG", 5)], 1, "stock dropped"),
        ([("GRILON3 PLA Negro 1.75 MM 1KG", 200)], 60, "product count dropped"),
        ([("GRILON3 PLA Negro 1.75 MM 1KG", None)], 1, "without any readable stock"),
        ([], 1, "no products"),
    ],
)
def test_capture_quarantines_a_suspicious_provider_and_recovers_on_next_valid_read(source_rows, previous_count, reason):
    source = SOURCES["mundoinsumos"]
    first_time = "2026-11-27T18:00:00-03:00"
    previous_item = raw(source.id, source.name, source.zone, "GRILON3 PLA Negro 1.75 MM 1KG", 200)
    previous = build_payload([previous_item], generated_at=first_time)
    apply_source_freshness(previous, [previous_item])
    previous["sources"][0]["stats"]["product_count"] = previous_count
    healthy = [
        raw(source_id, details.name, details.zone, f"GRILON3 PLA {color} 1.75 MM 1KG", 8)
        for source_id, details, color in (("grupo_senz", SOURCES["grupo_senz"], "Rojo"), ("filamentos3d", SOURCES["filamentos3d"], "Azul"))
    ]
    suspect = [raw(source.id, source.name, source.zone, name, quantity) for name, quantity in source_rows]
    rejected_items = healthy + suspect
    registry = ColorRegistry.empty()

    for capture_time in ("2026-11-28T09:00:00-03:00", "2026-11-28T12:00:00-03:00"):
        previous, errors = build_data.build_capture_payload(
            rejected_items, previous, {}, generated_at=capture_time, color_registry=registry,
        )
        assert set(errors) == {source.id}
        assert reason in errors[source.id]
        report = evaluate_build_quality(previous, previous, errors, allow_partial=True)
        assert report["status"] == "degraded"
        assert report["last_good_sources"][source.id]["generated_at"] == first_time
        sources = {entry["id"]: entry for entry in previous["sources"]}
        assert sources[source.id]["last_attempt_at"] == capture_time
        assert sources[source.id]["last_success_at"] == first_time
        assert sources[source.id]["stats"]["total_stock_units"] == 200
        assert sources["grupo_senz"]["last_success_at"] == capture_time
        assert any(product["offers"] == [build_data._offer_from_raw(previous_item).to_dict()] for product in previous["products"])

    valid_items = [previous_item] + [
        raw(source.id, source.name, source.zone, f"GRILON3 PLA Negro 1.75 MM {1000 + index}G", 0)
        for index in range(1, previous_count)
    ]
    recovered_time = "2026-11-28T15:00:00-03:00"
    recovered, errors = build_data.build_capture_payload(
        healthy + valid_items, previous, {}, generated_at=recovered_time, color_registry=registry,
    )
    assert errors == {}
    assert all(entry["last_success_at"] == recovered_time and entry["status"] == "ok" for entry in recovered["sources"])

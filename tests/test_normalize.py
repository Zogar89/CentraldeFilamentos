from dataclasses import replace

import pytest

from centraldefilamentos.models import RawStockItem
from centraldefilamentos.normalize import build_display_name, build_product_id, normalize_record


def raw(name: str, source_id: str = "filamentos3d", brand_hint: str = "") -> RawStockItem:
    return RawStockItem(
        source_id=source_id,
        provider_name="Proveedor",
        provider_zone="Zona Sur",
        provider_url="https://example.com",
        original_name=name,
        stock_quantity=1,
        source_url="https://example.com/source",
        brand_hint=brand_hint,
        updated_at="2026-05-12T12:00:00-03:00",
    )


@pytest.mark.parametrize("line", ["PLA", "PLA INGEO", "PLA FAST", "PLA GAMA 1", "PLA 01_G1_"])
def test_pla_fast_keeps_standard_id(line):
    fields = normalize_record(raw(f"GRILON3 {line} BLANCO 1.75 MM X 1 KG"))
    assert build_product_id(fields) == "pla-blanco-175-1000-grilon3"
    assert build_display_name(fields) == "PLA Fast Blanco Grilon3 1 kg 1.75 mm"


def test_carpincho_limited_edition_matches_provider_spool():
    item = raw("PLA Carpincho Serie Limitada", source_id="grilon3_catalog", brand_hint="Grilon3")
    official = replace(item, source_url="https://grilon3.com.ar/producto/pla-carpincho-serie-limitada/")
    supplier = raw("GRILON3 PLA 920_SL_CARPINCHO 1.75 MM X 1 KG")
    assert normalize_record(official) == normalize_record(supplier)
    assert normalize_record(item).weight_g is None
    assert normalize_record(raw("GRILON3 PLA SERIE LIMITADA")).color != "Carpincho"


def test_grilon3_official_titles_and_sizes_stay_distinct():
    hyper = normalize_record(raw("PLA Hyper Blanco", source_id="grilon3_catalog", brand_hint="Grilon3"))
    assert build_product_id(hyper) == "pla-pla-850-blanco-175-1000-grilon3"
    maxi = normalize_record(raw("NUEVO MAXI GRILON3 PLA PRO HYPER 01_BLANCO 1.75 MM X 2.5 KG"))
    assert build_product_id(maxi) == "pla-pla-850-blanco-175-2500-grilon3"
    assert build_display_name(maxi).startswith("PLA 850 Blanco")
    assert normalize_record(raw("GRILON3 PLA NT 870 BLANCO 1.75 MM X 1 KG")).variant == "PLA 870"
    assert normalize_record(raw("3N3 PLA 01_G1_BLANCO 1.75 MM X 1 KG")).subrange == "Standard"
    assert normalize_record(raw("GRILON3 PLA BLANCO 2.85 MM X 1 KG")).subrange == "Standard"
    fluo = normalize_record(raw("GRILON3 PLA PRO HYPER NARANJA FLUO 1.75 MM X 1 KG"))
    assert build_product_id(fluo) == "pla-pro-naranja-fluo-175-1000-grilon3"
    assert build_display_name(fluo).startswith("PLA Hyper Naranja Fluo")


def test_other_grilon3_aliases_preserve_presentation_and_color():
    nova = normalize_record(raw("GRILON3 PETG NOVA 1.75 MM X 1 KG"))
    assert nova == normalize_record(raw("GRILON3 PETG CLEAR NOVA 1.75 MM X 1 KG"))
    assert build_product_id(nova) == "petg-nova-175-1000-grilon3"
    assert build_display_name(nova).startswith("PETG Clear Nova")
    for kg in (1, 4):
        perla = normalize_record(raw(f"GRILON3 BOUTIQUE PERLA 1.75 MM X {kg} KG"))
        assert perla == normalize_record(raw(f"GRILON3 BOUTIQUE PERLA CÁLIDO 1.75 MM X {kg} KG"))
        assert perla != normalize_record(raw(f"GRILON3 BOUTIQUE PERLA FRÍO 1.75 MM X {kg} KG"))
    spool = normalize_record(raw("GRILON3 PP-T 01_BLANCO 1.75 MM X  800 GRAMOS"))
    sample = normalize_record(raw("SAMPLER GRILON3 PP-T 01_BLANCO 1.75 MM X 17 M"))
    assert spool.weight_g == 800
    assert build_product_id(spool) != build_product_id(sample)


def test_normalizes_grilon3_pla_negro():
    fields = normalize_record(raw("GRILON3 PLA Negro 1.75mm 1kg", brand_hint="Grilon3"))

    assert fields.material == "PLA"
    assert fields.variant == ""
    assert fields.color == "Negro"
    assert fields.diameter_mm == 1.75
    assert fields.weight_g == 1000
    assert fields.brand == "Grilon3"
    assert fields.manufacturer_name == "Grilon3"


def test_normalizes_grilon3_pla_magenta_as_distinct_canonical_color():
    magenta = normalize_record(
        raw("GRILON3 PLA MAGENTA 1.75 MM X 1 KG", brand_hint="Grilon3")
    )
    fucsia = normalize_record(
        raw("GRILON3 PLA FUCSIA 1.75 MM X 1 KG", brand_hint="Grilon3")
    )
    rosa = normalize_record(
        raw("GRILON3 PLA ROSA 1.75 MM X 1 KG", brand_hint="Grilon3")
    )

    assert (
        magenta.material,
        magenta.variant,
        magenta.color,
        magenta.diameter_mm,
        magenta.weight_g,
        magenta.brand,
        magenta.subrange,
        magenta.finish,
    ) == ("PLA", "", "Magenta", 1.75, 1000, "Grilon3", "Standard", "")
    assert build_product_id(magenta) == "pla-magenta-175-1000-grilon3"
    assert {magenta.color, fucsia.color, rosa.color} == {"Magenta", "Fucsia", "Rosa"}


def test_normalizes_official_colorless_pva_without_inventing_a_color():
    fields = normalize_record(
        raw("GRILON3 PVA SOLUBLE 1.75 MM X 500 GR", brand_hint="Grilon3")
    )

    assert (
        fields.material,
        fields.variant,
        fields.color,
        fields.diameter_mm,
        fields.weight_g,
        fields.brand,
    ) == ("PVA", "PVA Soluble", "Sin color", 1.75, 500, "Grilon3")
    assert build_product_id(fields) == (
        "pva-pva-soluble-sin-color-175-500-grilon3"
    )


def test_normalizes_3n3_pla_plus_rojo():
    fields = normalize_record(raw("3N3 PLA+ Rojo 1 kg 1.75 mm", source_id="grupo_senz"))

    assert fields.material == "PLA"
    assert fields.variant == "PLA+"
    assert fields.color == "Rojo"
    assert fields.diameter_mm == 1.75
    assert fields.weight_g == 1000
    assert fields.brand == "3N3"
    assert fields.manufacturer_name == "3N3"


@pytest.mark.parametrize("color", ["BLANCO", "NEGRO"])
def test_normalizes_explicit_cardboard_edition_separately_from_standard_pla_plus(color):
    editions = [
        normalize_record(raw(f"3NMAX CE PLA+ 1.75 MM X 1 KG {spelling} {color}"))
        for spelling in ("CARBOARD EDITION", "CARDBOARD EDITION")
    ]
    standard = normalize_record(raw(f"3NMAX PLA+ {color} 1.75 MM X 1 KG"))
    ce_only = normalize_record(raw(f"3NMAX CE PLA+ {color} 1.75 MM X 1 KG"))

    assert editions[0] == editions[1]
    assert (
        editions[0].material,
        editions[0].variant,
        editions[0].color,
        editions[0].diameter_mm,
        editions[0].weight_g,
        editions[0].brand,
    ) == ("PLA", "PLA+ Cardboard Edition", color.title(), 1.75, 1000, "3N3")
    assert build_product_id(editions[0]) == (
        f"pla-plaplus-cardboard-edition-{color.lower()}-175-1000-3n3"
    )
    assert standard == ce_only
    assert standard.variant == "PLA+"
    assert build_product_id(standard) == f"pla-plaplus-{color.lower()}-175-1000-3n3"


def test_normalizes_3n3_silk_papaya_and_aluminio_as_distinct_colors():
    papaya = normalize_record(raw("3N3 SILK PAPAYA 1.75 MM X 1 KG", source_id="grupo_senz"))
    aluminio = normalize_record(raw("3N3 SILK ALUMINIO 1.75 MM X 1 KG", source_id="grupo_senz"))

    assert (papaya.color, build_product_id(papaya)) == (
        "Papaya",
        "pla-pla-silk-papaya-175-1000-3n3",
    )
    assert (aluminio.color, build_product_id(aluminio)) == (
        "Aluminio",
        "pla-pla-silk-aluminio-175-1000-3n3",
    )


@pytest.mark.parametrize("diameter", ["1,75MM", "1.75 MM"])
def test_normalizes_new_3n3_silk_colors_without_merging_existing_colors(diameter):
    colors = ["MALAQUITA VERDE", "VERDE", "PLATA", "GRIS PLATA", "ALUMINIO"]
    fields = [normalize_record(raw(f"3N3 SILK {color} {diameter} X 1 KG")) for color in colors]

    assert [item.color for item in fields] == ["Malaquita Verde", "Verde", "Plata", "Gris Plata", "Aluminio"]
    assert len({build_product_id(item) for item in fields}) == len(colors)
    assert all(item.diameter_mm == 1.75 and item.weight_g == 1000 for item in fields)


def test_keeps_other_weights_separate():
    fields = normalize_record(raw("PETG Transparente 750 GR 1.75mm"))

    assert fields.material == "PETG"
    assert fields.color == "Transparente"
    assert fields.weight_g == 750


def test_keeps_special_colors_separate():
    natural = normalize_record(raw("PLA Natural 1kg 1.75mm"))
    transparent = normalize_record(raw("PLA Transparente 1kg 1.75mm"))
    crystal = normalize_record(raw("PLA Cristal 1kg 1.75mm"))

    assert natural.color == "Natural"
    assert transparent.color == "Transparente"
    assert crystal.color == "Cristal"


def test_product_id_includes_brand_and_format():
    fields = normalize_record(raw("PLA Silk Azul 1kg 1.75mm Grilon3"))

    assert build_product_id(fields) == "pla-pla-silk-azul-175-1000-grilon3"


@pytest.mark.parametrize(
    ("name", "expected_subrange", "expected_finish"),
    [
        ("GRILON3 PLA NEGRO 1.75 MM X 1 KG", "PLA Fast", ""),
        ("GRILON3 ASTRA DARK 1.75 MM X 1 KG", "Astra", "Glitter"),
        ("GRILON3 PLA SILK AZUL 1.75 MM X 1 KG", "Silk", "Brillo metálico"),
        ("GRILON3 PLA WOOD NOGAL 1.75 MM X 1 KG", "Wood", "Madera"),
        ("GRILON3 BOUTIQUE PERLA 1.75 MM X 1 KG", "Boutique", ""),
        ("GRILON3 PLA 850 NARANJA 1.75 MM X 1 KG", "PLA 850", ""),
        ("GRILON3 PLA 870 VERDE 1.75 MM X 1 KG", "PLA 870", ""),
        ("GRILON3 PLA ZETA ROBY 1.75 MM X 1 KG", "Zeta", ""),
        ("GRILON3 PETG CLEAR AZUL 1.75 MM X 1 KG", "", ""),
    ],
)
def test_classifies_explicit_pla_commercial_subranges(
    name, expected_subrange, expected_finish
):
    fields = normalize_record(raw(name, brand_hint="Grilon3"))

    assert (fields.subrange, fields.finish) == (expected_subrange, expected_finish)


def test_keeps_unmapped_pla_variant_as_subrange_without_inferred_finish():
    fields = normalize_record(raw("3N3 PLA+ ROJO 1.75 MM X 1 KG"))

    assert (fields.subrange, fields.finish) == ("PLA+", "")


@pytest.mark.parametrize(
    ("name", "expected_id"),
    [
        ("GRILON3 PLA NEGRO 1.75 MM X 1 KG", "pla-negro-175-1000-grilon3"),
        (
            "GRILON3 ASTRA DARK 1.75 MM X 1 KG",
            "pla-pla-astra-dark-175-1000-grilon3",
        ),
        (
            "GRILON3 PLA SILK AZUL 1.75 MM X 1 KG",
            "pla-pla-silk-azul-175-1000-grilon3",
        ),
        (
            "GRILON3 PLA WOOD NOGAL 1.75 MM X 1 KG",
            "pla-pla-wood-nogal-175-1000-grilon3",
        ),
        (
            "GRILON3 BOUTIQUE PERLA 1.75 MM X 1 KG",
            "pla-pla-boutique-perla-175-1000-grilon3",
        ),
        (
            "GRILON3 PLA 850 NARANJA 1.75 MM X 1 KG",
            "pla-pla-850-naranja-175-1000-grilon3",
        ),
        (
            "GRILON3 PLA 870 VERDE 1.75 MM X 1 KG",
            "pla-pla-870-verde-175-1000-grilon3",
        ),
        (
            "GRILON3 PLA ZETA ROBY 1.75 MM X 1 KG",
            "pla-pla-zeta-roby-175-1000-grilon3",
        ),
    ],
)
def test_pla_subrange_fields_do_not_change_historical_product_ids(name, expected_id):
    fields = normalize_record(raw(name, brand_hint="Grilon3"))

    assert build_product_id(fields) == expected_id


def test_normalizes_grilon3_official_lines():
    astra = normalize_record(raw("GRILON3 ASTRA DARK 1.75 MM X 1 KG", brand_hint="Grilon3"))
    boutique = normalize_record(raw("MEGAFILL GRILON3 BOUTIQUE PERLA 1.75 MM X 4 KG", brand_hint="Grilon3"))
    pp = normalize_record(raw("GRILON3 PP-T 06_AMARILLO 1.75 MM X 1 KG", brand_hint="Grilon3"))
    nylon = normalize_record(raw("GRILON3 NYLON12 AZUL 1.75 MM X 1 KG", brand_hint="Grilon3"))
    pva = normalize_record(raw("GRILON3 PVA NATURAL 1.75 MM X 500 GR", brand_hint="Grilon3"))

    assert (astra.material, astra.variant, astra.color) == ("PLA", "PLA Astra", "Dark")
    assert (boutique.material, boutique.variant, boutique.weight_g) == ("PLA", "PLA Boutique", 4000)
    assert (pp.material, pp.variant) == ("PP", "PP-T")
    assert (nylon.material, nylon.variant) == ("Nylon", "Nylon 12")
    assert (pva.material, pva.variant, pva.weight_g) == ("PVA", "PVA Soluble", 500)


def test_normalizes_epet_as_recycled_pet_and_3n_subbrands_as_3n3():
    fields = normalize_record(raw("3nEPET AZUL TRAFUL 1KG", brand_hint=""))
    flex = normalize_record(raw("3nFLEX BLANCO 500G", brand_hint="Grilon3"))
    pla_flex = normalize_record(raw("3NFLEX PLA+ 06_AMARILLO 1.75 MM X 1 KG", brand_hint=""))

    assert (fields.material, fields.variant, fields.color, fields.brand) == ("PET", "E-PET", "Azul Traful", "3N3")
    assert (flex.material, flex.variant, flex.brand) == ("TPU", "Flex", "3N3")
    assert (pla_flex.material, pla_flex.variant, pla_flex.color, pla_flex.brand) == ("PLA", "PLA Flexible", "Amarillo", "3N3")


def test_detects_compact_color_and_wide_diameters():
    compact = normalize_record(raw("3nFLEX AZUL500G", brand_hint=""))
    wide = normalize_record(raw("GRILON3 PLA NEGRO 2.85 MM X 1 KG", brand_hint="Grilon3"))
    carbon = normalize_record(raw("GRILON3 BOUTIQUE 02_CARBON.75 MM X 1 KG", brand_hint="Grilon3"))

    assert compact.color == "Azul"
    assert wide.diameter_mm == 2.85
    assert carbon.diameter_mm == 1.75


@pytest.mark.parametrize(
    ("left_name", "right_name"),
    [
        (
            "GRILON3 PLA 08_AZUL 1.75 MM X 1 KG",
            "GRILON3 PLA 23_AZUL DE PRUSIA 1.75 MM X 1 KG",
        ),
        (
            "GRILON3 PLA 91_PIEL-162 1.75 MM X 1 KG",
            "GRILON3 PLA 92_PIEL-720 1.75 MM X 1 KG",
        ),
        (
            "GRILON3 ASTRA CALIPSO 1.75 MM X 1 KG",
            "GRILON3 ASTRA JADE 1.75 MM X 1 KG",
        ),
        (
            "GRILON3 PLA 07_VERDE 1.75 MM X 1 KG",
            "GRILON3 PLA 19_VERDE MANZANA 1.75 MM X 1 KG",
        ),
        (
            "KIT LAPIZ 3D GRILON3 PLA 20 COLORES 10M POR COLOR (200M)",
            "KIT LAPIZ 3D GRILON3 PLA 10 COLORES 10M POR COLOR (100M)",
        ),
        (
            "GRILON3 PLA 850 09_NARANJA UV GLOW 1.75 MM X 1 KG",
            "GRILON3 PETG NARANJA PRAGA 1.75 MM X 1 KG",
        ),
    ],
)
def test_keeps_provider_organized_color_variants_separate(left_name, right_name):
    left = normalize_record(raw(left_name, brand_hint="Grilon3"))
    right = normalize_record(raw(right_name, brand_hint="Grilon3"))

    assert left.color != "Sin color"
    assert right.color != "Sin color"
    assert left.color != right.color
    assert build_product_id(left) != build_product_id(right)


def test_build_display_name_avoids_repeating_material_and_variant():
    fields = normalize_record(raw("3N3 PLA+ Rojo 1kg 1.75mm"))

    assert build_display_name(fields) == "PLA+ Rojo 3N3 1 kg 1.75 mm"

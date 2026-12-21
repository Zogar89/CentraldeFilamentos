from pathlib import Path

import pytest

from centraldefilamentos.connectors.google_sheet import build_csv_export_url, parse_sheet_csv
from centraldefilamentos.providers import SOURCES


def test_build_csv_export_url_uses_sheet_id_and_gid():
    url = build_csv_export_url("abc123", "1981641819")

    assert url == "https://docs.google.com/spreadsheets/d/abc123/export?format=csv&gid=1981641819"


def test_parse_sheet_csv_detects_name_stock_and_brand():
    csv_text = Path("tests/fixtures/google_sheet_stock.csv").read_text(encoding="utf-8")
    source = SOURCES["grupo_senz"]

    items = parse_sheet_csv(csv_text, source, updated_at="2026-05-12T12:00:00-03:00")

    assert len(items) == 5
    assert items[0].original_name == "3N3 PLA+ Rojo 1kg 1.75mm"
    assert items[0].stock_quantity == 12
    assert items[0].brand_hint == ""
    assert items[1].stock_quantity == 0
    assert items[2].stock_quantity is None
    assert items[3].stock_quantity is None
    assert items[4].stock_quantity is None


def test_parse_sheet_csv_supports_mundoinsumos_headers():
    csv_text = "\n".join(
        [
            ",,,,,",
            ",,,,,",
            "Código,Descripción,Código,STOCK REAL,,",
            "SKU Fábrica,Grilon3,EAN13,,,",
            "GAMA ABS,,,,,",
            "M10ING175CJ,GRILON3 PLA 02_G1_NEGRO 1.75 MM X 1 KG,7798049652795,114,,",
            "M10IRJ175CJ,GRILON3 PLA 05_G1_ROJO 1.75 MM X 1 KG,7798049652825,-5,,",
            "S10ILA1010K,KIT LAPIZ 3D GRILON3 PLA 10 COLORES 10M POR COLOR (100M),7798049657394,#N/A,,",
        ]
    )
    source = SOURCES["mundoinsumos"]

    items = parse_sheet_csv(csv_text, source, updated_at="2026-05-12T12:00:00-03:00")

    assert len(items) == 3
    assert items[0].original_name == "GRILON3 PLA 02_G1_NEGRO 1.75 MM X 1 KG"
    assert items[0].stock_quantity == 114
    assert items[0].provider_sku == "M10ING175CJ"
    assert items[0].provider_ean == "7798049652795"
    assert items[1].stock_quantity is None
    assert items[2].stock_quantity is None


def test_rejects_missing_stock_column():
    with pytest.raises(ValueError, match="stock"):
        parse_sheet_csv("Nombre,Precio\nPLA Blanco,25000", SOURCES["grupo_senz"], "2026-12-21")


def test_sheet_stock_does_not_join_unrelated_digits_or_mistake_missing_data_for_zero():
    csv_text = """Nombre,Stock
PLA Blanco,"1.234,00"
PLA Rojo,"12,00"
PLA Azul,sin datos
PLA Negro,consultar 24 h
PLA Verde,10 a 15
PLA Rosa,sin stock
"""
    items = parse_sheet_csv(csv_text, SOURCES["grupo_senz"], "2026-12-21")
    assert [item.stock_quantity for item in items] == [1234, 12, None, None, None, 0]


def test_mundoinsumos_skips_accessories_and_glue_until_filaments_resume():
    csv_text = """Código,Descripción,Código,STOCK REAL,PEDIDO
ACCESORIOS,,,,
BOMBILLA,BOMBILLA METALICA,,70,
PEGAMENTO CIANOCRILATO "PEGALO",,,,
600,10 GRMS,,595,
GAMA ABS,,,,
M09IAM175CJ,GRILON3 ABS 06_AMARILLO 1.75 MM X 1 KG,7798049653051,42,
"""
    items = parse_sheet_csv(csv_text, SOURCES["mundoinsumos"], updated_at="2026-12-21")

    assert [(item.original_name, item.stock_quantity) for item in items] == [
        ("GRILON3 ABS 06_AMARILLO 1.75 MM X 1 KG", 42)
    ]


def test_parse_sheet_csv_repairs_mojibake_headers_from_export_response():
    csv_text = "\n".join(
        [
            "CÃ³digo,DescripciÃ³n,CÃ³digo,STOCK REAL,,",
            "M10ING175CJ,GRILON3 PLA 02_G1_NEGRO 1.75 MM X 1 KG,7798049652795,114,,",
        ]
    )
    source = SOURCES["mundoinsumos"]

    items = parse_sheet_csv(csv_text, source, updated_at="2026-05-12T12:00:00-03:00")

    assert len(items) == 1
    assert items[0].stock_quantity == 114

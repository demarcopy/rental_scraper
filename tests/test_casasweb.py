"""Tests unitarios para el conector de CasasWeb (casasweb.com)."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from rentals.core.models import SearchQuery
from rentals.sources.casasweb import (
    CasasWebAdapter,
    parse_detail_page,
    parse_listing_page,
    resolve_base_url,
)

SAMPLE_LISTING_HTML = """
<!doctype html>
<html lang="es-UY">
<body>
<script>
var mapa = [{"lat":-34.89657,"lng":-56.123368,"precio":"$ 19.000","texto":"Alquiler · Apartamento · Buceo","dormitorios":"Monoambiente","foto":"https://casasweb.com/fotos/3285593s.jpg","link":"/ALQUILER__LEAL_PROPIEDADES_APARTAMENTO_BUCEO_MONTEVIDEO_CW260512"}];
</script>
<div class="item-grid">
  <div class="card">
    <a href="/ALQUILER__LEAL_PROPIEDADES_APARTAMENTO_BUCEO_MONTEVIDEO_CW260512">
      <img class="card-img" src="https://casasweb.com/fotos/3285593s.jpg" />
      <span class="badge-zona-resultado">Apartamento - Buceo</span>
      <div class="item-title"><h3>Monoambiente luminoso en Buceo</h3></div>
      <div class="item-precio">
        <div class="precio"><h3 class="cw-venta">VENTA</h3><h2><small>USD</small> 98.000</h2></div>
        <div class="precio"><h3 class="cw-alquiler">ALQUILER</h3><h2><small>$</small> <small>MES</small> 19.000</h2></div>
      </div>
    </a>
  </div>
</div>
<ul class="pagination">
  <li><a href="/alquiler/apartamentos/montevideo?d=0&pag=2">2</a></li>
  <li><a href="/alquiler/apartamentos/montevideo?d=0&pag=3">3</a></li>
</ul>
</body>
</html>
"""

SAMPLE_DETAIL_HTML = """
<!doctype html>
<html lang="es-UY">
<head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "RealEstateListing",
      "url": "https://casasweb.com/ALQUILER__LEAL_PROPIEDADES_APARTAMENTO_BUCEO_MONTEVIDEO_CW260512",
      "name": "Monoambiente luminoso en Buceo",
      "image": "https://casasweb.com/fotos/3285593u.jpg",
      "offers": [
        {"@type": "Offer", "businessFunction": "http://purl.org/goodrelations/v1#Sell", "price": 98000, "priceCurrency": "USD"},
        {"@type": "Offer", "businessFunction": "http://purl.org/goodrelations/v1#LeaseOut", "price": 19000, "priceCurrency": "UYU"}
      ],
      "about": {
        "@type": "Accommodation",
        "name": "Apartamento",
        "address": {"@type": "PostalAddress", "addressLocality": "Buceo", "addressRegion": "Montevideo"},
        "geo": {"@type": "GeoCoordinates", "latitude": -34896570, "longitude": -56123368},
        "numberOfBathroomsTotal": 1,
        "floorSize": {"@type": "QuantitativeValue", "value": 40, "unitCode": "MTK"}
      }
    }
  ]
}
</script>
</head>
<body>
<section class="cw-galeria">
  <h1>Monoambiente luminoso en Buceo</h1>
</section>
<section class="cw-galeria">
  <div id="lightGallery">
    <a href="https://casasweb.com/fotos/3285593.jpg"><img src="https://casasweb.com/fotos/3285593u.jpg" /></a>
    <a href="https://casasweb.com/fotos/3285593.jpg">duplicada</a>
    <a href="https://casasweb.com/fotos/3285594.jpg"><img src="https://casasweb.com/fotos/3285594u.jpg" /></a>
  </div>
</section>
<ul class="list-unstyled row mb-1 text-nowrap">
  <li><img src="assets/svg/check-square.svg"/>Barbacoa</li>
  <li><img src="assets/svg/check-square.svg"/>Mascotas</li>
  <li><img src="assets/svg/check-square.svg"/>Parrillero</li>
  <li><img src="assets/svg/check-square.svg"/>Piso: 3</li>
</ul>
<ul>
  <li><b>Tipo: </b>Apartamento</li>
  <li><b>Metros Edificados : </b>40</li>
  <li><b>Area total: </b>40 m²</li>
  <li><b>Construído: </b>2015</li>
  <li><b>Estado : </b>Muy Bueno</li>
  <li><b>Dormitorios: </b>0</li>
  <li><b>Baños: </b>1</li>
  <li><b>Ubicación: </b>Frente</li>
  <li><b>Orientación: </b>Norte</li>
</ul>
<div class="pb-md-3">
  <h3 class="h4">Descripción</h3>
  <p class="mb-1">Hermoso monoambiente al frente con terraza. Gastos comunes $ 2.850. Acepta ANDA y Porto Seguro.</p>
</div>
<section class="similares">
  <a href="https://casasweb.com/fotos/9999999.jpg">No incluir foto similar</a>
</section>
</body>
</html>
"""


class _FakeHttp:
    def __init__(self, responses: dict[str, str | Exception]) -> None:
        self.responses = responses
        self.called: list[str] = []

    async def get_text(self, url: str) -> str:
        self.called.append(url)
        val = self.responses[url]
        if isinstance(val, Exception):
            raise val
        return val


class CasasWebTests(unittest.TestCase):
    def test_resolve_base_url_for_montevideo_filters(self) -> None:
        q1 = SearchQuery(
            name="mono",
            source="casasweb",
            params={"city": "montevideo", "property_type": "apartamentos", "bedrooms": 0},
        )
        self.assertEqual(resolve_base_url(q1), "https://casasweb.com/alquiler/apartamentos/montevideo?d=0")

        q2 = SearchQuery(
            name="cordon",
            source="casasweb",
            params={"city": "montevideo", "property_type": "apartamentos", "neighborhood": "Cordón", "bedrooms": 1},
        )
        self.assertEqual(resolve_base_url(q2), "https://casasweb.com/alquiler/apartamentos/montevideo/cordon?d=1")

        q3 = SearchQuery(
            name="todos",
            source="casasweb",
            params={"city": "montevideo", "property_type": "inmuebles"},
        )
        self.assertEqual(resolve_base_url(q3), "https://casasweb.com/alquiler/propiedades/montevideo")

    def test_parse_listing_page_picks_rental_price_and_embedded_coords(self) -> None:
        items, last_page = parse_listing_page(
            SAMPLE_LISTING_HTML,
            base_url="https://casasweb.com/alquiler/apartamentos/montevideo?d=0",
        )
        self.assertEqual(last_page, 3)
        self.assertEqual(len(items), 1)
        s = items[0]
        self.assertEqual(s.external_id, "CW260512")
        self.assertEqual(s.currency, "UYU")
        self.assertEqual(s.price_amount, 19000.0)
        self.assertEqual(s.metadata["lat"], -34.89657)
        self.assertEqual(s.metadata["lng"], -56.123368)
        self.assertEqual(s.metadata["neighborhood"], "Buceo")

    def test_parse_detail_page_combines_jsonld_specs_gallery_and_gc(self) -> None:
        rec = parse_detail_page(
            SAMPLE_DETAIL_HTML,
            url="https://casasweb.com/ALQUILER__LEAL_PROPIEDADES_APARTAMENTO_BUCEO_MONTEVIDEO_CW260512",
        )
        self.assertEqual(rec.external_id, "CW260512")
        self.assertEqual(rec.currency, "UYU")
        self.assertEqual(rec.price_amount, 19000.0)
        self.assertEqual(rec.common_expenses_currency, "UYU")
        self.assertEqual(rec.common_expenses_amount, 2850.0)
        self.assertEqual(rec.neighborhood, "Buceo")
        self.assertEqual(rec.city, "Montevideo")
        self.assertEqual(rec.bedrooms, 0.0)
        self.assertEqual(rec.bathrooms, 1.0)
        self.assertEqual(rec.area_m2, 40.0)
        self.assertEqual(rec.condition, "Muy Bueno")
        self.assertEqual(rec.construction_year, 2015)
        self.assertEqual(rec.disposition, "Al frente")
        self.assertEqual(rec.orientation, "Norte")
        self.assertEqual(rec.floor, "3")
        self.assertAlmostEqual(rec.latitude, -34.89657, places=5)
        self.assertAlmostEqual(rec.longitude, -56.123368, places=5)
        # Solo fotos de .cw-galeria, sin duplicados y sin fotos de "similares"
        self.assertEqual(
            rec.images,
            ["https://casasweb.com/fotos/3285593.jpg", "https://casasweb.com/fotos/3285594.jpg"],
        )
        self.assertIn("Barbacoa", rec.amenities)
        self.assertIn("Mascotas", rec.amenities)

    def test_fetch_summaries_paginates_and_survives_page_error(self) -> None:
        page2_html = SAMPLE_LISTING_HTML.replace("CW260512", "CW260999")
        fake_http = _FakeHttp(
            {
                "https://casasweb.com/alquiler/apartamentos/montevideo?d=0": SAMPLE_LISTING_HTML,
                "https://casasweb.com/alquiler/apartamentos/montevideo?d=0&pag=2": page2_html,
                "https://casasweb.com/alquiler/apartamentos/montevideo?d=0&pag=3": RuntimeError("timeout"),
            }
        )
        q = SearchQuery(
            name="mono_cw",
            source="casasweb",
            params={"city": "montevideo", "property_type": "apartamentos", "bedrooms": 0, "max_pages": 3},
        )
        items = asyncio.run(CasasWebAdapter().fetch_summaries(q, fake_http))  # type: ignore[arg-type]
        self.assertEqual([i.external_id for i in items], ["CW260512", "CW260999"])


if __name__ == "__main__":
    unittest.main()

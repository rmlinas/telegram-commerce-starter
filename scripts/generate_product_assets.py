from html import escape
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.seed import PRODUCTS


def product_shape(slug: str) -> str:
    if slug in {"cloud-notebook", "field-note-set", "pixel-planner"}:
        return '''<g transform="rotate(-8 320 250)">
<rect x="180" y="105" width="280" height="280" rx="24" fill="#fff" stroke="#0f172a" stroke-opacity=".2" stroke-width="5"/>
<rect x="205" y="135" width="230" height="220" rx="12" fill="#dbeafe"/>
<path d="M240 135v220M270 170h125M270 205h125M270 240h95M270 275h125M270 310h80" stroke="#2563eb" stroke-width="9" stroke-linecap="round" opacity=".72"/>
<circle cx="225" cy="170" r="7" fill="#0f172a"/><circle cx="225" cy="210" r="7" fill="#0f172a"/><circle cx="225" cy="250" r="7" fill="#0f172a"/>
</g>'''
    if slug == "orbit-bottle":
        return '''<g transform="rotate(8 320 250)">
<rect x="265" y="82" width="110" height="48" rx="14" fill="#0f172a"/>
<path d="M245 140q0-30 30-30h90q30 0 30 30v240q0 45-45 45h-60q-45 0-45-45z" fill="#fff" stroke="#0f172a" stroke-opacity=".22" stroke-width="5"/>
<path d="M260 205h120v115H260z" fill="#d1fae5"/><path d="M280 235h80M280 265h80M280 295h55" stroke="#047857" stroke-width="10" stroke-linecap="round"/>
<path d="M395 170q55 25 35 95" fill="none" stroke="#2563eb" stroke-width="12" stroke-linecap="round"/>
</g>'''
    if slug in {"linen-tote", "trail-backpack"}:
        return '''<g transform="rotate(-5 320 250)">
<path d="M205 175h270l-25 225H230z" fill="#fff" stroke="#0f172a" stroke-opacity=".22" stroke-width="5"/>
<path d="M260 185v-45q0-65 60-65t60 65v45" fill="none" stroke="#0f172a" stroke-width="18" stroke-linecap="round"/>
<rect x="255" y="245" width="170" height="105" rx="18" fill="#fef3c7" stroke="#0f172a" stroke-opacity=".14" stroke-width="4"/>
<path d="M280 280h120M280 310h85" stroke="#b45309" stroke-width="10" stroke-linecap="round"/>
<circle cx="320" cy="155" r="18" fill="#2563eb"/>
</g>'''
    if slug == "focus-set":
        return '''<g>
<path d="M185 285v-45q0-145 135-145t135 145v45" fill="none" stroke="#0f172a" stroke-width="28" stroke-linecap="round"/>
<rect x="155" y="245" width="90" height="145" rx="38" fill="#2563eb"/><rect x="395" y="245" width="90" height="145" rx="38" fill="#2563eb"/>
<rect x="180" y="270" width="40" height="95" rx="18" fill="#cffafe"/><rect x="420" y="270" width="40" height="95" rx="18" fill="#cffafe"/>
<path d="M245 390q75 45 150 0" fill="none" stroke="#0f172a" stroke-width="12" stroke-linecap="round"/>
</g>'''
    if slug == "solar-clip":
        return '''<g transform="rotate(18 320 250)">
<path d="M270 105h100v250q0 70-50 70t-50-70z" fill="#fff" stroke="#0f172a" stroke-opacity=".22" stroke-width="6"/>
<path d="M295 135h50v190q0 35-25 35t-25-35z" fill="#ffedd5" stroke="#b45309" stroke-width="5"/>
<circle cx="320" cy="205" r="35" fill="#f59e0b"/><path d="M320 145v-25M320 290v25M260 205h-25M405 205h25M280 165l-18-18M360 245l18 18M360 165l18-18M280 245l-18 18" stroke="#f59e0b" stroke-width="10" stroke-linecap="round"/>
</g>'''
    if slug == "desk-lamp":
        return '''<g>
<path d="M230 390h180M320 390V235" stroke="#0f172a" stroke-width="22" stroke-linecap="round"/>
<path d="M320 245L410 120" stroke="#0f172a" stroke-width="20" stroke-linecap="round"/>
<path d="M365 105h130l-35 105H400z" fill="#f59e0b" stroke="#0f172a" stroke-opacity=".2" stroke-width="5"/>
<path d="M405 225l-35 95M445 225l35 95M425 235v105" stroke="#f59e0b" stroke-width="10" stroke-linecap="round" opacity=".65"/>
<circle cx="320" cy="390" r="35" fill="#2563eb"/>
</g>'''
    return '''<g transform="rotate(-4 320 250)">
<path d="M185 190h270l-35 190H220z" fill="#fff" stroke="#0f172a" stroke-opacity=".22" stroke-width="5"/>
<path d="M235 190q0-95 85-95t85 95" fill="none" stroke="#0f172a" stroke-width="16"/>
<rect x="245" y="235" width="150" height="85" rx="16" fill="#fce7f3"/>
<path d="M270 265h100M270 290h70" stroke="#be185d" stroke-width="10" stroke-linecap="round"/>
<circle cx="220" cy="170" r="28" fill="#2563eb"/><circle cx="420" cy="170" r="28" fill="#f59e0b"/>
</g>'''


def illustration(product: dict, index: int, detail: bool) -> str:
    name = escape(product["name"])
    accent = product["accent"]
    scale = 1.12 if detail else 1
    transform = f"translate(320 250) scale({scale}) translate(-320 -250)"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 480" role="img" aria-labelledby="title desc">
<title id="title">{name} synthetic vector illustration</title>
<desc id="desc">Original product-specific geometric artwork created for the demonstration catalog.</desc>
<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{accent}"/><stop offset="1" stop-color="#f8fafc"/></linearGradient></defs>
<rect width="640" height="480" rx="28" fill="url(#bg)"/>
<circle cx="{510 - (34 if detail else 0)}" cy="{92 + (34 if detail else 0)}" r="120" fill="#ffffff" opacity=".42"/>
<circle cx="110" cy="390" r="74" fill="#0f172a" opacity=".08"/>
<g transform="{transform}">{product_shape(product["slug"])}</g>
<text x="36" y="52" fill="#0f172a" font-family="system-ui, sans-serif" font-size="22" font-weight="700">{name}</text>
<text x="36" y="452" fill="#0f172a" opacity=".55" font-family="system-ui, sans-serif" font-size="14" letter-spacing="2">SYNTHETIC / VECTOR EDITION {index + 1}</text>
</svg>'''


def main() -> None:
    destination = root / "public" / "assets" / "products"
    destination.mkdir(parents=True, exist_ok=True)
    for index, product in enumerate(PRODUCTS):
        (destination / f"{product['slug']}.svg").write_text(illustration(product, index, False), encoding="utf-8")
        (destination / f"{product['slug']}-detail.svg").write_text(illustration(product, index, True), encoding="utf-8")
    print(f"Generated {len(PRODUCTS) * 2} original SVG assets")


if __name__ == "__main__":
    main()

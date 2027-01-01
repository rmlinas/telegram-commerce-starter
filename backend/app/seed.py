CATEGORIES = [
    ("stationery", "Stationery", "Notebooks, planners and everyday writing tools."),
    ("drinkware", "Drinkware", "Reusable bottles for work and travel."),
    ("carry", "Carry", "Simple bags and organizational essentials."),
    ("tech", "Tech accessories", "Small useful accessories for digital routines."),
    ("home", "Home office", "Synthetic essentials for a calm workspace."),
]


PRODUCTS = [
    {
        "slug": "cloud-notebook", "category": "stationery", "name": "Cloud Notebook",
        "description": "A lay-flat notebook with dot-grid pages for notes and plans.", "emoji": "📓", "accent": "#dbeafe",
        "options": [("Color", ["Sand", "Ink"]), ("Size", ["A5", "A4"])],
        "variants": [
            ("Sand / A5", "CLOUD-SAND-A5", 1200, 12, {"Color": "Sand", "Size": "A5"}),
            ("Sand / A4", "CLOUD-SAND-A4", 1500, 8, {"Color": "Sand", "Size": "A4"}),
            ("Ink / A5", "CLOUD-INK-A5", 1200, 5, {"Color": "Ink", "Size": "A5"}),
            ("Ink / A4", "CLOUD-INK-A4", 1500, 3, {"Color": "Ink", "Size": "A4"}),
        ],
    },
    {
        "slug": "orbit-bottle", "category": "drinkware", "name": "Orbit Bottle",
        "description": "A lightweight insulated bottle with a leak-resistant cap.", "emoji": "🧴", "accent": "#d1fae5",
        "options": [("Color", ["Mist", "Moss"]), ("Capacity", ["500 ml", "750 ml"])],
        "variants": [
            ("Mist / 500 ml", "ORBIT-MIST-500", 1800, 10, {"Color": "Mist", "Capacity": "500 ml"}),
            ("Mist / 750 ml", "ORBIT-MIST-750", 2100, 6, {"Color": "Mist", "Capacity": "750 ml"}),
            ("Moss / 500 ml", "ORBIT-MOSS-500", 1800, 4, {"Color": "Moss", "Capacity": "500 ml"}),
            ("Moss / 750 ml", "ORBIT-MOSS-750", 2100, 0, {"Color": "Moss", "Capacity": "750 ml"}),
        ],
    },
    {
        "slug": "pixel-planner", "category": "stationery", "name": "Pixel Planner",
        "description": "A compact weekly planner with reusable sticky tabs.", "emoji": "🗒️", "accent": "#ede9fe",
        "options": [], "variants": [("Standard", "PIXEL-STANDARD", 1800, 8, {})],
    },
    {
        "slug": "linen-tote", "category": "carry", "name": "Linen Tote",
        "description": "A washable everyday tote with an inner pocket.", "emoji": "👜", "accent": "#fef3c7",
        "options": [("Color", ["Natural", "Charcoal"])],
        "variants": [("Natural", "TOTE-NATURAL", 2400, 7, {"Color": "Natural"}), ("Charcoal", "TOTE-CHARCOAL", 2400, 2, {"Color": "Charcoal"})],
    },
    {
        "slug": "focus-set", "category": "tech", "name": "Focus Set",
        "description": "A synthetic desk-set bundle with a cable clip and screen cloth.", "emoji": "🎧", "accent": "#cffafe",
        "options": [], "variants": [("Everyday", "FOCUS-EVERYDAY", 1600, 15, {})],
    },
    {
        "slug": "solar-clip", "category": "tech", "name": "Solar Clip",
        "description": "A fictional key clip with a reflective detail for daily carry.", "emoji": "📎", "accent": "#ffedd5",
        "options": [("Color", ["Sun", "Slate"])],
        "variants": [("Sun", "CLIP-SUN", 700, 20, {"Color": "Sun"}), ("Slate", "CLIP-SLATE", 700, 0, {"Color": "Slate"})],
    },
    {
        "slug": "field-note-set", "category": "stationery", "name": "Field Note Set",
        "description": "Two pocket notebooks and a pencil for interviews and field work.", "emoji": "📔", "accent": "#e0e7ff",
        "options": [("Pack", ["Two notebooks", "Three notebooks"])],
        "variants": [("Two notebooks", "FIELD-TWO", 1900, 9, {"Pack": "Two notebooks"}), ("Three notebooks", "FIELD-THREE", 2600, 4, {"Pack": "Three notebooks"})],
    },
    {
        "slug": "trail-backpack", "category": "carry", "name": "Trail Backpack",
        "description": "A fictional commuter backpack with a padded laptop sleeve.", "emoji": "🎒", "accent": "#dcfce7",
        "options": [("Color", ["Forest", "Graphite"])],
        "variants": [("Forest", "TRAIL-FOREST", 5400, 5, {"Color": "Forest"}), ("Graphite", "TRAIL-GRAPHITE", 5400, 3, {"Color": "Graphite"})],
    },
    {
        "slug": "desk-lamp", "category": "home", "name": "Desk Lamp",
        "description": "A compact synthetic task light with a warm diffused beam.", "emoji": "💡", "accent": "#fef9c3",
        "options": [("Light", ["Warm", "Daylight"])],
        "variants": [("Warm", "LAMP-WARM", 3200, 6, {"Light": "Warm"}), ("Daylight", "LAMP-DAY", 3200, 2, {"Light": "Daylight"})],
    },
    {
        "slug": "weekly-reset-kit", "category": "home", "name": "Weekly Reset Kit",
        "description": "A synthetic organizer bundle for resetting a desk each week.", "emoji": "🧺", "accent": "#fce7f3",
        "options": [], "variants": [("Standard", "RESET-STANDARD", 2800, 11, {})],
    },
]


SYNTHETIC_SLUGS = {product["slug"] for product in PRODUCTS}

"""Build the bundled catalogue from pinned source exports and a local translation cache."""

import argparse
import csv
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

HOWTOCOOK = "58c1b9af7900a9489c340bca39ef94a9a62314b1"
CORPUS = "86102603bac07d79b94bc35cba5b50346798cc09"
USDA = "https://fdc.nal.usda.gov/food-details/"
ALLERGENS = {
    "peanuts": r"peanut|花生", "tree nuts": r"almond|walnut|cashew|pistachio|hazelnut|pecan|杏仁|核桃|坚果|腰果",
    "milk": r"milk|butter|cream|yogur|cheese|whey|牛奶|奶油|乳酪|酸奶|奶酪|黄油",
    "egg": r"\beggs?\b|egg white|egg yolk|mayonnaise|鸡蛋|蛋黄|蛋白", "fish": r"salmon|tuna|cod\b|fish|tilapia|trout|herring|anchov|sardine|鲑鱼|鳕鱼|鱼露|鲈鱼|沙丁鱼",
    "shellfish": r"shrimp|prawn|lobster|crab\b|crayfish|oyster|clam|mussel|scallop|虾|蟹|贝|牡蛎|蚝油",
    "soy": r"\bsoy|soya|tofu|miso|edamame|大豆|豆腐|豆浆|酱油", "sesame": r"sesame|tahini|芝麻", "wheat": r"wheat|bread|pasta|noodles|flour|小麦|小麦粉|面粉|面包|挂面|面条",
}
ALIASES = {
    "eggs": "egg", "onions": "onion", "potatoes": "potato", "tomatoes": "tomato", "carrots": "carrot",
    "apples": "apple", "lemons": "lemon", "pears": "pear", "wheat flour": "plain flour",
    "plain wheat flour": "plain flour", "white flour": "plain flour", "parsley leaves": "parsley",
    "sweet almonds": "almonds", "cooking oil": "vegetable oil", "sour cream 18%": "sour cream",
    "red bell peppers": "red bell pepper", "egg yolks": "egg yolk", "egg whites": "egg white",
    "大米": "dry rice", "米饭": "cooked rice", "生抽": "soy sauce", "酱油": "soy sauce",
    "食用油": "vegetable oil", "植物油": "vegetable oil", "鸡蛋": "egg", "全蛋": "egg",
    "白砂糖": "sugar", "白糖": "sugar", "面粉": "plain flour", "普通面粉": "plain flour",
    "小麦粉": "plain flour", "食盐": "salt", "盐": "salt", "水": "water", "清水": "water",
    "洋葱": "onion", "土豆": "potato", "马铃薯": "potato", "番茄": "tomato", "西红柿": "tomato",
    "黄油": "butter", "牛奶": "milk", "大蒜": "garlic", "蒜": "garlic", "胡萝卜": "carrot",
    "鸡胸肉": "chicken breast", "鸡腿肉": "chicken thigh", "蜂蜜": "honey", "橄榄油": "olive oil",
    "青椒": "green bell pepper", "西兰花": "broccoli", "嫩豆腐": "soft tofu", "虾仁": "shrimp",
    "小米": "millet", "绿豆": "mung beans", "红薯": "sweet potato", "糯米": "glutinous rice",
    "南瓜": "pumpkin", "花生油": "peanut oil", "芝麻油": "sesame oil", "低筋面粉": "cake flour",
    "葡萄干": "raisins", "柠檬汁": "lemon juice", "黑胡椒": "black pepper"
}
ALIASES.update({"sea salt": "salt", "fresh dill": "dill", "black peppercorns": "black pepper",
                "wine vinegar": "red wine vinegar", "dry white wine": "white wine", "rusks": "rusk toast"})
DESCRIPTIONS = {
    "egg": "Egg, whole, raw, fresh", "egg white": "Egg, white, raw, fresh", "egg yolk": "Egg, yolk, raw, fresh",
    "onion": "Onions, raw", "garlic": "Garlic, raw", "potato": "Potatoes, flesh and skin, raw",
    "tomato": "Tomatoes, red, ripe, raw, year round average", "carrot": "Carrots, raw",
    "apple": "Apples, raw, with skin (Includes foods for USDA's Food Distribution Program)", "lemon": "Lemons, raw, without peel", "pear": "Pears, raw",
    "milk": "Milk, whole, 3.25% milkfat, with added vitamin D",
    "butter": "Butter, without salt", "sugar": "Sugars, granulated", "icing sugar": "Sugars, powdered",
    "salt": "Salt, table", "black pepper": "Spices, pepper, black", "pepper": "Spices, pepper, black",
    "white pepper": "Spices, pepper, white", "olive oil": "Oil, olive, salad or cooking",
    "vegetable oil": "Oil, canola", "peanut oil": "Oil, peanut, salad or cooking", "sesame oil": "Oil, sesame, salad or cooking",
    "plain flour": "Wheat flour, white, all-purpose, unenriched", "cake flour": "Wheat flour, white, cake, enriched",
    "honey": "Honey", "sour cream": "Cream, sour, cultured", "mayonnaise": "Salad dressing, mayonnaise, regular",
    "plain yogurt": "Yogurt, plain, whole milk", "breadcrumbs": "Bread crumbs, dry, grated, plain",
    "lemon juice": "Lemon juice, raw", "vinegar": "Vinegar, distilled", "soy sauce": "Soy sauce made from soy and wheat (shoyu)",
    "parsley": "Parsley, fresh", "chives": "Chives, raw", "dill": "Dill weed, fresh", "broccoli": "Broccoli, raw",
    "leek": "Leeks, (bulb and lower leaf-portion), raw", "celeriac": "Celeriac, raw", "red bell pepper": "Peppers, sweet, red, raw",
    "green bell pepper": "Peppers, sweet, green, raw", "white cabbage": "Cabbage, raw", "cabbage": "Cabbage, raw",
    "button mushrooms": "Mushrooms, white, raw", "walnuts": "Nuts, walnuts, english", "almonds": "Nuts, almonds",
    "raisins": "Raisins, dark, seedless (Includes foods for USDA's Food Distribution Program)", "baking powder": "Leavening agents, baking powder, double-acting, straight phosphate",
    "rice": "Rice, white, long-grain, regular, raw, unenriched", "dry rice": "Rice, white, long-grain, regular, raw, unenriched",
    "cooked rice": "Rice, white, long-grain, regular, cooked, unenriched, with salt", "millet": "Millet, raw",
    "glutinous rice": "Rice, white, glutinous, unenriched, uncooked", "mung beans": "Mung beans, mature seeds, raw",
    "soft tofu": "Tofu, soft, prepared with calcium sulfate and magnesium chloride (nigari)",
    "chicken breast": "Chicken, broilers or fryers, breast, skinless, boneless, meat only, with added solution, raw",
    "chicken thigh": "Chicken, broilers or fryers, thigh, meat and skin, raw",
    "shrimp": "Crustaceans, shrimp, mixed species, raw (may contain additives to retain moisture)",
    "pumpkin": "Pumpkin, raw", "sweet potato": "Sweet potato, raw, unprepared (Includes foods for USDA's Food Distribution Program)",
    "nutmeg": "Spices, nutmeg, ground", "cinnamon": "Spices, cinnamon, ground", "ground cinnamon": "Spices, cinnamon, ground",
    "bay leaf": "Spices, bay leaf", "marjoram": "Spices, marjoram, dried", "cloves": "Spices, cloves, ground",
    "allspice": "Spices, allspice, ground", "thyme": "Thyme, fresh"
}
DESCRIPTIONS.update({
    "white wine": "Alcoholic beverage, wine, table, white", "red wine": "Alcoholic beverage, wine, table, red",
    "red wine vinegar": "Vinegar, red wine", "fresh yeast": "Leavening agents, yeast, baker's, compressed",
    "vegetable broth": "Soup, vegetable broth, ready to serve", "chicken broth": "Soup, chicken broth, ready-to-serve",
    "pork fatback": "Pork, fresh, backfat, raw", "smoked bacon": "Pork, cured, bacon, unprepared",
    "buckwheat flour": "Buckwheat flour, whole-groat", "oat flour": "Oat flour, partially debranned",
    "sauerkraut": "Sauerkraut, canned, solids and liquids", "curry powder": "Spices, curry powder",
    "mustard": "Mustard, prepared, yellow", "rusk toast": "Crackers, rusk toast", "lard": "Lard",
    "tomato paste": "Tomato products, canned, paste, without salt added (Includes foods for USDA's Food Distribution Program)",
    "parmesan cheese": "Cheese, parmesan, hard", "whipping cream": "Cream, fluid, heavy whipping",
    "beetroot": "Beets, raw", "zucchini": "Squash, summer, zucchini, includes skin, raw",
    "spring onion": "Onions, spring or scallions (includes tops and bulb), raw",
    "cooked salmon": "Fish, salmon, Atlantic, farmed, cooked, dry heat",
    "cooked cod": "Fish, cod, Atlantic, cooked, dry heat",
    "cooked quinoa": "Quinoa, cooked",
    "cooked broccoli": "Broccoli, cooked, boiled, drained, without salt",
    "baked sweet potato": "Sweet potato, cooked, baked in skin, flesh, without salt",
    "cooked ground beef": "Beef, ground, 90% lean meat / 10% fat, crumbles, cooked, pan-browned",
    "cooked brown rice": "Rice, brown, long-grain, cooked (Includes foods for USDA's Food Distribution Program)",
    "yellow pepper": "Peppers, sweet, yellow, raw",
    "canned tuna": "Fish, tuna, light, canned in water, without salt, drained solids",
    "cooked whole wheat pasta": "Pasta, whole-wheat, cooked (Includes foods for USDA's Food Distribution Program)",
    "cucumber": "Cucumber, with peel, raw",
    "plain greek yogurt": "Yogurt, Greek, plain, lowfat",
    "cooked turkey": "Turkey, whole, breast, meat only, cooked, roasted",
    "avocado": "Avocados, raw, all commercial varieties",
    "firm tofu": "Tofu, firm, prepared with calcium sulfate and magnesium chloride (nigari)",
    "cooked edamame": "Soybeans, green, cooked, boiled, drained, without salt",
    "cooked lentils": "Lentils, mature seeds, cooked, boiled, without salt",
    "spinach": "Spinach, raw", "banana": "Bananas, raw",
    "cooked black beans": "Beans, black, mature seeds, cooked, boiled, without salt",
    "cooked corn": "Corn, sweet, yellow, cooked, boiled, drained, without salt",
    "cooked chicken breast": "Chicken, broilers or fryers, breast, meat only, cooked, roasted",
    "cooked millet": "Millet, cooked", "cooked pumpkin": "Pumpkin, cooked, boiled, drained, without salt",
    "boiled egg": "Egg, whole, cooked, hard-boiled",
    "unsweetened soymilk": "Soymilk (all flavors), unsweetened, with added calcium, vitamins A and D",
    "cooked pork loin": "Pork, fresh, loin, tenderloin, separable lean only, cooked, roasted",
    "bok choy": "Cabbage, chinese (pak-choi), raw", "napa cabbage": "Cabbage, chinese (pe-tsai), raw",
    "cooked egg noodles": "Noodles, egg, cooked, enriched, with added salt",
    "cooked carrot": "Carrots, cooked, boiled, drained, without salt", "cooked shiitake": "Mushrooms, shiitake, cooked, without salt",
    "cooked mung beans": "Mung beans, mature seeds, cooked, boiled, without salt",
    "cooked sticky rice": "Rice, white, glutinous, unenriched, cooked",
    "cooked ground pork": "Pork, ground, 84% lean / 16% fat, cooked, crumbles",
    "ginger": "Ginger root, raw", "celery": "Celery, raw", "eggplant": "Eggplant, raw", "lotus root": "Lotus root, raw",
    "green beans": "Beans, snap, green, raw", "cooked peas": "Peas, green, cooked, boiled, drained, without salt",
    "roasted peanuts": "Peanuts, all types, dry-roasted, without salt",
})
ZERO = {"water", "salt", "sparkling water", "boiling water", "tap water"}
SEASONINGS = {
    "salt", "black pepper", "pepper", "white pepper", "bay leaf", "parsley", "chives", "dill", "nutmeg",
    "cinnamon", "ground cinnamon", "marjoram", "cloves", "allspice", "thyme"
}
METHODS = (
    ("蒸", r"steam|蒸"), ("烤", r"bak[eing]|roast|oven|烤"), ("煎炒", r"fry|fried|saute|sauté|煎|炒"),
    ("煮炖", r"boil|stew|simmer|brais|煮|炖|汤|粥|焖"), ("凉拌", r"salad|cold|凉拌|沙拉")
)
DISPLAY_NAMES = {
    "bread crumbs": "面包糠", "breadcrumbs": "面包糠", "long-grain rice": "长粒米", "wheat flour": "小麦粉",
    "plain flour": "普通面粉", "plain wheat flour": "普通小麦粉", "milk": "牛奶", "chicken breast": "鸡胸肉",
    "egg": "鸡蛋", "eggs": "鸡蛋", "egg white": "蛋清", "egg whites": "蛋清", "egg yolk": "蛋黄",
    "egg yolks": "蛋黄", "potato": "土豆", "potatoes": "土豆", "salt": "盐", "sugar": "白糖",
    "olive oil": "橄榄油", "vegetable oil": "植物油", "butter": "黄油", "onion": "洋葱", "onions": "洋葱",
    "water": "水", "soy sauce": "酱油", "garlic": "大蒜", "black pepper": "黑胡椒", "lemon juice": "柠檬汁",
    "tomato": "番茄", "tomatoes": "番茄", "red bell pepper": "红甜椒", "sour cream": "酸奶油",
    "fresh dill": "鲜莳萝", "parsley": "欧芹", "fresh yeast": "鲜酵母", "potato starch": "马铃薯淀粉",
    "smoked bacon": "烟熏培根", "baking powder": "泡打粉", "lard": "猪油", "sauerkraut": "发酵卷心菜",
}
VERIFIED_TITLES = {
    "plwb:10140": "香煎焖米饭", "plwb:12169": "西里西亚酸菜土豆泥", "plwb:12877": "波兰蒸酵母团",
    "plwb:12895": "经典法式煎蛋卷", "plwb:13055": "波兰土豆饼", "plwb:14353": "鸡蛋土豆沙拉",
    "plwb:19360": "西班牙番茄炒蛋", "plwb:20920": "水波蛋", "plwb:21723": "酸奶油洋葱焗土豆",
    "plwb:22024": "波兰薄煎饼", "plwb:31883": "空心烤蛋奶小面包", "plwb:4644": "自制千层面皮",
    "plwb:61664": "波兰牛奶面疙瘩汤", "plwb:6260": "波兰西葫芦汤", "plwb:6268": "波兰蘑菇汤",
    "plws:1081063": "布里欧修小面包", "plws:39479": "手切鸡蛋面", "plws:42501": "熟胡萝卜洋葱沙拉",
    "plws:45000": "波兰油渣炒面粥", "plws:45020": "家常煎蛋卷", "plws:45021": "经典波兰炒蛋",
    "plws:499647": "波兰黄油炒蛋", "plws:499842": "黄油单面煎蛋", "plws:499843": "酸奶油焖蛋",
    "plws:501831": "奶酪泡芙圈烤蛋", "plws:502915": "俄式蓬松烤蛋", "plws:543021": "洋葱煎土豆",
    "plws:546709": "燕麦粉土豆煎饼", "plws:546710": "燕麦粉裹烤土豆", "plws:546712": "金黄整颗烤土豆",
    "plws:546719": "焖土豆馅洋葱", "plws:580456": "波兰烫面荞麦薄饼", "plws:580457": "波兰小麦薄饼",
}


def normalized(text):
    text = unicodedata.normalize("NFKC", text).casefold().strip()
    return re.sub(r"\s+", " ", text)


def canonical(text):
    name = normalized(text)
    return ALIASES.get(name, name)


def method_of(title, steps):
    for content in (title, " ".join(steps)):
        found = next((label for label, match in METHODS if re.search(match, content, re.I)), None)
        if found:
            return found
    return "其他"


def allergens_of(text):
    labels = {"peanuts": "花生", "tree nuts": "坚果", "milk": "奶", "egg": "蛋", "fish": "鱼",
              "shellfish": "甲壳贝类", "soy": "大豆", "sesame": "芝麻", "wheat": "小麦"}
    tags = [key for key, pattern in ALLERGENS.items() if re.search(pattern, text, re.I)]
    return tags + [labels[key] for key in tags]


class Nutrition:
    def __init__(self, archive):
        self.rows = {}
        self.parts = defaultdict(dict)
        with zipfile.ZipFile(archive) as zipped:
            def table(name):
                path = next(path for path in zipped.namelist() if path.endswith("/" + name + ".csv"))
                return csv.DictReader(io.TextIOWrapper(zipped.open(path), encoding="utf-8-sig"))

            self.foods = {normalized(row["description"]): row["fdc_id"] for row in table("food")}
            for row in table("food_nutrient"):
                if row["nutrient_id"] in {"1008", "1003"} and row["amount"]:
                    self.rows.setdefault(row["fdc_id"], {})[row["nutrient_id"]] = float(row["amount"])
            units = {row["id"]: row["name"] for row in table("measure_unit")}
            for row in table("food_portion"):
                if not row["amount"] or not row["gram_weight"] or float(row["amount"]) <= 0:
                    continue
                description = normalized(units.get(row["measure_unit_id"], "") + " " + row["modifier"])
                relative = float(row["gram_weight"]) / float(row["amount"])
                for label, keyword in (("cup", r"\bcup\b"), ("tbsp", r"\btbsp\b|\btablespoon\b"),
                                       ("tsp", r"\btsp\b|\bteaspoon\b"), ("clove", r"\bclove\b"),
                                       ("slice", r"\bslice\b"), ("large", r"\blarge\b"),
                                       ("medium", r"(?:(?:head|potato|fruit),?\s+)?medium\b"),
                                       ("small", r"(?:(?:head|potato|fruit),?\s+)?small\b"),
                                       ("whole", r"fruit\b|leek\b")):
                    if re.match(keyword, description) or re.match(r"undetermined " + keyword, description):
                        self.parts[row["fdc_id"]].setdefault(label, relative)

    def estimate(self, ingredients, servings):
        energy = protein = 0
        sources = set()
        if not servings:
            return None, None, []
        for ingredient in ingredients:
            name = canonical(ingredient["key"])
            if name in ZERO:
                continue
            qty, unit = ingredient.get("qty"), ingredient.get("unit")
            if (qty is None or unit in {"pinch", "to_taste"}) and name in SEASONINGS:
                continue
            fdc_id = self.foods.get(normalized(DESCRIPTIONS.get(name, name)))
            nutrients = self.rows.get(fdc_id, {})
            if fdc_id is None or "1008" not in nutrients or "1003" not in nutrients or qty is None:
                return None, None, []
            measures = self.parts[fdc_id]
            measured = {"g": 1, "kg": 1000, "clove": measures.get("clove"), "slice": measures.get("slice")}
            if name in {"egg", "egg white", "egg yolk"}:
                measured["pcs"] = measures.get("large")
            if name in {"onion", "carrot", "tomato", "potato", "apple", "lemon", "pear", "leek", "white cabbage",
                        "cabbage", "red bell pepper", "green bell pepper", "sweet potato", "zucchini"}:
                portion_size = next((candidate for candidate in ("small", "medium", "large")
                                     if re.search(r"\b" + candidate + r"\b", ingredient.get("note", ""), re.I)), "medium")
                measured["pcs"] = measures.get(portion_size) or measures.get("whole")
            cup = measures.get("cup")
            measured.update({"tbsp": measures.get("tbsp") or (cup / 16 if cup else None),
                             "tsp": measures.get("tsp") or (cup / 48 if cup else None),
                             "ml": cup / 236.59 if cup else None, "l": cup * 1000 / 236.59 if cup else None})
            grams = measured.get(unit)
            if not grams:
                return None, None, []
            energy += nutrients["1008"] * grams * qty / 100
            protein += nutrients["1003"] * grams * qty / 100
            sources.add(USDA + fdc_id + "/nutrients")
        if energy <= 0:
            return None, None, []
        return round(energy / servings, 1), round(protein / servings, 1), sorted(sources)


def read_jsonl(path):
    with path.open(encoding="utf-8") as file:
        for line in file:
            if line.strip():
                yield json.loads(line)


def translated(text, translations, keep_numbers=False):
    if not text:
        return ""
    value = translations.get(text, "").strip()
    if (not value or "\u2047" in value or re.search(r"([\u3400-\u9fff])\1{3,}", value)
            or not re.search(r"[\u3400-\u9fff]", value)
            or (keep_numbers and sorted(re.findall(r"\d+", value)) != sorted(re.findall(r"\d+", text)))):
        return text
    return value


def assemble(identifier, title, ingredients, steps, servings, minutes, cuisine, method, category, tags, source, nutrition, originals=None):
    signature = frozenset(canonical(item["key"]) for item in ingredients if canonical(item["key"]) not in ZERO | SEASONINGS)
    if not title or not servings or not steps or not signature or not any(item.get("qty") for item in ingredients):
        return None
    slots = {
        "breakfast": ["breakfast"], "lunch": ["lunch", "dinner"], "dinner": ["lunch", "dinner"],
        "snack": [], "dessert": [], "drink": [],
    }.get(category, [])
    if "校园快手" not in tags and minutes is not None and minutes <= 30 and slots:
        tags.append("校园快手")
    calories, protein, sources = nutrition.estimate(ingredients, servings)
    names = "；".join(item["display"] for item in ingredients)
    entry = {
        "id": identifier, "name": title, "slots": slots, "ingredients": names, "steps": steps,
        "servings": servings, "minutes": minutes, "cuisine": cuisine, "method": method, "tags": sorted(set(tags)),
        "allergens": allergens_of(names + " " + " ".join(item["key"] for item in ingredients)),
        "calories": calories, "protein": protein, "source": source, "nutritionSources": sources,
        "ingredientAmounts": [{key: item.get(key) for key in ("key", "display", "qty", "unit")} for item in ingredients],
    }
    if originals:
        entry["originalName"], entry["originalIngredients"], entry["originalSteps"] = originals
    return entry, (method, signature)


def open_corpus(cache, nutrition):
    translations = dict(read_jsonl(cache / "zh-translations.jsonl"))
    text = {row["id"]: row for row in read_jsonl(cache / "en.jsonl")}
    units = {"g": "克", "kg": "千克", "ml": "毫升", "l": "升", "tsp": "茶匙", "tbsp": "汤匙",
             "pcs": "个", "pinch": "一撮", "clove": "瓣", "bunch": "把", "slice": "片"}
    for row in read_jsonl(cache / "recipes.jsonl"):
        identifier = row["id"]
        words = text.get(identifier)
        if not words or len(words["ingredients"]) != len(row["ingredients"]):
            continue
        provenance = row["provenance"]
        if provenance.get("license") != "CC-BY-SA-4.0":
            continue
        ingredients = []
        for item, labels in zip(row["ingredients"], words["ingredients"]):
            name = labels["name"]
            zh = DISPLAY_NAMES.get(name.casefold()) or translated(name, translations)
            qty, unit = item["qty"], item["unit"]
            amount = f"{qty:g} {units.get(unit, unit)}" if qty is not None else "适量" if unit == "to_taste" else ""
            note = translated(labels.get("note"), translations, keep_numbers=True)
            display = " ".join(part for part in (zh, amount, f"（{note}）" if note else "") if part)
            ingredients.append({"key": name, "display": display, "qty": qty, "unit": unit, "note": labels.get("note") or ""})
        original_title = words["name"]
        title = VERIFIED_TITLES.get(identifier) or translated(original_title, translations)
        if title == original_title:
            title = f"食谱原名 · {original_title}"
        steps = [translated(step, translations, keep_numbers=True) for step in words["steps"]]
        tags = ["素食"] if any(tag in {"vegetarian", "vegan"} for tag in row["tags"]) else []
        if (row.get("dish_type") in {"salad", "soup"} or "salad" in original_title.lower()):
            tags.append("轻食简餐")
        if row.get("dish_type") in {"soup", "stew"}:
            tags.append("暖胃养生")
        times = row.get("time_min", {})
        minute_parts = [x for x in (times.get("prep"), times.get("cook")) if isinstance(x, (int, float))]
        source = {
            "url": provenance["url"], "title": provenance["title"], "credit": provenance["attribution"],
            "revision": str(provenance.get("revision") or CORPUS), "license": "CC-BY-SA-4.0", "translated": True,
            "historyUrl": provenance.get("history_url"), "changes": "Structured by Open Recipe Corpus; translated and indexed for Guardian Health."
        }
        packed = assemble("wiki-" + identifier.replace(":", "-"), title, ingredients, steps, row["servings"],
                          sum(minute_parts) if minute_parts else None, row.get("cuisine") or "其他菜系",
                          method_of(original_title, words["steps"]), row["category"], tags, source, nutrition,
                          (original_title, [item["name"] for item in words["ingredients"]], words["steps"]))
        if packed:
            yield packed


def howtocook(cache, nutrition):
    def section(text, key):
        match = re.search(r"^##\s+" + key + r"[^\n]*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S)
        return match.group(1) if match else ""

    with zipfile.ZipFile(cache / "howtocook.zip") as files:
        for path in files.namelist():
            if "/dishes/" not in path or not path.endswith(".md") or "/template/" in path:
                continue
            text = files.read(path).decode("utf-8-sig")
            title = re.sub("的做法$", "", Path(path).stem)
            amounts = section(text, "计算")
            lines = re.findall(r"^\s*[-*]\s+(.+)", amounts, re.M)
            steps = re.findall(r"^\s*(?:\d+[.)]|-)\s+(.+)", section(text, "(?:操作|步骤|烹饪)"), re.M)
            serves = re.search(r"(?:每|制作|可做|约|共|供)\s*(\d+)\s*(?:人份|份|人)", amounts)
            servings = int(serves.group(1)) if serves else 1 if re.search(r"一[份人]|1\s*[份人]|[×*]\s*份数", amounts) else None
            if not servings or servings > 40:
                continue
            ingredients = []
            for line in lines:
                line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line).strip()
                match = re.match(r"^([^\d:：，,]+?)\s*[:：，,]?\s*(\d+(?:\.\d+)?)\s*(kg|g|ml|克|千克|毫升|个|瓣)(?![a-z])", line, re.I)
                if match:
                    key, quantity, unit = match.groups()
                    code = {"克": "g", "千克": "kg", "毫升": "ml", "个": "pcs", "瓣": "clove"}.get(unit, unit.lower())
                    ingredients.append({"key": key, "display": line, "qty": float(quantity), "unit": code})
                elif line:
                    ingredients.append({"key": re.split(r"[ （(:：，,]", line)[0], "display": line, "qty": None, "unit": "to_taste"})
            subpath = path.split("/", 1)[1]
            category = "breakfast" if "/breakfast/" in path else "dessert" if "/dessert/" in path else "drink" if "/drink/" in path else "lunch"
            tags = ["中式家常"]
            if "/vegetable/" in path:
                tags.append("轻食简餐")
            if "/soup/" in path:
                tags.append("暖胃养生")
            if category == "breakfast":
                tags.append("校园快手")
            time = re.search(r"(?:约|耗时|需|大约)\s*(\d+)\s*分钟", text[:700])
            source = {"url": f"https://github.com/Anduin2017/HowToCook/blob/{HOWTOCOOK}/{quote(subpath)}",
                      "title": title, "credit": "HowToCook 贡献者", "revision": HOWTOCOOK, "license": "Unlicense"}
            identifier = "htc-" + hashlib.sha256(subpath.encode()).hexdigest()[:16]
            packed = assemble(identifier, title, ingredients, steps, servings, int(time.group(1)) if time else None,
                              "中式家常", method_of(title, steps), category, tags, source, nutrition)
            if packed:
                yield packed


def curated_meals(nutrition, cache, chinese=False):
    source = {"url": "", "title": "定量餐食", "credit": "Guardian of Your Health 原创搭配",
              "revision": "1", "license": "原创"}
    filename = "chinese-meals.json" if chinese else "curated-meals.json"
    records = json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
    references = {
        "scallion-egg-pancake": "葱油饼", "soft-steamed-egg-rice": "蒸水蛋", "soy-flower-roll": "蒸花卷",
        "gongbao-rice": "宫保鸡丁", "ginger-scallion-chicken": "姜葱捞鸡", "steamed-ginger-cod-rice": "清蒸鲈鱼",
        "tomato-rice-egg-tofu": "西红柿炒鸡蛋", "homestyle-potato-egg": "酸辣土豆丝", "three-fresh-rice": "地三鲜",
        "corn-soy-egg": "水煮玉米",
    }
    with zipfile.ZipFile(cache / "howtocook.zip") as archive:
        reference_paths = {Path(path).stem: path.split("/", 1)[1] for path in archive.namelist() if "/dishes/" in path and path.endswith(".md")}
    for slug, title, slot, method, minutes, tags, items, steps in records:
        ingredients = [{"key": key, "display": f"{name} {grams} 克", "qty": grams, "unit": "g"}
                       for name, key, grams in items]
        provenance = dict(source)
        original = references.get(slug)
        if original in reference_paths:
            provenance["referenceUrl"] = f"https://github.com/Anduin2017/HowToCook/blob/{HOWTOCOOK}/{quote(reference_paths[original])}"
            provenance["referenceLabel"] = f"HowToCook · {original}（做法参考）"
        packed = assemble(("chinese-" if chinese else "curated-") + slug, title, ingredients, steps, 1, minutes,
                          "中式家常" if chinese else "原创搭配", method, slot, tags, provenance, nutrition)
        if packed is None or packed[0]["calories"] is None:
            raise ValueError(f"Curated meal {slug} must have complete nutrition inputs")
        yield packed


def build(cache):
    nutrition = Nutrition(cache / "nutrition.zip")
    entries, titles, signatures = [], set(), set()
    for collection in (curated_meals(nutrition, cache, chinese=True), curated_meals(nutrition, cache),
                       howtocook(cache, nutrition), open_corpus(cache, nutrition)):
        for recipe, signature in collection:
            title = re.sub(r"[\W_]+", "", normalized(recipe.get("originalName", recipe["name"])))
            # Highly distinctive multi-ingredient preparations are compared across alternate titles.
            if title in titles or (len(signature[1]) >= 3 and signature in signatures):
                continue
            titles.add(title)
            signatures.add(signature)
            entries.append(recipe)
    return entries


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent.parent / "src/renderer/public/meal-recipes.json")
    args = parser.parse_args()
    recipes = build(args.source_dir)
    summary = {
        "total": len(recipes),
        "with_nutrition": sum(row["calories"] is not None for row in recipes),
        "by_slot": Counter(slot for row in recipes for slot in row["slots"]),
        "nutrition_by_slot": Counter(slot for row in recipes if row["calories"] is not None for slot in row["slots"]),
        "sources": Counter(row["source"]["license"] for row in recipes),
    }
    print(json.dumps(summary, ensure_ascii=True))
    if len(recipes) < 1500:
        raise SystemExit("Fewer than 1,500 unique qualifying recipes")
    args.output.write_text(json.dumps(recipes, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

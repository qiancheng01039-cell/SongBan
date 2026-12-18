"""Build the installed Chinese collection from the user's lists and mapped cooking facts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT.parent / "src/renderer/public"
FOOD_COMMIT = "02a54789f23bad9790d5c66b8cc10916e084afa8"
FOOD_URL = f"https://github.com/Jiayu-zheng1/EveryDay_Food/tree/{FOOD_COMMIT}"
FACTS_URL = "https://counterfactual-recipe-generation.github.io/dataset_en.html"
LUNCH_DINNER = ("lunch", "dinner")
EDIT_REFERENCES = {
    "白果腐竹粥": "https://www.samr.gov.cn/spcjs/yjjl/art/2022/art_6b42cdb8f21c418c9095cdea89efca9a.html",
    "麻辣螺蛳": "https://www.yiyang.gov.cn/sjkzx/4505/40986/content_1974996.html",
    "五香螺蛳": "https://www.yiyang.gov.cn/sjkzx/4505/40986/content_1974996.html",
    "老友粉": "https://gx.people.com.cn/n2/2024/0430/c390645-40830297.html",
    "公安锅盔": "https://tw.wust.edu.cn/info/1391/162622.htm",
    "柳州螺蛳粉": "https://www.ihchina.cn/project_details/23595/",
    "豆浆": "https://www.kzzq.gov.cn/jczwgkpt/jczwgkbzmlyssqk/spypjg_21529/ssqk/202408/t20240801_871604.html",
}
ALIASES = (
    "煎饼果子/天津煎饼馃子/天津煎饼果子", "炸酱面/老北京炸酱面", "担担面/四川担担面",
    "番茄炒蛋/番茄炒鸡蛋/西红柿炒蛋/西红柿炒鸡蛋", "葱花鸡蛋饼/葱花蛋饼", "葱油拌面/葱油面",
    "蒸蛋羹/鸡蛋羹/蒸鸡蛋羹/水蒸蛋/蒸水蛋", "圆馒头/白馒头/白面馒头", "皮蛋/松花蛋",
    "拍黄瓜/凉拌黄瓜/蒜泥黄瓜", "白灼花甲/白灼蛤蜊", "酸辣土豆丝/醋溜土豆丝",
    "拔丝红薯/拔丝地瓜", "鲫鱼豆腐汤/豆腐鲫鱼汤", "紫菜蛋花汤/紫菜鸡蛋汤",
    "西红柿牛腩面/番茄牛腩面", "番茄炖牛腩/牛腩炖番茄/西红柿炖牛腩", "番茄牛肉汤/牛肉番茄汤",
    "番茄蛋汤/番茄鸡蛋汤/西红柿鸡蛋汤", "番茄豆腐汤/西红柿豆腐汤", "番茄鸡蛋面/西红柿鸡蛋面",
    "米酒汤圆/酒酿汤圆", "糯米烧麦/糯米烧卖", "水煮鸡蛋/水煮蛋",
    "鸡蛋炒粉/鸡蛋炒米粉", "肉丝炒粉/肉丝炒米粉", "芹菜香干/芹菜炒香干",
    "排骨玉米煲/玉米排骨煲", "排骨莲藕煲/莲藕排骨煲", "排骨山药煲/山药排骨煲",
    "豆角炖肉/猪肉炖豆角", "冰糖银耳羹/银耳羹", "卤水鸭掌/卤鸭掌", "南瓜粥/大米南瓜粥",
    "鸽子汤/清炖乳鸽", "虾仁粥/鲜虾粥", "菜肉大馄饨/菜肉馄饨", "鲜肉小馄饨/小馄饨",
    "冬瓜海带排骨汤/海带冬瓜排骨汤", "油麦菜炒豆豉/豆豉油麦菜", "咸鸭蛋/咸蛋",
    "甜豆花/甜豆腐脑", "咸豆花/咸豆腐脑", "姜枣汤/红枣生姜汤", "白吉馍/白吉饼",
    "菜心白灼/白灼菜心", "猪蹄炖黄豆/猪蹄黄豆汤/黄豆猪蹄汤", "炒红薯叶/清炒红薯叶",
    "姜汁撞奶/姜撞奶", "糯米糍粑/糯米糍粑块", "肉夹馍/腊汁肉夹馍", "腊肉炒饭/腊味炒饭",
    "粉蒸肉/米粉蒸肉", "鲜肉小笼包/小笼包", "三鲜馄饨/三鲜云吞", "蒸虾饺/水晶虾饺",
    "白灼基围虾/基围虾", "干煸四季豆/干煸豆角", "白粥/大米粥", "红烧鸡/红烧鸡块",
    "猪肚白胡椒汤/白胡椒猪肚汤", "西湖牛肉羹/西湖牛肉汤", "红烧巴沙鱼/红烧巴沙鱼块",
)


def norm(value):
    value = unicodedata.normalize("NFKC", value).strip().casefold()
    return re.sub(r"[\s·！!、：:，,。《》'\"·]+", "", value).replace("蒜苔", "蒜薹")


ALIAS_TO_KEY = {norm(name): norm(group.split("/")[0]) for group in ALIASES for name in group.split("/")}


def canonical(name):
    key = norm(name)
    return ALIAS_TO_KEY.get(key, key)


@dataclass
class Dish:
    names: list[str] = field(default_factory=list)
    slots: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)

    @property
    def name(self):
        return self.names[0]


def parse_lists(first, second):
    dishes = {}

    def add(name, category, slots, line, note=""):
        name = name.strip()
        dish = dishes.setdefault(canonical(name), Dish())
        if name not in dish.names:
            dish.names.append(name)
        dish.slots.update(slots)
        dish.tags.add(category)
        dish.lines.append(line)
        if note and note not in dish.notes:
            dish.notes.append(note)

    slot = None
    heading = None
    first_count = 0
    for line in map(str.strip, first.read_text(encoding="utf-8-sig").splitlines()):
        main = re.match(r"^([一二三])、", line)
        section = re.match(r"^\d+\.\s+([^（]+)（", line)
        if main:
            slot = {"一": "breakfast", "二": "lunch", "三": "dinner"}[main[1]]
            heading = None
        elif section:
            heading = section[1]
        elif heading and "、" in line and not line.startswith(("需要", "如果")):
            for name in line.split("、"):
                first_count += 1
                add(name, heading, (slot,), f"清单一 #{first_count}")

    heading = None
    indices = []
    for line in map(str.strip, second.read_text(encoding="utf-8-sig").splitlines()):
        section = re.match(r"^[一二三四五六七八九]、([^（]+)（", line)
        item = re.match(r"^(\d+)\.\s+(.+?)——(.+)$", line)
        if section:
            heading = section[1]
        elif heading and item:
            index, name, note = item.groups()
            indices.append(int(index))
            slots = ("breakfast",) if heading == "早餐类" else () if heading == "小吃甜点类" else LUNCH_DINNER
            add(name, heading, slots, f"清单二 #{index}", note)
    if first_count != 1000 or indices != list(range(1, 401)):
        raise ValueError(f"Unexpected input counts: {first_count}, {len(indices)}")
    return dishes, add


def examples(dishes, add):
    entries = {}
    for filename, origin in (("submitted-recipe-examples.txt", "用户提供的详细示例"), ("submitted-recipe-edits.txt", "家庭版手工整理")):
        for line in (ROOT / filename).read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            name, method, minutes, ingredients, steps = line.split("|", 4)
            key = canonical(name)
            if key not in dishes:
                slots = ("breakfast",) if name in {"葱油饼", "皮蛋瘦肉粥", "鲜肉小馄饨", "韭菜盒子"} else LUNCH_DINNER
                if name in {"双皮奶", "拔丝地瓜"}:
                    slots = ()
                add(name, "详细示例", slots, origin)
            dish = dishes[key]
            if origin == "用户提供的详细示例":
                dish.tags.add("详细示例")
            if name not in dish.names:
                dish.names.append(name)
            entries[key] = (method, int(minutes), ingredients.split("；"), steps.split("※"), origin)
    return entries


MATERIAL = re.compile(r"(?:\d+(?:\.\d+)?(?:\s*[~～至/\-—]\s*\d+(?:\.\d+)?)?|半|[一两二三四五六七八九十]+)\s*(?:小?汤勺|大勺|茶匙|汤匙|小勺|平勺|毫升|公斤|千克|克|斤|两|杯|袋|块|个|只|枚|粒|瓣|根|段|小把|把|颗|片|勺|条|朵|碗|滴|撮|罐|头|g|ml|kg|l)(?![A-Za-z])", re.I)
SEASON = re.compile(r"油|盐|糖|胡椒|酱油|生抽|老抽|蚝油|辣椒|桂皮|花椒|八角|鸡精|味精|料酒|芝麻|香叶|姜|料酱|辣酱|淀粉|蒜|醋|月桂|十三香|五香粉|孜然|小葱|香葱|葱花|冰糖|蜂蜜|水$")
TIME = re.compile(r"(?<![\d:])(?:[1-9]\d{0,2}(?:\.\d+)?(?:\s*[～~—至-]\s*\d{1,3}(?:\.\d+)?)?|半|[一两二三四五六七八九十]+)\s*(?:个?小时|分钟|秒钟?|小時)")
TEMP = re.compile(r"\d{2,3}\s*(?:[～~—至-]\s*\d{2,3}\s*)?(?:℃|°C|摄氏度|度(?!角))")
SIZE = re.compile(r"\d+(?:\.\d+)?\s*(?:[～~—至-]\s*\d+(?:\.\d+)?\s*)?(?:厘米|毫米|cm|mm)")
FIRE = re.compile(r"中小火|中大火|文火|旺火|小火|大火|中火|微火")
TAG = re.compile(r"^[【\[（(].+[】\]）)]$|^(?:主料|辅料|调料|面团|汤料|装饰|内馅|外皮|酱汁|腌料|水油皮|油酥|勾芡|馅料)[:：\s]*$")


def clean_material(raw):
    text = re.sub(r"\s+", " ", str(raw)).strip(" -，、:：◆●。")
    if not text or len(text) > 85 or TAG.fullmatch(text):
        return None
    text = re.sub(r"^(主料|辅料|调料|面团|腌料|汤底|配菜|调味)[\s:：]+", "", text)
    amount = MATERIAL.search(text)
    if not amount:
        name = re.sub(r"[\s:：]*(?:适量|少许|随意|若干|备用|按口味|一些|一点).*$", "", text).strip()
        return (name, "") if 0 < len(name) <= 24 else None
    if amount.start() == 0:
        name = text[amount.end():].strip(" ：:（）()")
    else:
        name = text[:amount.start()].strip(" ：:（）()约")
    name = re.sub(r"[（(][^）)]*[）)]", "", name).strip()
    if not name or len(name) > 25:
        return None
    return name, re.sub(r"\s+", "", amount[0]).replace("kg", "千克").replace("ml", "毫升").replace("g", "克")


def ingredient_defaults(name, primary):
    if name in {"清水", "水", "高汤", "清汤", "温水"}:
        return "按步骤加"
    for pattern, value in (
        (r"酱油|生抽|料酒|米醋|陈醋", "10 毫升"), (r"老抽|香油|麻油", "5 毫升"),
        (r"盐|鸡精|味精|胡椒|花椒粉|十三香|白胡椒", "2 克"), (r"辣椒粉|辣椒|花椒", "3 克"),
        (r"白糖|冰糖|红糖|淀粉", "8 克"), (r"食用油|植物油|玉米油|色拉油", "15 克"),
        (r"姜|蒜|葱|香菜", "8 克"), (r"香料|桂皮|八角|香叶", "2 克"),
        (r"蚝油|豆瓣|豆豉|调味酱", "12 克"), (r"鸡蛋|鸭蛋|皮蛋", "2 个"),
        (r"木耳|腐竹|粉丝", "25 克（干品）"), (r"干香菇|虾皮|紫菜|干贝", "10 克（干品）"),
        (r"干面|米粉|面条|挂面", "180 克"), (r"面粉|糯米粉|大米|糯米", "180 克"),
        (r"肘|整鸡|全鸡|鱼头|鲈鱼|鲤鱼|鲫鱼|黄鱼", "1 个或 1 条（约 500 克）"),
    ):
        if re.search(pattern, name):
            return value
    return "220 克" if primary else "90 克"


def split_material(raw):
    return re.split(r"[、；;]", raw) if "、" in raw or "；" in raw else [raw]


def materials(values):
    items = {}
    for raw in values:
        for piece in split_material(raw):
            item = clean_material(piece)
            if item and (item[0] not in items or not items[item[0]]):
                items[item[0]] = item[1]
    result = []
    for name, amount in items.items():
        result.append((name, amount or ingredient_defaults(name, not result), bool(amount)))
    return result


ACTIONS = (
    ("泡发", r"泡发|浸泡|泡软|泡开|泡涨|提前.*?泡"),
    ("处理", r"去皮|去骨|去鳞|去刺|去筋|去籽|去核|去腥线|去虾线|剥壳|剔骨|开背|剪去|修去"),
    ("切配", r"切丝|切末|切片|切块|切丁|切条|切碎|切段|切圈|切成|剁碎|斜切|滚刀|剁成|撕成|拍碎|拍开|拍扁|码味|划刀"),
    ("腌制", r"腌制|腌.?入味|腌\d|腌个|腌一|腌一下|腌好|上浆|抓腌|码味"),
    ("和面", r"和面|揉面|揉成.{0,8}团|面揉|揉匀|面团.{0,5}揉|搅成.{0,8}糊|面絮|打成.{0,4}糊|搅.{0,4}无干粉"),
    ("发酵", r"发酵|醒发|醒面|发至|醒\d|醒一会|放温暖处"),
    ("整形", r"擀面|擀成|擀薄|擀开|擀圆|卷成|卷起|包馅|包上|捏紧|包起|撒馅|包入|分成剂子|对折|收口|整形|搓长|搓成"),
    ("调馅", r"肉馅|调馅|拌馅|馅料|搅拌上劲|搅打上劲"),
    ("酱汁", r"调.{0,4}[汁酱]|酱汁.{0,5}搅|碗汁|水和淀粉|汁调|加.{0,7}兑|腌料.{0,5}拌"),
    ("焯水", r"焯水|焯烫|汆烫|汆水|飞水|过水.*?捞|煮.{0,6}捞出|撇.{0,2}(?:浮沫|血沫)"),
    ("煎香", r"煎制|煎到|煎至|煎.{0,8}分钟|[锅炉]煎|烙熟|烙至|烙.{0,8}分钟|两面金黄|翻面|煎一下"),
    ("炒制", r"翻炒|爆炒|炒香|煸炒|煸出|炒熟|炒匀|炒制|滑炒|炒至|炒到|爆香|干炒|焙炒|下锅炒"),
    ("炸制", r"油炸|复炸|下锅炸|炸至|炸到|炸熟|炸制|油温.{0,16}炸|过油"),
    ("烤制", r"烤箱|烤制|入炉|烤至|烤.{0,6}分钟|空气炸锅|烘烤"),
    ("上汽蒸", r"大火蒸|蒸至|上锅蒸|蒸锅|水开.{0,6}蒸|蒸熟|蒸.{0,8}分钟|开蒸|上汽"),
    ("煮开", r"煮开|烧开|煮沸|沸腾|水开|锅中.{0,8}煮|煮至|煮.{0,6}分钟|煮熟|下.{0,6}煮|下锅煮"),
    ("慢炖", r"炖煮|慢炖|小火炖|大火炖|砂锅煲|焖煮|焖.{0,8}分钟|小火煲|煲.{0,8}分钟|小火卤|卤.{0,8}分钟"),
    ("加料", r"加入|倒入|放入|下入|撒入|放进|倒进|下锅|加上|淋入|浇入|依次下"),
    ("收汁", r"收汁|勾芡|汁浓|汤汁.{0,3}浓|汤汁.{0,3}收"),
    ("调拌", r"拌匀|拌好|翻拌|搅匀|搅拌|混合|一起拌|淋上|倒在|浇上|盛入"),
    ("降温", r"冷藏|冰镇|降温|放凉|过凉水|冰水|室温冷却|凝固"),
)
COOK = {"炒制", "煎香", "油炸", "炸制", "烤制", "上汽蒸", "煮开", "慢炖", "焯水"}


def cooking_events(text, items):
    known = [name for name, _, _ in items if len(name) > 1]
    for clause in re.split(r"[。；;，,！\n]+", text):
        if re.search(r"不建议|切忌|千万别|不要|建议不要|无需|不用|忘了|也可以|或者|✕", clause):
            continue
        parts = [(match.start(), action) for action, pattern in ACTIONS if (match := re.search(pattern, clause))]
        if not parts:
            continue
        parts.sort()
        named = [name for name in known if name in clause]
        named = [name for name in named if not any(name != other and name in other for other in named)][:4]
        shape = re.search(r"滚刀块|薄片|粗丝|细丝|小丁|小段|小块|碎末|斜刀|段|末|丝|丁|薄片|片|块|条", clause[parts[0][0]:])
        duration, heat, temp, thickness = TIME.search(clause), FIRE.search(clause), TEMP.search(clause), SIZE.search(clause)
        action = next((kind for _, kind in parts if kind not in {"加料", "调拌"}), parts[0][1])
        if not named and not duration and not heat and not temp and action in {"加料", "调拌", "处理", "切配", "调馅"}:
            continue
        yield action, named, (shape[0] if shape else ""), (duration[0] if duration else ""), (
            heat[0] if heat else ""), (temp[0] if temp else ""), (thickness[0] if thickness else "")


def checked_steps(dish, items, steps):
    ingredient_text = " ".join([dish.name, *(name for name, _, _ in items)])
    poultry = re.search(r"鸡(?:肉|块|腿|翅|爪|胸|丁|架|肝|胗)|鸭(?:肉|块|腿|翅|掌|胗|脖|血)|白切鸡|烧鸡|焖鸡|土鸡|老鸭|整鸡|全鸡|乳鸽|火鸡|鹅肉", ingredient_text)
    minced = re.search(r"肉馅|肉末|肉糜|猪肝|猪肚|猪腰|大肠|猪耳|牛肚|羊肚|肉丸|四喜丸子|狮子头", ingredient_text)
    custard = re.search(r"蒸蛋羹|蒸鸡蛋|水蒸蛋|鸡蛋羹|双皮奶", dish.name)
    finfish = re.search(r"鲈鱼|鲤鱼|鲫鱼|黄鱼|带鱼|巴沙鱼|石斑鱼|多宝鱼|鲥鱼|鳗鱼|黑鱼|草鱼|鱼柳", ingredient_text)
    required = 74 if poultry else 71 if minced or custard else 63 if finfish else None
    shellfish = re.search(r"花甲|蛤蜊|蛏子|贻贝|生蚝|牡蛎|青口", ingredient_text)
    if not required:
        if not shellfish:
            return steps
        output = list(steps)
        output[-1] += " 带壳双壳贝应充分煮熟，煮熟后仍未开口的丢弃。"
        return output
    center = re.compile(r"((?:中心|最厚处|内部)(?:的?温度)?[^\d，。；]{0,8})(\d{2,3})(?:\s*[～~—至-]\s*\d{2,3})?\s*([℃°]C?)")

    def check_temp(match):
        if int(match[2]) < required:
            return f"{match[1]}{required}℃"
        return match[0]

    output = [center.sub(check_temp, step) for step in steps]
    if not any(center.search(step) for step in output):
        food = "禽肉" if poultry else "内脏或肉馅" if minced else "蛋羹" if custard else "鱼肉"
        output[-1] += f" 确认{food}最厚处中心达到 {required}℃后再食用。"
    return output


def score_reference(raw):
    ingredient_rows = raw.get("recipeIngredient") or []
    steps = raw.get("recipeInstructions") or []
    if not (isinstance(ingredient_rows, list) and isinstance(steps, list) and steps and all(isinstance(x, str) for x in ingredient_rows + steps)):
        return 0
    items = materials(ingredient_rows)
    if not items:
        return 0
    events = [event for text in steps for event in cooking_events(text, items)]
    active = sum(event[0] in COOK for event in events)
    details = sum(bool(event[3] or event[5]) for event in events)
    quantified = sum(present for _, _, present in items)
    if not events or quantified == 0:
        return 0
    return min(len(items), 11) + min(len(steps), 9) * 0.6 + min(len(set(e[0] for e in events)), 8) * 1.8 + min(active, 4) * 0.7 + min(details, 4) * 1.2 + min(quantified, 9) * 1.8


def candidate_names(raw):
    name = raw.get("name", "")
    if not isinstance(name, str):
        return []
    head = re.split(r"[（(【|｜：:\n]", name, maxsplit=1)[0].strip("#～~ ！!")
    dish = raw.get("dish", "")
    cleaned = re.sub(r"^(?:家常版|家常|懒人版|自制版|自制|零失败版|简单版|饭店版)[·\s-]*", "", head)
    cleaned = re.sub(r"[\s—-]*(?:家庭版|家常版|懒人版|简易版|简版)$", "", cleaned)
    return [name, head, cleaned, dish if isinstance(dish, str) else ""]


def match_reference(paths, desired):
    matched = {}
    for path in paths:
        with path.open("rb") as lines:
            for line in lines:
                if not line.startswith(b"{"):
                    continue
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                keys = {}
                for index, name in enumerate(candidate_names(row)):
                    key = canonical(name)
                    if key in desired and key not in keys:
                        keys[key] = (7, 6, 4, 0)[index]
                if not keys:
                    continue
                score = score_reference(row)
                if not score:
                    continue
                for key, penalty in keys.items():
                    total = score + penalty
                    if key not in matched or total > matched[key][0]:
                        matched[key] = (total, row)
    return {key: row for key, (_, row) in matched.items()}


ALLERGENS = {
    "peanuts": r"花生", "tree nuts": r"腰果|核桃|杏仁|榛子|开心果|松仁|板栗",
    "milk": r"牛奶|羊奶|奶粉|黄油|淡奶油|芝士|乳酪|炼乳|奶酪|奶油|酸奶",
    "egg": r"鸡蛋|鸭蛋|鹅蛋|鹌鹑蛋|蛋黄|蛋白|蛋清|皮蛋|咸蛋|茶叶蛋",
    "fish": r"鱼|黄鳝|鳗|泥鳅|鱼露|鲈|鲫|鳕|鲤|带鱼", "shellfish": r"蟹|虾|蛏|贝|瑶柱|干贝|花甲|鲍|鱿鱼|墨鱼|牡蛎|蚝油|扇贝|蛤|海参",
    "soy": r"豆腐|豆豉|腐竹|黄豆|毛豆|酱油|生抽|老抽|豆浆|素鸡|豆瓣酱",
    "sesame": r"芝麻|麻油|香油|麻酱", "wheat": r"小麦|中筋粉|高筋粉|低筋粉|面粉|面条|馄饨皮|饺子皮|饼皮|面包|生抽|老抽",
}


def packing(key, dish, source, items, steps, method, minutes, servings, existing=None):
    num = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(克|千克|毫升|公斤|个|段|只|枚|瓣|根|条|朵|块|张|勺)")
    units = {"克": "g", "千克": "kg", "公斤": "kg", "毫升": "ml"}
    packed_items = []
    for name, amount, _ in items:
        parsed = num.match(amount)
        packed_items.append({"key": name, "display": f"{name} {amount}",
                             "qty": float(parsed[1]) if parsed else None, "unit": units.get(parsed[2], parsed[2]) if parsed else None})
    names = "；".join(item["display"] for item in packed_items)
    identifier = "submitted-" + hashlib.sha256(key.encode()).hexdigest()[:16]
    if existing and not existing["id"].startswith(("chinese-", "curated-")):
        identifier = existing["id"]
        dish.slots.update(existing["slots"])
    return {
        "id": identifier, "name": dish.name, "aliases": list(dict.fromkeys([*dish.names[1:], *([existing["name"]] if existing and existing["name"] != dish.name else [])])),
        "slots": [slot for slot in ("breakfast", *LUNCH_DINNER) if slot in dish.slots], "ingredients": names,
        "ingredientAmounts": packed_items, "steps": steps, "servings": servings, "cuisine": "中式家常",
        "method": method, "minutes": minutes, "tags": sorted(dish.tags), "collection": "submitted-chinese",
        "allergens": [key for key, pattern in ALLERGENS.items() if re.search(pattern, names)],
        "calories": None, "protein": None, "source": source, "nutritionSources": [],
    }


def make_source(title, url="", credit="用户提供的菜名与做法要点，家庭版整理", license_id="用户提供及本项目整理"):
    return {"url": url, "title": title, "credit": credit, "license": license_id, "revision": "1"}


def fixed_safety(dish):
    if "河豚" not in dish.name:
        return None
    method = "蒸" if dish.name.startswith("清蒸") else "烧"
    steps = [
        "本条仅用于查询菜名。家庭烹调无法可靠破坏河鲀毒素，请勿购买活鱼、野生鱼或自行处理未经规范加工的河鲀。",
        "消费合规产品时核对备案加工企业、原包装、检验信息、溯源码及保存条件，并按包装要求处理。",
        "家常餐桌可用常规上市的养殖鲈鱼替代，并在食谱库中查看对应做法。",
    ]
    dish.slots.clear()
    dish.tags.add("食品安全提示")
    item = ("正规加工且检验合格的预包装制品", "按包装食用说明", False)
    source = make_source("河鲀食品安全消费提示", "https://scjgj.gz.gov.cn/ztzl/spaqxczl/content/post_10790719.html", "广州市市场监督管理局")
    return source, [item], steps, method, None, 1


def expand(dish, authored):
    safety = fixed_safety(dish)
    if safety:
        return safety, "safety"
    if authored:
        method, minutes, ingredients, steps, origin = authored
        items = materials(ingredients)
        url = EDIT_REFERENCES.get(dish.name, "")
        return (make_source(origin, url), items, steps, method, minutes, 2), "authored"
    return None, "missing"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def assemble_rice_toppings(recipes):
    by_name = {canonical(name): recipe for recipe in recipes for name in (recipe["name"], *recipe["aliases"])}
    for recipe in recipes:
        if not recipe["name"].endswith("盖饭"):
            continue
        base_title = recipe["name"][:-2]
        base = by_name.get(canonical(base_title))
        if not base or not base["slots"] or any("米饭" == row["key"] for row in base["ingredientAmounts"]):
            continue
        grams = 160 * base["servings"]
        rice = {"key": "熟米饭", "display": f"熟米饭 {grams} 克", "qty": grams, "unit": "g"}
        recipe["ingredientAmounts"] = [rice, *base["ingredientAmounts"]]
        recipe["ingredients"] = "；".join(row["display"] for row in recipe["ingredientAmounts"])
        recipe["servings"] = base["servings"]
        recipe["minutes"] = base["minutes"] + 5 if base["minutes"] else None
        recipe["allergens"] = base["allergens"].copy()
        recipe["source"] = dict(base["source"], title=f"{base['source']['title']} · 米饭搭配")
        recipe["steps"] = [f"准备 {grams} 克熟米饭。米饭已经冷藏时先彻底加热，再按人数分装到饭碗，表面轻轻拨松。",
                           *base["steps"],
                           f"把做熟的{base_title}分到各碗饭上。菜汁较少时舀一勺浇在米饭边缘，层次留开，吃时再拌匀。"]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("first", type=Path)
    cli.add_argument("second", type=Path)
    cli.add_argument("--licensed", required=True, type=Path)
    cli.add_argument("--facts", nargs="*", type=Path, default=[])
    cli.add_argument("--briefs", type=Path)
    cli.add_argument("--licensed-briefs", type=Path)
    cli.add_argument("--drafts", nargs="+", type=Path)
    cli.add_argument("--missing", type=Path)
    cli.add_argument("--output", type=Path, default=PUBLIC / "submitted-chinese-recipes.json")
    args = cli.parse_args()
    if not (args.briefs or args.licensed_briefs or args.drafts):
        cli.error("Provide --briefs, --licensed-briefs or --drafts")
    dishes, add = parse_lists(args.first, args.second)
    authored = examples(dishes, add)
    public = {canonical(row["name"]): row for row in load_json(args.licensed)}
    for key, row in list(public.items()):
        if not row.get("ingredients") or len(row.get("steps", [])) < 3:
            del public[key]
    existing = {canonical(row["name"]): row for row in load_json(PUBLIC / "meal-recipes.json")}
    facts = match_reference(args.facts, set(dishes) - set(authored) - set(public)) if args.facts else {}
    draft_rows = {}
    for path in args.drafts or []:
        draft_rows.update({row["key"]: row for row in (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line)})
    if args.briefs or args.licensed_briefs:
        briefs = []
        for key, dish in dishes.items():
            if key in authored or "河豚" in dish.name:
                continue
            licensed_dish = public.get(key)
            if bool(licensed_dish) != bool(args.licensed_briefs):
                continue
            reference = facts.get(key)
            fact_items = materials(licensed_dish["ingredients"]) if licensed_dish else materials(reference["recipeIngredient"]) if reference else []
            known_items = [name for name, _, _ in fact_items if re.fullmatch(r"[\u3400-\u9fffA-Za-z\s]+", name) and len(name) < 15]
            notes = [*dish.notes, *licensed_dish["steps"][:8]] if licensed_dish else dish.notes
            briefs.append({"key": key, "name": dish.name, "category": "、".join(sorted(dish.tags)),
                           "notes": notes, "possibleIngredients": known_items[:11], "reference": bool(reference), "licensed": bool(licensed_dish)})
        briefing_path = args.briefs or args.licensed_briefs
        briefing_path.write_text(json.dumps(briefs, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Writing briefs for {len(briefs)} recipes")
        return
    results, counts, missing = [], Counter(), []
    for key, dish in dishes.items():
        previous = existing.get(key)
        draft = draft_rows.get(key)
        if draft and key not in authored:
            source = make_source("根据用户清单扩写 · " + dish.name)
            source["credit"] = "用户提供的中餐清单与要点；本地模型拟稿"
            if draft.get("licensed"):
                source = make_source("每日食光 · " + public[key]["name"], FOOD_URL, "Jiayu Zheng · 每日食光（家庭做法扩写）", "MIT")
                source["revision"] = FOOD_COMMIT
            elif draft.get("reference"):
                source["referenceUrl"] = FACTS_URL
                source["referenceLabel"] = "食材事实参考"
            items = materials(draft["ingredients"])
            recipe = (source, items, checked_steps(dish, items, draft["steps"]), draft["method"], draft["minutes"], draft["servings"])
            status = "expanded"
        else:
            recipe, status = expand(dish, authored.get(key))
        counts[status] += 1
        if not recipe:
            missing.append((dish.name, "/".join(sorted(dish.tags)), " ".join(dish.notes)))
            continue
        source, items, steps, method, minutes, servings = recipe
        results.append(packing(key, dish, source, items, steps, method, minutes, servings, previous))
    if args.missing:
        args.missing.write_text("\n".join("|".join(record) for record in missing) + "\n", encoding="utf-8")
    print(json.dumps({"unique": len(dishes), "source_rows": sum(len(dish.lines) for dish in dishes.values()), "sources": counts}, ensure_ascii=False))
    if missing:
        raise SystemExit("Some requested dishes have no detailed recipe")
    assemble_rice_toppings(results)
    if len({row["id"] for row in results}) != len(results):
        raise SystemExit("Duplicate recipe IDs")
    for recipe in results:
        if "食品安全提示" in recipe["tags"]:
            if recipe["slots"] or not recipe["source"]["url"]:
                raise SystemExit(f"Invalid safety entry: {recipe['name']}")
            continue
        if not recipe["ingredients"] or not any(item["qty"] is not None for item in recipe["ingredientAmounts"]):
            raise SystemExit(f"Missing measurable ingredients: {recipe['name']}")
        if len(recipe["steps"]) < 5 or sum(map(len, recipe["steps"])) < 160:
            raise SystemExit(f"Cooking instructions are too short: {recipe['name']}")
    args.output.write_text(json.dumps(results, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

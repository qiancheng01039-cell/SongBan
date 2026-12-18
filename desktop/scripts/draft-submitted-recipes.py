# -*- coding: utf-8 -*-
"""Write resumable Chinese recipe drafts using a local OpenAI-compatible server."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


SYSTEM = """你编写中文家庭食谱。针对指定菜名写一个完整、可操作的家庭版本，不改变菜的主食材或核心工艺。
只返回紧凑的 JSON 对象。ingredients 是"食材 100 克"格式的字符串数组，简单菜可以只用两样材料。
steps 是 5~7 个步骤字符串，method 用一个主要做法字，minutes、servings 为整数。
不要输出 Markdown。每步通常 28~70 字，全篇步骤至少 170 个汉字。
讲清下料顺序、刀工、火候、至少两处参考时间或温度及出锅标准。
锅里的水只写煮沸、微滚等可见状态，明确温度只用于烤箱、油炸、发酵或测中心熟度。
不要写两次加同一食材，若要分次写清每次用多少。用量也包括盐、油和液体；每样必需食材要在步骤里用上。
少用空泛形容。普通家常菜不加无关配料；传统大菜可用家用锅和市售面皮。忽略与菜名无关的参考食材。
禽肉中心 74℃，肉馅、内脏和含生蛋液的羹完全加热熟透，鱼肉中心 63℃。浸泡木耳要冷藏并尽快用，生豆浆真正沸腾后继续煮熟，豆角彻底煮熟，带壳贝煮熟后未开口的弃掉。皮蛋、咸蛋、腐乳、腊味和发酵酸菜优先买正规成品，勿写在室温自制发酵或长期存放。凉菜用熟肉，冷藏短存。拒绝添加药效或营养数值。"""
METHODS = ["煮", "蒸", "煎", "炒", "炖", "烧", "卤", "炸", "烤", "拌", "焯", "腌", "焖"]
SCHEMA = {
    "type": "object",
    "properties": {
        "ingredients": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 16},
        "steps": {"type": "array", "items": {"type": "string"}, "minItems": 5, "maxItems": 7},
        "method": {"type": "string", "enum": METHODS},
        "minutes": {"type": "integer", "minimum": 3, "maximum": 1440},
        "servings": {"type": "integer", "minimum": 1, "maximum": 6},
    },
    "required": ["ingredients", "steps", "method", "minutes", "servings"],
    "additionalProperties": False,
}
MEASURED_INGREDIENT = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "amount": {"type": "number", "minimum": 0.1, "maximum": 9000},
        "unit": {"type": "string", "enum": ["克", "毫升", "个", "只", "条", "瓣", "朵", "片", "张", "根", "滴", "块", "粒", "包"]},
    },
    "required": ["name", "amount", "unit"],
    "additionalProperties": False,
}


def validate_recipe(data):
    ingredients = data["ingredients"]
    steps = data["steps"]
    if not 2 <= len(ingredients) <= 16 or not 5 <= len(steps) <= 7 or data["method"] not in METHODS:
        raise ValueError("invalid ingredients, steps or method")
    if not 3 <= data["minutes"] <= 1440 or not 1 <= data["servings"] <= 6:
        raise ValueError("invalid minutes or servings")
    for ingredient in ingredients:
        if not isinstance(ingredient, str) or not 2 <= len(ingredient) <= 75 or not re.search(r"[\u3400-\u9fff]", ingredient):
            raise ValueError("invalid ingredient line")
    counted = sum(bool(re.search(r"[\d一两二三四五半]+\s*(?:克|升|毫升|斤|个|条|块|片|张|只|根|勺|匙|瓣|朵|杯|把|段|袋|包|滴)", item)) for item in ingredients)
    if counted < max(2, len(ingredients) * 0.55):
        raise ValueError("not enough ingredient measurements")
    if any(not isinstance(step, str) or len(step) < 16 for step in steps) or sum(map(len, steps)) < 165:
        raise ValueError("steps are too short")
    if len(set(steps)) != len(steps):
        raise ValueError("duplicate step")
    return data


def create_draft(item, endpoint, model, measured):
    prompt = f"菜名：{item['name']}\n类别：{item['category']}。"
    if item["notes"]:
        prompt += "\n采用的做法：" + "；".join(item["notes"])
    if item["possibleIngredients"]:
        prompt += "\n可参考食材：" + "、".join(item["possibleIngredients"])
    system, schema = SYSTEM, SCHEMA
    if measured:
        schema = deepcopy(SCHEMA)
        schema["properties"]["ingredients"]["items"] = MEASURED_INGREDIENT
        system = SYSTEM.replace('ingredients 是"食材 100 克"格式的字符串数组', "ingredients 是对象数组，每项包含菜料名name、用量数字amount和中文单位unit")
    for attempt in range(3):
        query = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "recipe", "schema": schema, "strict": True}},
            "temperature": (0.45, 0.62, 0.7)[attempt], "max_tokens": 850,
        }
        request = Request(endpoint, json.dumps(query).encode(), {"Content-Type": "application/json"}, method="POST")
        try:
            with build_opener(ProxyHandler({})).open(request, timeout=240) as reply:
                result = json.load(reply)["choices"][0]["message"]["content"]
            draft = json.loads(result)
            if measured:
                draft["ingredients"] = [f"{item['name']} {item['amount']:g} {item['unit']}" for item in draft["ingredients"]]
            draft = validate_recipe(draft)
            return {"key": item["key"], "reference": item["reference"], "licensed": item.get("licensed", False), **draft}
        except (OSError, TypeError, ValueError, KeyError) as error:
            last_error = str(error)
            if attempt == 0:
                prompt += "\n检查每个食材的量，并确保步骤总长至少 170 字。"
    raise ValueError(last_error)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("briefs", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--endpoint", default="http://127.0.0.1:18542/v1/chat/completions")
    cli.add_argument("--model", default="recipe-qwen")
    cli.add_argument("--workers", type=int, default=16)
    cli.add_argument("--limit", type=int)
    cli.add_argument("--filter", default="")
    cli.add_argument("--measured", action="store_true", help="Require separate ingredient name, quantity and unit fields")
    args = cli.parse_args()
    if urlsplit(args.endpoint).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Only a local model endpoint is allowed")
    briefs = json.loads(args.briefs.read_text(encoding="utf-8"))
    completed = set()
    if args.output.exists():
        completed = {json.loads(row)["key"] for row in args.output.read_text(encoding="utf-8").splitlines() if row}
    pending = [item for item in briefs if item["key"] not in completed and (not args.filter or re.search(args.filter, item["name"]))]
    if args.limit:
        pending = pending[:args.limit]
    succeeded = failed = 0
    print(f"Already written {len(completed)}, drafting {len(pending)}", flush=True)
    with args.output.open("a", encoding="utf-8", buffering=1) as log, ThreadPoolExecutor(max_workers=args.workers) as pool:
        scheduled = {pool.submit(create_draft, item, args.endpoint, args.model, args.measured): item for item in pending}
        for request in as_completed(scheduled):
            try:
                result = request.result()
            except ValueError as error:
                failed += 1
                print(f"Skipped {scheduled[request]['name']}: {error}", flush=True)
                continue
            log.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
            succeeded += 1
            if succeeded % 20 == 0:
                print(f"{len(completed) + succeeded}/{len(briefs)} ready", flush=True)
    print(f"Drafted {succeeded}, incomplete {failed}", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

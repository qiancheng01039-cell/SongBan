from __future__ import annotations

import io
import json
import struct
import zipfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "health-assistant-prototype.html"


def make_fit() -> bytes:
    timestamp = int((25 * 365 + 6) * 86400)
    fields = [
        (253, 4, 0x86),
        (2, 4, 0x86),
        (7, 4, 0x86),
        (9, 4, 0x86),
    ]
    definition = bytearray([0x80, 0, 0, 18, 0, len(fields)])
    for number, size, base_type in fields:
        definition.extend((number, size, base_type))
    data = bytearray([0])
    data.extend(struct.pack("<IIII", timestamp, timestamp, 1800, 5000))
    payload = bytes(definition + data)
    header = struct.pack("<BBHI4s", 12, 0x10, 2140, len(payload), b".FIT")
    return header + payload + b"\x00\x00"


def make_zip(xml_text: str) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("health/export.xml", xml_text)
    return output.getvalue()


CSV = (
    "date,sport,duration,distance,calories,steps,heart rate,weight,sleep hours\n"
    "2026-09-22,running,1800,5000,320,8000,145,55.4,7.5\n"
).encode("utf-8")

VENDOR_CSV = (
    "Activity Date,Activity Type,Elapsed Time,Distance (km),Calories,Avg HR\n"
    "2026-09-20 17:30,Running,00:32:15,5.2,310,148\n"
).encode("utf-8")

LONG_TABLE_CSV = (
    "Date,Data Type,Value\n"
    "2026-09-19,StepCount,8600\n"
    "2026-09-19,HeartRate,72\n"
    "2026-09-19,OxygenSaturation,98\n"
    "2026-09-19,Weight,54.8\n"
    "2026-09-19,SleepAnalysis,450\n"
    "2026-09-19,ActiveEnergyBurned,260\n"
).encode("utf-8")

APPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<HealthData>
  <HealthRecord type="HKQuantityTypeIdentifierBodyMass" startDate="2026-09-21 08:00:00 +0800" value="55.2" unit="kg" sourceName="iPhone" uuid="apple-weight-1"/>
  <HealthRecord type="HKQuantityTypeIdentifierStepCount" startDate="2026-09-21 12:00:00 +0800" value="9200" unit="count" sourceName="iPhone" uuid="apple-steps-1"/>
  <HealthRecord type="HKCategoryTypeIdentifierSleepAnalysis" startDate="2026-09-21 23:10:00 +0800" endDate="2026-09-22 07:10:00 +0800" sourceName="iPhone" uuid="apple-sleep-1"/>
  <Workout workoutActivityType="HKWorkoutActivityTypeRunning" startDate="2026-09-21 18:00:00 +0800" endDate="2026-09-21 18:35:00 +0800" duration="35" activeEnergyBurned="280" sourceName="Watch" uuid="apple-workout-1"/>
</HealthData>
""".encode("utf-8")

ZIP_XML = APPLE_XML.replace(b'uuid="apple-', b'uuid="apple-zip-')
FIT = make_fit()


def upload(page, files):
    page.locator("#sportImportFile").set_input_files(files)
    page.wait_for_function(
        "() => document.querySelector('#confirmSportImport').disabled === false || "
        "document.querySelector('#sportImportFiles').innerText.includes('解析失败')"
    )


def record_count(page):
    return page.evaluate(
        "() => Object.values(window.__healthDemo.state.records).reduce((sum, rows) => sum + rows.length, 0)"
    )

def analytics_regression(page):
    result = page.evaluate("""() => {
      const empty = Object.fromEntries(Object.keys(window.__healthDemo.state.records).map(key => [key, []]));
      const emptyData = { profile: { sleepGoal: 7.5, exerciseGoal: 150, height: 165, targetWeight: 52 }, records: empty };
      const emptySummary = window.__healthDemo.analytics.summary(emptyData);
      const emptySeries = window.__healthDemo.metricSeries('mood', emptyData);
      const date = '2026-09-23';
      const records = { ...empty };
      records.body = [
        { id: 'b-old', date, height: 165, weight: 53, duration: 0, createdAt: '2026-09-23T08:00:00.000Z' },
        { id: 'b-new', date, height: 165, weight: 54, createdAt: '2026-09-23T09:00:00.000Z' }
      ];
      records.sleep = [
        { id: 's1', date, bedtime: '23:00', wakeTime: '03:00', quality: '5' },
        { id: 's2', date, bedtime: '00:00', wakeTime: '03:00', quality: '3' }
      ];
      records.nutrition = [
        { id: 'n1', date, meal: '早餐', foods: 'A', quality: '2' },
        { id: 'n2', date, meal: '午餐', foods: 'B', quality: '4' }
      ];
      records.mind = [{ id: 'm1', date, mood: '5', energy: '5', practice: '呼吸练习' }];
      records.wellness = [
        { id: 'w1', date, topic: '生活习惯', habit: '喝水' },
        { id: 'w2', date, topic: '调养方法', habit: '拉伸' }
      ];
      const data = { profile: emptyData.profile, records };
      const summary = window.__healthDemo.analytics.summary(data);
      return {
        empty: { score: emptySummary.score, previousScore: emptySummary.previousScore, firstScore: emptySummary.daily[0].score, bmi: emptySummary.bmi, mood: emptySeries.values },
        multi: {
          sleep: summary.daily[6].metrics.sleep, exercise: summary.daily[6].metrics.exercise,
          nutrition: summary.daily[6].dimensions.nutrition, mind: summary.daily[6].dimensions.mind,
          wellness: summary.daily[6].dimensions.wellness, coverage: summary.daily[6].coverage,
          bmi: summary.bmi, score: summary.score, previousScore: summary.previousScore
        }
      };
    }""")
    assert result["empty"] == {"score": None, "previousScore": None, "firstScore": None, "bmi": None, "mood": [None] * 7}, result
    multi = result["multi"]
    assert multi["sleep"] == 7, multi
    assert multi["exercise"] == 0, multi
    assert multi["nutrition"] == 60, multi
    assert multi["mind"] == 100, multi
    # v0.2.7 同日取单条最高分，这两条都只有习惯名称。
    assert multi["wellness"] == 60, multi
    assert multi["coverage"] == 100, multi
    assert abs(multi["bmi"] - 54 / (1.65 ** 2)) < 0.01, multi
    assert multi["previousScore"] is None, multi


def crud_regression(page):
    page.on("dialog", lambda dialog: dialog.accept())
    cases = {
        'body': ('field-height', '166'),
        'nutrition': ('field-foods', '自动化测试餐'),
        'wellness': ('field-habit', '自动化测试习惯'),
        'mind': ('field-mood', '4'),
        'sleep': ('field-bedtime', '23:00'),
        'checkup': ('field-item', '自动化测试项目'),
        'period': ('field-phase', '月经期'),
        'finance': ('field-amount', '0.01'),
        'custom': ('field-value', '0'),
    }
    for module, (field_id, value) in cases.items():
        page.locator('[data-view="records"]').click()
        page.locator(f'[data-module="{module}"]').click()
        before = page.evaluate("key => window.__healthDemo.state.records[key].length", module)
        page.locator('#addRecordButton').click()
        page.locator('#field-date').fill('2026-09-22')
        locator = page.locator('#' + field_id)
        if locator.evaluate("el => el.tagName") == 'SELECT':
            locator.select_option(label=value)
        else:
            locator.fill(value)
        page.locator('#recordForm button[type="submit"]').click()
        assert page.evaluate("key => window.__healthDemo.state.records[key].length", module) == before + 1
        new_id = page.evaluate("key => window.__healthDemo.state.records[key].at(-1).id", module)
        if module == 'custom':
            custom_row = page.locator(f'#recordTableBody [data-detail-id="{new_id}"]').locator('xpath=ancestor::tr').inner_text()
            custom_primary = page.locator(f'#recordTableBody [data-detail-id="{new_id}"]').locator('xpath=ancestor::tr/td[2]').inner_text()
            assert custom_primary == '-- · 0', (custom_primary, custom_row)
        page.locator('#filterStart').fill('2026-09-22')
        page.locator('#filterEnd').fill('2026-09-22')
        assert page.locator(f'#recordTableBody [data-detail-id="{new_id}"]').count() == 1
        page.locator(f'#recordTableBody [data-detail-id="{new_id}"]').click()
        assert page.locator('#detailDialog').is_visible()
        page.locator('#detailEditButton').click()
        page.locator('#field-date').fill('2026-09-21')
        page.locator('#recordForm button[type="submit"]').click()
        page.locator('#clearFilterButton').click()
        page.locator('#filterStart').fill('2026-09-21')
        page.locator('#filterEnd').fill('2026-09-21')
        assert '9/21' in page.locator(f'#recordTableBody [data-detail-id="{new_id}"]').locator('xpath=ancestor::tr').inner_text()
        page.locator('#clearFilterButton').click()
        page.locator('#filterStart').fill('2026-09-21')
        page.locator('#filterEnd').fill('2026-09-21')
        page.locator(f'#recordTableBody [data-delete-id="{new_id}"]').click()
        page.locator('#clearFilterButton').click()
        assert page.evaluate("key => window.__healthDemo.state.records[key].length", module) == before

    page.locator('#filterStart').fill('2026-09-23')
    page.locator('#filterEnd').fill('2026-09-22')
    assert page.locator('#filterError').is_visible()
    assert '日期范围无效' in page.locator('#recordEmptyState').inner_text()
    page.locator('#clearFilterButton').click()


def agent_regression(page):
    page.locator('.nav-button[data-view="overview"]').click()
    page.evaluate("window.scrollTo(0, document.scrollingElement.scrollHeight)")
    assert page.evaluate("window.scrollY") > 0
    page.locator('.nav-button[data-view="agent"]').click()
    page.wait_for_function("window.scrollY === 0")
    page.locator('.nav-button[data-view="trends"]').click()
    page.locator('#trendAskAgent').click()
    page.wait_for_function("window.scrollY === 0")
    assert page.locator('#chatInput').input_value() == '根据趋势生成明天的行动清单'
    assert page.locator('#chatInput').evaluate('(input) => input === document.activeElement')
    prompts = [
        ('昨天体重 54.2 公斤', 'body', 'weight', 54.2),
        ('昨晚睡了 7 小时 30 分，质量不错', 'sleep', 'bedtime', '23:00'),
        ('今天午餐吃了鸡胸肉沙拉，约 500 千卡', 'nutrition', 'calories', 500),
        ('今天心情很好，做了 5 分钟呼吸练习', 'mind', 'mood', '5'),
        ('今天跑步 30 分钟', 'body', 'duration', 30),
        ('今天午餐花了 28 元', 'finance', 'amount', 28),
    ]
    for prompt, module, key, expected in prompts:
        before = page.evaluate("key => window.__healthDemo.state.records[key].length", module)
        response = page.evaluate("message => window.__healthDemo.agent.respond(message, window.__healthDemo.state)", prompt)
        assert response["role"] == 'agent' and response.get("disclaimer"), response
        after = page.evaluate("key => window.__healthDemo.state.records[key].length", module)
        assert after == before + 1, (prompt, response, before, after)
        actual = page.evaluate("([key, field]) => window.__healthDemo.state.records[key].at(-1)[field]", [module, key])
        assert actual == expected, (prompt, actual, expected)

    for prompt in ['今天跑步了', '2月30日体重 53kg']:
        before = record_count(page)
        response = page.evaluate("message => window.__healthDemo.agent.respond(message, window.__healthDemo.state)", prompt)
        assert response.get("followUp") and response.get("text"), response
        assert record_count(page) == before

    emergency = page.evaluate("() => window.__healthDemo.agent.respond('胸痛且呼吸困难', window.__healthDemo.state)")
    assert emergency["role"] == 'system' and emergency["actions"], emergency
    memory_before = page.evaluate("window.__healthDemo.state.memory.length")
    page.evaluate("() => window.__healthDemo.agent.respond('记住我喜欢校园快手饮食', window.__healthDemo.state)")
    assert page.evaluate("window.__healthDemo.state.memory.length") == memory_before + 1

    page.evaluate("() => window.__healthDemo.agent.respond('根据身体数据推荐一周食谱', window.__healthDemo.state)")
    assert page.evaluate("window.__healthDemo.state.plan.goalSource") == 'agent'
    page.evaluate("() => window.__healthDemo.agent.respond('减脂轻食简餐食谱', window.__healthDemo.state)")
    assert page.evaluate("window.__healthDemo.state.plan.goalSource") == 'user'


def backup_regression(page):
    before = record_count(page)
    page.locator('[data-view="settings"]').click()
    page.locator('#importFile').set_input_files({"name": "broken.json", "mimeType": "application/json", "buffer": b'{"schemaVersion":1,"records":{"sleep":"bad"}}'})
    page.wait_for_function("() => document.querySelector('#toast').textContent.includes('恢复失败')")
    assert record_count(page) == before
    assert page.locator("#mimoBaseUrl").is_disabled()
    assert page.locator("#saveMimoButton").is_disabled()
    assert "浏览器演示模式" in page.locator("#mimoStatusTag").inner_text()


def narrow_layout_regression(page):
    for width, height in [(1024, 700), (800, 700) ]:
        page.set_viewport_size({"width": width, "height": height})
        for view in ['overview', 'records', 'trends', 'agent', 'settings']:
            page.locator(f'[data-view="{view}"]').click()
            page.wait_for_timeout(80)
            overflow = page.evaluate("""() => ({
              doc: document.documentElement.scrollWidth - window.innerWidth,
              buttons: [...document.querySelectorAll('button')].filter(el => el.offsetParent && el.scrollWidth > el.clientWidth + 2).map(el => el.id || el.textContent.trim())
            })""")
            assert overflow["doc"] <= 1, (width, view, overflow)
            assert not overflow["buttons"], (width, view, overflow)
        page.locator('[data-view="overview"]').click()
        page.locator('#openPlanButton').click()
        assert page.locator('#planDialog').evaluate("el => el.scrollWidth <= el.clientWidth + 2")
        page.locator('#closePlanDialog').click()
        if width == 1024:
            page.screenshot(path=str(ROOT / 'qa-health-1024.png'), full_page=True)

def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(HTML.as_uri())
        page.evaluate("localStorage.clear()")
        page.reload()

        assert page.locator("body").inner_text().count("体脂") == 0
        assert page.locator("#planBodyFat").count() == 0
        assert page.evaluate("window.__healthDemo.state.generatedRecipes.length") == 24
        generated = page.evaluate("window.__healthDemo.state.generatedRecipes")
        assert len({item['name'] for item in generated}) == len(generated)
        assert all(item.get('generatedVersion') == 2 for item in generated)
        target = next(item for item in generated if '荞麦面 75g' in item['ingredients'] and '虾仁 110g' in item['ingredients'])
        target_name = target['name']
        assert len(target_name) <= 12, target_name
        assert target_name.index('虾仁') < target_name.index('荞麦面'), target_name
        assert all(word in ''.join(target['steps']) for word in ['虾仁', '荞麦面', '黄瓜', '鸡蛋'])
        assert '蛋白与蔬菜' not in ''.join(target['steps'])
        page.evaluate("""() => { const item = window.__healthDemo.state.generatedRecipes[0]; item.generatedVersion = 0; item.steps = ['处理干净并分切。', '烹调蛋白与蔬菜。', '组合装盘。']; window.__healthDemo.repository.save(window.__healthDemo.state); }""")
        page.reload()
        assert page.evaluate("window.__healthDemo.state.generatedRecipes[0].generatedVersion") == 2
        assert '蛋白与蔬菜' not in page.evaluate("window.__healthDemo.state.generatedRecipes[0].steps.join('')")
        target_name = page.evaluate("""() => window.__healthDemo.state.generatedRecipes.find(item => item.ingredients.includes('荞麦面 75g') && item.ingredients.includes('虾仁 110g'))?.name""")
        assert target_name and '虾仁' in target_name and '荞麦面' in target_name, target_name
        assert "45 道菜谱" in page.locator("#planPreviewChips").inner_text()

        page.evaluate("window.__healthDemo.openPlanDialog()")
        assert page.locator(".recipe-detail[open]").count() == 0
        option_names = page.locator("#planDays .plan-day").first.locator("select option:not([value=''])").all_text_contents()
        assert len(set(option_names)) == len(option_names)
        page.locator("#planDialog").screenshot(path=str(ROOT / "qa-plan-final.png"))
        overlong = page.locator("#planDays select").evaluate_all("els => els.filter(el => el.scrollWidth > el.clientWidth + 2).length")
        assert overlong == 0
        target_select = page.locator("#planDays select").filter(has=page.locator("option", has_text=target_name)).first
        target_value = target_select.locator("option", has_text=target_name).first.get_attribute("value")
        target_select.select_option(value=target_value)
        target_card = page.locator(".meal-card").filter(has_text=target_name).first
        target_card.locator("summary").click()
        assert "虾仁去肠线" in target_card.inner_text()
        assert "鸡蛋按食材表处理" in target_card.inner_text()
        target_card.screenshot(path=str(ROOT / "qa-recipe-final.png"))
        page.locator("#expandRecipeButton").click()
        assert page.locator("#recipeLibrary").is_visible()
        page.locator("#recipeSearch").fill("虾仁")
        assert page.locator("#recipeLibraryResults .meal-card").count() > 0
        assert page.evaluate("window.__healthDemo.state.generatedRecipes.length") == 24
        page.locator("#closePlanDialog").click()
        page.reload()
        assert page.evaluate("window.__healthDemo.state.generatedRecipes.length") == 24

        page.locator('[data-view="records"]').click()
        page.locator("#openSportImportButton").click()
        upload(
            page,
            [{"name": "generic.csv", "mimeType": "text/csv", "buffer": CSV}],
        )
        assert page.locator("#sportImportPreview").is_visible()
        assert page.locator("#sportImportSummary").inner_text().count("运动") == 1
        page.screenshot(path=str(ROOT / "qa-import-1280.png"), full_page=True)
        before = record_count(page)
        page.locator("#confirmSportImport").click()
        after = record_count(page)
        assert after - before == 5, (before, after)

        page.locator("#openSportImportButton").click()
        upload(
            page,
            [{"name": "generic.csv", "mimeType": "text/csv", "buffer": CSV}],
        )
        assert "重复数据" in page.locator("#sportImportFiles").inner_text()
        before = record_count(page)
        page.locator("#confirmSportImport").click()
        assert record_count(page) == before

        page.locator("#openSportImportButton").click()
        upload(
            page,
            [
                {"name": "export.xml", "mimeType": "application/xml", "buffer": APPLE_XML},
                {"name": "activity.fit", "mimeType": "application/octet-stream", "buffer": FIT},
                {"name": "bundle.zip", "mimeType": "application/zip", "buffer": make_zip(ZIP_XML.decode("utf-8"))},
                {"name": "garmin.csv", "mimeType": "text/csv", "buffer": VENDOR_CSV},
                {"name": "health-long.csv", "mimeType": "text/csv", "buffer": LONG_TABLE_CSV},
            ],
        )
        before = record_count(page)
        page.locator("#confirmSportImport").click()
        after = record_count(page)
        assert after - before == 21, (before, after)
        assert page.evaluate("window.__healthDemo.state.records.sleep.some(record => record.source === 'health-long.csv')")
        assert not page.evaluate("""window.__healthDemo.state.records.body.some(record =>
            record.source === 'health-long.csv' && record.exerciseType === 'SleepAnalysis')""")
        vendor_duration = page.evaluate("""() => window.__healthDemo.state.records.body.find(record => record.source === 'garmin.csv')?.duration""")
        assert abs(vendor_duration - 32.25) < 0.02, vendor_duration

        analytics_regression(page)
        crud_regression(page)
        agent_regression(page)
        backup_regression(page)

        exported = page.evaluate(
            "JSON.stringify(window.__healthDemo.repository.exportPayload(window.__healthDemo.state))"
        )
        payload = json.loads(exported)
        assert len(payload["generatedRecipes"]) == 24
        assert any(record.get("externalId") for rows in payload["records"].values() for record in rows)
        lowered = exported.lower()
        assert "apikey" not in lowered and "api_key" not in lowered and "secret" not in lowered

        for width, height in [(1280, 800), (1440, 900), (1920, 1080)]:
            page.set_viewport_size({"width": width, "height": height})
            page.locator('[data-view="trends"]').click()
            page.wait_for_timeout(150)
            overflow = page.evaluate(
                "() => ({doc: document.documentElement.scrollWidth - window.innerWidth, "
                "buttons: [...document.querySelectorAll('button')].filter(el => el.offsetParent && "
                "el.scrollWidth > el.clientWidth + 2).map(el => el.id || el.textContent.trim())})"
            )
            assert overflow["doc"] <= 1, overflow
            assert not overflow["buttons"], overflow
            canvas = page.evaluate(
                "() => { const c = document.querySelector('#trendCanvas'); return c ? c.toDataURL().length : 0; }"
            )
            assert canvas > 1000, canvas
            page.screenshot(path=str(ROOT / f"qa-health-{width}.png"), full_page=False)
            if width == 1440:
                styles = page.evaluate("""() => { const shell = document.querySelector('.app-shell'); const sidebar = document.querySelector('.sidebar'); return { position: getComputedStyle(sidebar).position, sidebar: getComputedStyle(sidebar).backgroundColor, cover: getComputedStyle(shell, '::before').backgroundColor, scrollHeight: document.documentElement.scrollHeight, viewport: window.innerHeight }; }""")
                assert styles["position"] == "sticky", styles
                assert styles["sidebar"] == styles["cover"], styles
                assert styles["scrollHeight"] > styles["viewport"], styles
                full_path = ROOT / "qa-layout-1440-full.png"
                page.screenshot(path=str(full_path), full_page=True)
                rgb_text = styles["sidebar"].split(" /")[0]
                values = rgb_text.split("(", 1)[1].rstrip(")").split(",")
                expected = tuple(int(value.strip()) for value in values[:3])
                image = Image.open(full_path).convert("RGB")
                actual = image.getpixel((8, image.height - 8))
                assert actual == expected, (actual, expected)

        narrow_layout_regression(page)
        browser.close()
        print("PASS: CRUD, analytics, agent, import, backup, recipes, and responsive checks")


if __name__ == "__main__":
    main()

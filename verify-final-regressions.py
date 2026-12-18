from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
HTML = ROOT / "health-assistant-prototype.html"


def main():
    browser_errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.on("pageerror", lambda error: browser_errors.append(f"pageerror: {error}"))
        page.on(
            "console",
            lambda message: browser_errors.append(f"console.error: {message.text}")
            if message.type == "error"
            else None,
        )
        page.goto(HTML.as_uri())
        page.evaluate("localStorage.clear()")
        page.reload()

        result = page.evaluate("""() => {
          const empty = Object.fromEntries(
            Object.keys(window.__healthDemo.state.records).map(key => [key, []])
          );
          const date = "2026-09-23";
          const records = { ...empty };
          records.body = [
            { id: "b-old", date, height: 165, weight: 53, createdAt: "2026-09-23T08:00:00.000Z" },
            { id: "b-new", date, height: 165, weight: 54, createdAt: "2026-09-23T09:00:00.000Z" }
          ];
          records.sleep = [
            { id: "s-old", date, bedtime: "22:00", wakeTime: "08:00", createdAt: "2026-09-23T08:00:00.000Z" },
            { id: "s-new", date, bedtime: "00:00", wakeTime: "06:00", createdAt: "2026-09-23T09:00:00.000Z" }
          ];
          const data = {
            profile: { sleepGoal: 7.5, exerciseGoal: 150, height: 165 },
            records
          };
          const summary = window.__healthDemo.analytics.summary(data);
          const weightValues = window.__healthDemo.metricSeries("weight", data).values;

          const savedSleep = window.__healthDemo.state.records.sleep;
          window.__healthDemo.state.records.sleep = records.sleep;
          window.renderOverview();
          const overviewSleep = document.getElementById("sleepValue").textContent;
          window.__healthDemo.state.records.sleep = savedSleep;
          window.renderAll();

          const targetInput = document.getElementById("planTargetWeight");
          const previousTarget = targetInput.value;
          targetInput.value = "";
          const blankBody = window.readPlanForm();
          window.renderPlanCalculation(blankBody, "养身");
          const blankTargetText = document.getElementById("planMetrics").innerText;
          targetInput.value = previousTarget;
          window.renderPlanCalculation(
            window.readPlanForm(),
            document.getElementById("planGoal").value
          );

          const appleText = `<?xml version="1.0"?><HealthData>` +
            '<HealthRecord type="HKQuantityTypeIdentifierBodyMass" startDate="2026-09-21 08:00:00 +0800" value="55.2" unit="kg" uuid="valid-weight"/>' +
            '<HealthRecord type="HKQuantityTypeIdentifierBodyMass" startDate="2026-09-21 09:00:00 +0800" unit="kg" uuid="missing-weight"/>' +
            "</HealthData>";
          const appleEntries = window.__healthDemo.sportImporter
            .parseXml(appleText, "apple-invalid.xml")
            .entries;

          const blankBackup = window.__healthDemo.repository.exportPayload(window.__healthDemo.state);
          blankBackup.profile.targetWeight = null;
          blankBackup.plan.body.targetWeight = null;
          const blankReload = window.__healthDemo.repository.importPayload(JSON.stringify(blankBackup));

          window.__healthDemo.state.mimo.token = "SENSITIVE_TOKEN_VALUE";
          window.__healthDemo.state.actions[0].password = "SENSITIVE_PASSWORD_VALUE";
          window.__healthDemo.state.records.body[0].clientSecret = "SENSITIVE_CLIENT_VALUE";
          const exported = JSON.stringify(
            window.__healthDemo.repository.exportPayload(window.__healthDemo.state)
          );

          return {
            weight: weightValues[6],
            latestSleepId: summary.latestSleep?.id,
            overviewSleep,
            blankTarget: blankBody.targetWeight,
            reloadedProfileTarget: blankReload.profile.targetWeight,
            reloadedPlanTarget: blankReload.plan.body.targetWeight,
            blankTargetText,
            appleEntries: appleEntries.map(entry => ({
              module: entry.module,
              weight: entry.data.weight,
              externalId: entry.externalId
            })),
            exported
          };
        }""")

        assert result["weight"] == 54, result
        assert result["latestSleepId"] == "s-new", result
        assert result["overviewSleep"] == "6.0h", result
        assert result["blankTarget"] is None, result
        assert result["reloadedProfileTarget"] is None, result
        assert result["reloadedPlanTarget"] is None, result
        assert "-- kg" in result["blankTargetText"], result
        assert result["appleEntries"] == [
            {"module": "body", "weight": 55.2, "externalId": "valid-weight"}
        ], result
        for marker in (
            "SENSITIVE_TOKEN_VALUE",
            "SENSITIVE_PASSWORD_VALUE",
            "SENSITIVE_CLIENT_VALUE",
        ):
            assert marker not in result["exported"], marker

        assert not browser_errors, browser_errors
        browser.close()

    print("PASS: final data boundaries and browser error checks")


if __name__ == "__main__":
    main()

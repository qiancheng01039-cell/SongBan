"""Create synthetic demo imports with garmin-fit-sdk==21.223.0."""

import argparse
import json
import math
import random
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from garmin_fit_sdk import Decoder, Encoder, Profile, Stream


CHINA = timezone(timedelta(hours=8))
FIT_FILENAME = "guardian-demo-30-days.fit"
SPORTS = (
    ("running", "generic", 36, 2.38, 148),
    ("cycling", "generic", 49, 5.6, 127),
    ("walking", "generic", 31, 1.42, 104),
    ("swimming", "lap_swimming", 32, 0.49, 133),
    ("training", "strength_training", 42, 0, 124),
    ("hiking", "generic", 75, 1.24, 118),
    ("training", "yoga", 24, 0, 89),
    ("rowing", "generic", 28, 2.7, 139),
)
MENUS = {
    "早餐": ("小米南瓜粥、煮鸡蛋、无糖豆浆", "葱花鸡蛋饼、原味酸奶、苹果", "馒头、番茄炒蛋、豆浆", "鲜虾小馄饨、青菜", "杂粮饭团、煮鸡蛋、牛奶"),
    "午餐": ("宫保鸡丁、蒜蓉生菜、米饭", "番茄牛腩、清炒冬瓜、杂粮饭", "香菇鸡丁饭、白灼菜心", "胡萝卜炖牛肉、玉米饭", "葱姜蒸鲈鱼、清炒西兰花、米饭"),
    "晚餐": ("清蒸鸡腿、蚝油生菜、红薯", "番茄鸡蛋汤面、凉拌黄瓜", "虾仁豆腐煲、蒸南瓜、米饭", "香菇蒸鸡、油麦菜、玉米", "番茄土豆炖牛肉、清炒小白菜、米饭"),
}


def make_fit(days, rng):
    encoder = Encoder()

    def write(name, **fields):
        encoder.on_mesg(Profile["mesg_num"][name.upper()], fields)

    start_day = datetime.combine(days[0], time(7), CHINA)
    write("file_id", type="activity", manufacturer="development", product=1, serial_number=730024,
          time_created=start_day, product_name="Guardian synthetic demo")
    session_count = total_seconds = 0
    for index, day in enumerate(days):
        if index % 7 == 2:
            continue
        workouts = [SPORTS[index % len(SPORTS)]]
        if index % 3 == 0:
            workouts.append(SPORTS[(index + 4) % len(SPORTS)])

        for later, (sport, sub_sport, minutes, speed, typical_hr) in enumerate(workouts):
            start = datetime.combine(day, time(18, 30) if later else time(7, 15), CHINA)
            seconds = (minutes + rng.randint(-5, 7)) * 60 + rng.randrange(60)
            if session_count == 1:
                seconds = 75
            end = start + timedelta(seconds=seconds)
            distance = round(seconds * speed * rng.uniform(0.93, 1.08), 2)
            calories = round(seconds / 60 * (3.4 if sport == "walking" or sub_sport == "yoga" else 6.9))
            heart_rate = typical_hr + rng.randint(-4, 5)
            write("event", timestamp=start, event="timer", event_type="start")
            sample_heart_rates = []
            for elapsed in (*range(0, seconds, 30), seconds):
                activity = math.sin(math.pi * elapsed / seconds)
                reading_hr = heart_rate - 12 + round(18 * activity) + rng.randint(-3, 3)
                sample_heart_rates.append(reading_hr)
                sample = {
                    "timestamp": start + timedelta(seconds=elapsed),
                    "heart_rate": reading_hr,
                    "distance": round(distance * elapsed / seconds, 2),
                    "speed": distance / seconds * (0.88 + 0.12 * activity),
                }
                if sport in {"running", "cycling", "walking", "hiking", "rowing"}:
                    sample["cadence"] = 26 if sport == "rowing" else 78 + round(12 * activity)
                if sport in {"cycling", "rowing"}:
                    sample["power"] = 85 + round(75 * activity)
                if sport in {"running", "cycling", "walking", "hiking"}:
                    sample["altitude"] = 26 + (125 if sport == "hiking" else 12) * activity
                write("record", **sample)
            write("event", timestamp=end, event="timer", event_type="stop_all")
            summary = {
                "message_index": session_count, "timestamp": end, "start_time": start,
                "event_type": "stop", "total_elapsed_time": seconds, "total_timer_time": seconds,
                "total_distance": distance, "total_calories": calories,
                "avg_heart_rate": round(sum(sample_heart_rates) / len(sample_heart_rates)),
                "max_heart_rate": max(sample_heart_rates),
            }
            write("lap", event="lap", **summary)
            write("session", event="session", sport=sport, sub_sport=sub_sport,
                  first_lap_index=session_count, num_laps=1, **summary)
            session_count += 1
            total_seconds += seconds

    write("activity", timestamp=end, total_timer_time=total_seconds, num_sessions=session_count,
          type="manual", event="activity", event_type="stop")
    payload = encoder.close()
    decoder = Decoder(Stream.from_byte_array(payload))
    if not decoder.check_integrity():
        raise ValueError("FIT integrity check failed")
    messages, errors = Decoder(Stream.from_byte_array(payload)).read()
    if errors or len(messages.get("session_mesgs", [])) != session_count:
        raise ValueError(f"FIT decoding failed: {errors}")
    return payload, session_count, len(messages["record_mesgs"])


def make_daily_health(days, rng):
    rows = []
    for index, day in enumerate(days):
        day_text = day.isoformat()
        bed = datetime.combine(day, time(23), CHINA) + timedelta(minutes=rng.randrange(-40, 42))
        sleep = round(rng.uniform(6.2, 8.3), 2)
        wake = bed + timedelta(hours=sleep)
        rows.append({"id": f"sleep-{day}", "date": bed.isoformat(timespec="minutes"), "type": "睡眠",
                     "sleepHours": sleep, "endTime": wake.isoformat(timespec="minutes")})
        rows.append({"id": f"metrics-{day}", "date": day_text, "type": "日常指标",
                     "steps": rng.randint(4200, 14600), "heartRate": rng.randint(56, 76),
                     "spo2": rng.randint(96, 100), "stress": rng.randint(22, 59)})
        if index % 2 == 0:
            rows.append({"id": f"weight-{day}", "date": day_text, "type": "体重",
                         "weightKg": round(64.3 - index * 0.036 + rng.uniform(-0.3, 0.3), 1)})
        if index % 3 == 0:
            rows.append({"id": f"mind-{day}", "date": day_text, "type": "正念练习",
                         "durationMinutes": rng.randint(8, 24)})
        for meal_number, (meal, dishes) in enumerate(MENUS.items()):
            rows.append({"id": f"meal-{day}-{meal_number}", "date": day_text, "type": "饮食", "meal": meal,
                         "foods": dishes[(index + index // 5 + meal_number) % len(dishes)],
                         "calories": rng.randint(*((390, 530), (590, 810), (500, 700))[meal_number])})
    rows.append({"id": "demo-height", "date": days[0].isoformat(), "type": "身高", "heightCm": 168})
    return json.dumps({"records": rows}, ensure_ascii=False, indent=2)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--end", required=True, type=date.fromisoformat, help="Last demo date (YYYY-MM-DD)")
    cli.add_argument("--output", required=True, type=Path)
    options = cli.parse_args()
    days = [options.end - timedelta(days=offset) for offset in range(29, -1, -1)]
    options.output.mkdir(parents=True, exist_ok=True)
    fit, workouts, samples = make_fit(days, random.Random(240))
    (options.output / FIT_FILENAME).write_bytes(fit)
    with ZipFile(options.output / "guardian-demo-health-30-days.zip", "w", ZIP_DEFLATED) as archive:
        archive.writestr(FIT_FILENAME, fit)
        archive.writestr("guardian-demo-daily-health.json", make_daily_health(days, random.Random(440)))
    print(f"{days[0]} to {days[-1]}: {workouts} FIT sessions, {samples} sensor samples")


if __name__ == "__main__":
    main()

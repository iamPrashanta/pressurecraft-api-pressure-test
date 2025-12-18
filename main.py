import asyncio
import aiohttp
import time
from datetime import datetime
from openpyxl import Workbook
import json
from typing import Dict

# ---------------- CONFIG ---------------- #

URL = "https://google.com"

HEADERS: Dict[str, str] = {
    "accept": "application/json",
    "Content-Type": "application/json",
    "x-api-key": "<YOUR_API_KEY>",
}

PAYLOAD = {
    "body": ""
}

# k6-like stages: (duration_seconds, target_users)
STAGES_OLD = [
    (30, 50),   # ramp up
    (30, 100),   # ramp up
    (60, 50),   # sustain
    (60, 100),   # sustain
    (60, 150),   # sustain
    (60, 200),   # sustain
    (30, 0),    # ramp down
]

# stress test
STAGES = [
    (10, 100),
    (15, 200),
    (20, 400),
    (20, 800),
    (20, 1000),
    (20, 0),
]

REQUEST_INTERVAL = 0  # seconds per user (like sleep(1))

failed_logs = []   # store failed request details
MAX_FAILED_LOGS = 2000  # prevent memory explosion

# ---------------------------------------- #

successful_requests = 0
failed_requests = 0
start_time = None
lock = asyncio.Lock()


async def send_request_old(session: aiohttp.ClientSession):
    global successful_requests, failed_requests

    try:
        async with session.post(
            URL,
            headers=HEADERS,
            json=PAYLOAD,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:

            content_type = response.headers.get("Content-Type", "")
            status_ok = response.status == 200
            is_json = "application/json" in content_type

            async with lock:
                if status_ok and is_json:
                    successful_requests += 1
                else:
                    failed_requests += 1

    except Exception:
        async with lock:
            failed_requests += 1

async def send_request(session: aiohttp.ClientSession):
    global successful_requests, failed_requests

    try:
        async with session.get(
            URL,
            headers=HEADERS,
            json=PAYLOAD,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:

            content_type = response.headers.get("Content-Type", "")
            status = response.status
            is_json = "application/json" in content_type

            body_text = ""
            if status != 200:
                try:
                    body_text = await response.text()
                except Exception:
                    body_text = "<unable to read body>"

            async with lock:
                if status == 200 and is_json:
                    successful_requests += 1
                else:
                    failed_requests += 1

                    if len(failed_logs) < MAX_FAILED_LOGS:
                        failed_logs.append({
                            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "type": "HTTP_ERROR",
                            "status": status,
                            "content_type": content_type,
                            "response": body_text[:500],  # truncate
                        })

    except asyncio.TimeoutError:
        async with lock:
            failed_requests += 1
            if len(failed_logs) < MAX_FAILED_LOGS:
                failed_logs.append({
                    "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "type": "TIMEOUT",
                    "error": "Request timed out",
                })

    except aiohttp.ClientError as e:
        async with lock:
            failed_requests += 1
            if len(failed_logs) < MAX_FAILED_LOGS:
                failed_logs.append({
                    "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "type": "CLIENT_ERROR",
                    "error": str(e),
                })

    except Exception as e:
        async with lock:
            failed_requests += 1
            if len(failed_logs) < MAX_FAILED_LOGS:
                failed_logs.append({
                    "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "type": "UNKNOWN_ERROR",
                    "error": str(e),
                })


async def virtual_user(user_id: int, stop_event: asyncio.Event):
    async with aiohttp.ClientSession() as session:
        while not stop_event.is_set():
            await send_request(session)
            await asyncio.sleep(REQUEST_INTERVAL)


async def print_metrics_Old():
    while True:
        await asyncio.sleep(5)

        elapsed = time.time() - start_time
        if elapsed <= 0:
            continue

        async with lock:
            tps = successful_requests / elapsed
            tpm = tps * 60

            print(
                f"TPS: {tps:.2f} | TPM: {tpm:.2f} | "
                f"Successful: {successful_requests} | Failed: {failed_requests}"
            )


metrics_history = []  # stores per-interval metrics
async def print_metrics():
    while True:
        await asyncio.sleep(5)

        elapsed = time.time() - start_time
        if elapsed <= 0:
            continue

        async with lock:
            tps = successful_requests / elapsed
            tpm = tps * 60

            metrics_history.append({
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "elapsed_sec": round(elapsed, 2),
                "tps": round(tps, 2),
                "tpm": round(tpm, 2),
                "successful": successful_requests,
                "failed": failed_requests,
            })

            print(
                f"TPS: {tps:.2f} | TPM: {tpm:.2f} | "
                f"Successful: {successful_requests} | Failed: {failed_requests}"
            )

def write_txt_report(start, end):
    duration = end - start
    avg_tps = successful_requests / duration if duration > 0 else 0
    peak_tps = max(m["tps"] for m in metrics_history) if metrics_history else 0

    with open("load_test_report.txt", "w") as f:
        f.write("API LOAD TEST REPORT\n")
        f.write("=" * 50 + "\n\n")

        f.write(f"Start Time   : {datetime.fromtimestamp(start)}\n")
        f.write(f"End Time     : {datetime.fromtimestamp(end)}\n")
        f.write(f"Duration     : {duration:.2f} seconds\n\n")

        f.write(f"Total Success: {successful_requests}\n")
        f.write(f"Total Failed : {failed_requests}\n")
        f.write(f"Avg TPS      : {avg_tps:.2f}\n")
        f.write(f"Peak TPS     : {peak_tps:.2f}\n\n")

        f.write("Time Series:\n")
        f.write("Time | TPS | TPM | Success | Failed\n")

        for m in metrics_history:
            f.write(
                f"{m['time']} | {m['tps']} | {m['tpm']} | "
                f"{m['successful']} | {m['failed']}\n"
            )

def write_failed_logs():
    if not failed_logs:
        return

    with open("failed_requests.txt", "w") as f:
        f.write("FAILED REQUEST LOGS\n")
        f.write("=" * 60 + "\n\n")

        for i, log in enumerate(failed_logs, 1):
            f.write(f"#{i}\n")
            for k, v in log.items():
                f.write(f"{k}: {v}\n")
            f.write("\n")


def write_excel_report():
    wb = Workbook()
    ws = wb.active
    ws.title = "Load Test Metrics"

    headers = ["Time", "Elapsed (sec)", "TPS", "TPM", "Successful", "Failed"]
    ws.append(headers)

    for m in metrics_history:
        ws.append([
            m["time"],
            m["elapsed_sec"],
            m["tps"],
            m["tpm"],
            m["successful"],
            m["failed"],
        ])

    wb.save("load_test_report.xlsx")


async def run_stage(target_users: int, current_users: list, stop_events: list):
    diff = target_users - len(current_users)

    if diff > 0:
        # scale up
        for _ in range(diff):
            stop_event = asyncio.Event()
            task = asyncio.create_task(virtual_user(len(current_users), stop_event))
            current_users.append(task)
            stop_events.append(stop_event)

    elif diff < 0:
        # scale down
        for _ in range(abs(diff)):
            stop_events.pop().set()
            current_users.pop()


async def main_old():
    global start_time
    start_time = time.time()

    current_users = []
    stop_events = []

    metrics_task = asyncio.create_task(print_metrics())

    for duration, target in STAGES:
        await run_stage(target, current_users, stop_events)
        await asyncio.sleep(duration)

    # stop all users
    for ev in stop_events:
        ev.set()

    await asyncio.gather(*current_users, return_exceptions=True)
    metrics_task.cancel()

    print("\nTest completed")
    print(f"Total Successful: {successful_requests}")
    print(f"Total Failed: {failed_requests}")

async def main():
    global start_time
    start_time = time.time()

    current_users = []
    stop_events = []

    metrics_task = asyncio.create_task(print_metrics())

    for duration, target in STAGES:
        await run_stage(target, current_users, stop_events)
        await asyncio.sleep(duration)

    # stop all users
    for ev in stop_events:
        ev.set()

    await asyncio.gather(*current_users, return_exceptions=True)

    # stop metrics cleanly
    metrics_task.cancel()
    try:
        await metrics_task
    except asyncio.CancelledError:
        pass

    end_time = time.time()

    print("\nTest completed")
    print(f"Total Successful: {successful_requests}")
    print(f"Total Failed: {failed_requests}")

    write_txt_report(start_time, end_time)
    write_failed_logs()
    # write_excel_report()

    print("\nReports generated:")
    print(" - load_test_report.txt")
    print(" - load_test_report.xlsx")

    print(" - failed_requests.txt")


if __name__ == "__main__":
    asyncio.run(main())

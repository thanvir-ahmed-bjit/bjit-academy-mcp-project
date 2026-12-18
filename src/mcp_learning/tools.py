import json
from pathlib import Path

DATA_FILE = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "test_results.json"
)


def load_test_data():
    """Read automation test results from JSON file."""
    with DATA_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_test_data(data):
    """Save updated automation test results."""
    with DATA_FILE.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=4)


def get_test_summary() -> dict:
    """Get the automation execution summary."""
    data = load_test_data()

    return {
        "project": data["project"],
        "execution_id": data["execution_id"],
        "total": data["total"],
        "passed": data["passed"],
        "failed": data["failed"],
        "skipped": data["skipped"]
    }


def get_failed_tests() -> list:
    """Get all failed automation test cases."""
    data = load_test_data()

    return [
        test for test in data["tests"]
        if test["status"] == "FAILED"
    ]


def update_test_status(test_id: str, new_status: str) -> dict:
    """Update the status of an automation test case."""

    allowed_statuses = ["PASSED", "FAILED", "SKIPPED"]

    if new_status not in allowed_statuses:
        raise ValueError(
            f"Invalid status. Allowed values: {allowed_statuses}"
        )

    data = load_test_data()

    for test in data["tests"]:
        if test["id"] == test_id:
            test["status"] = new_status

            data["passed"] = sum(
                t["status"] == "PASSED" for t in data["tests"]
            )
            data["failed"] = sum(
                t["status"] == "FAILED" for t in data["tests"]
            )
            data["skipped"] = sum(
                t["status"] == "SKIPPED" for t in data["tests"]
            )

            save_test_data(data)

            return {
                "message": "Test status updated successfully",
                "test_id": test_id,
                "new_status": new_status
            }

    raise ValueError(f"Test case not found: {test_id}")
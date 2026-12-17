from diagnosys.diagnostics.checkup import (
    ACT, OK, WATCH, AppUsage, CheckupFacts, as_text, evaluate, gather,
)

GIB = 1024 ** 3


def facts(**overrides):
    values = dict(
        cpu_percent=10.0, memory_total=16 * GIB, memory_available=8 * GIB,
        disk_total=500 * GIB, disk_free=250 * GIB, uptime_seconds=3600,
    )
    values.update(overrides)
    return CheckupFacts(**values)


def test_healthy_device_reports_nothing_urgent():
    result = evaluate(facts())
    assert result.level == OK
    assert {item.level for item in result.findings} == {OK}


def test_urgent_findings_come_first_and_name_the_culprit():
    result = evaluate(facts(
        memory_available=1 * GIB, disk_free=90 * GIB,
        apps=(AppUsage("browser", 30, 5.0, 9 * GIB), AppUsage("editor", 1, 1.0, GIB)),
    ))
    assert result.level == ACT
    assert result.headline == "1 thing to fix now"
    assert [item.level for item in result.findings][:2] == [ACT, WATCH]
    assert "browser" in result.findings[0].detail
    assert result.apps[0].name == "browser"


def test_single_busy_app_and_long_uptime_are_flagged():
    result = evaluate(facts(
        cpu_percent=40.0, uptime_seconds=9 * 86400,
        apps=(AppUsage("miner", 1, 33.0, GIB),),
    ))
    titles = [item.title for item in result.findings]
    assert "miner is working your processor hard" in titles
    assert "Not restarted for 9 days" in titles
    assert result.headline == "2 things worth a look"


def test_unreadable_device_is_not_reported_as_healthy():
    result = evaluate(CheckupFacts())
    assert result.level == WATCH
    assert not result.findings


def test_summary_text_and_live_gather():
    assert "Diagnosys checkup" in as_text(evaluate(facts()))
    live = gather(sample_seconds=0.05)
    assert live.memory_total and live.disk_total
    assert all(app.cpu_percent <= 100 for app in live.apps)
